//! The film layer: MP4 demuxed by Symphonia, H.264 decoded by rusty_h264.
//!
//! No external binary is involved. The audio track is already decoded by
//! Symphonia in `carbine-audio`; here the video track's packets are converted
//! from MP4's length-prefixed NALs into Annex-B and handed to a pure-Rust
//! decoder. Frames arrive on a worker thread and are uploaded at the playhead.

use std::collections::HashMap;
use std::io::Cursor;
use std::sync::mpsc::{Receiver, SyncSender, TryRecvError};

use carbine_audio::Clip;
use carbine_core::{NodeId, Scene};
use carbine_render::Renderer;
use rusty_h264_common::YuvFrame;
use rusty_h264_decoder::Decoder;
use symphonia::core::codecs::video::well_known::CODEC_ID_H264;
use symphonia::core::formats::FormatOptions;
use symphonia::core::formats::probe::Hint;
use symphonia::core::io::MediaSourceStream;
use symphonia::core::meta::MetadataOptions;
use symphonia::core::units::TimeBase;
use symphonia::default::get_probe;

use crate::audio;

thread_local! {
    static FILMS: std::cell::RefCell<FilmEngine> =
        std::cell::RefCell::new(FilmEngine::new());
}

/// What the MP4 track reports.
#[derive(Clone, Copy, Debug)]
pub(crate) struct Meta {
    pub width: u32,
    pub height: u32,
    pub fps: f32,
    pub duration: f32,
}

struct Frame {
    pts: f32,
    rgba: Vec<u8>,
}

struct Playback {
    source: String,
    meta: Meta,
    receiver: Receiver<Frame>,
    audio: Option<Clip>,
    volume: f32,
    looping: bool,
    last: Option<Frame>,
    pending: Option<Frame>,
    uploaded: Option<f32>,
    ended: bool,
}

struct FilmEngine {
    films: HashMap<u64, Playback>,
}

impl FilmEngine {
    fn new() -> Self {
        Self {
            films: HashMap::new(),
        }
    }

    fn play(
        &mut self,
        node: NodeId,
        path: &str,
        volume: f32,
        looping: bool,
        start: f32,
    ) -> Result<Meta, String> {
        let meta = probe(path)?;
        let audio = carbine_audio::load_mp4_audio(path).ok().flatten();
        if let Some(clip) = &audio {
            audio::play_clip(node, clip.clone(), volume, looping, start);
        }
        let receiver = spawn_frames(path, meta, start)?;
        self.films.insert(
            node.0,
            Playback {
                source: path.to_owned(),
                meta,
                receiver,
                audio,
                volume,
                looping,
                last: None,
                pending: None,
                uploaded: None,
                ended: false,
            },
        );
        Ok(meta)
    }

    fn stop(&mut self, node: NodeId) {
        self.films.remove(&node.0);
        audio::stop(node);
    }

    fn stop_all(&mut self) {
        self.films.clear();
    }

    fn set_looping(&mut self, node: NodeId, looping: bool) {
        if let Some(film) = self.films.get_mut(&node.0) {
            film.looping = looping;
        }
    }

    fn restart(&mut self, node: NodeId) {
        let Some(film) = self.films.get(&node.0) else {
            return;
        };
        let source = film.source.clone();
        let meta = film.meta;
        let volume = film.volume;
        let looping = film.looping;
        let audio_clip = film.audio.clone();

        let receiver = match spawn_frames(&source, meta, 0.0) {
            Ok(receiver) => receiver,
            Err(_) => return,
        };
        if let Some(clip) = &audio_clip {
            audio::play_clip(node, clip.clone(), volume, looping, 0.0);
        }
        self.films.insert(
            node.0,
            Playback {
                source,
                meta,
                receiver,
                audio: audio_clip,
                volume,
                looping,
                last: None,
                pending: None,
                uploaded: None,
                ended: false,
            },
        );
    }

    fn seek(&mut self, node: NodeId, seconds: f32) {
        let Some(film) = self.films.get(&node.0) else {
            return;
        };
        let source = film.source.clone();
        let meta = film.meta;
        let volume = film.volume;
        let looping = film.looping;
        let audio_clip = film.audio.clone();
        let at = if seconds.is_finite() {
            seconds.max(0.0).min(meta.duration.max(0.0))
        } else {
            0.0
        };

        let receiver = match spawn_frames(&source, meta, at) {
            Ok(receiver) => receiver,
            Err(_) => return,
        };
        audio::seek(node, at);
        self.films.insert(
            node.0,
            Playback {
                source,
                meta,
                receiver,
                audio: audio_clip,
                volume,
                looping,
                last: None,
                pending: None,
                uploaded: None,
                ended: false,
            },
        );
    }

    /// Pushes the playhead and whatever frame belongs to it. When the film has
    /// sound the mixer's clock is master, so picture and sound stay together.
    fn sync(&mut self, scene: &mut Scene, mut renderer: Option<&mut Renderer>, dt: f32) {
        let nodes = scene.video_nodes();
        let live: Vec<u64> = nodes.iter().map(|node| node.id.0).collect();
        let stale: Vec<u64> = self
            .films
            .keys()
            .copied()
            .filter(|id| !live.contains(id))
            .collect();
        for id in stale {
            self.films.remove(&id);
            audio::stop(NodeId(id));
        }

        for node in &nodes {
            if !node.playing {
                continue;
            }
            let mut restart = false;
            let mut finish = false;
            let duration;

            {
                let Some(film) = self.films.get_mut(&node.id.0) else {
                    let _ = scene.set_video_playing(node.id, false);
                    continue;
                };

                // The mixer is master while it is near the playhead: it advances on
                // the sound card's own clock, so a slow or hitched frame cannot pull
                // picture and sound apart. A jump of more than a second is a loop or
                // a seek, not drift, and the scene clock carries that one frame.
                let step = dt.clamp(0.0, 1.0);
                let mut time = node.time + step;
                if film.audio.is_some()
                    && let Some(sound_at) = audio::position(node.id)
                    && sound_at.is_finite()
                    && sound_at > 0.05
                    && sound_at <= film.meta.duration + 0.5
                    && (sound_at - node.time).abs() < 1.0
                {
                    time = sound_at;
                }
                let _ = scene.set_video_time(node.id, time);

                loop {
                    if let Some(frame) = film.pending.take() {
                        if frame.pts <= time + 0.001 {
                            film.last = Some(frame);
                            continue;
                        }
                        film.pending = Some(frame);
                        break;
                    }
                    match film.receiver.try_recv() {
                        Ok(frame) => film.pending = Some(frame),
                        Err(TryRecvError::Empty) => break,
                        Err(TryRecvError::Disconnected) => {
                            film.ended = true;
                            break;
                        }
                    }
                }

                if let Some(frame) = &film.last
                    && film.uploaded != Some(frame.pts)
                {
                    if let Some(renderer) = renderer.as_deref_mut() {
                        renderer.upload_video(
                            node.id.0,
                            film.meta.width,
                            film.meta.height,
                            &frame.rgba,
                        );
                    }
                    film.uploaded = Some(frame.pts);
                }

                let finished = time >= film.meta.duration && film.pending.is_none() && film.ended;
                let past_end = time >= film.meta.duration + 1.0 / film.meta.fps.max(1.0);
                duration = film.meta.duration;
                if finished || past_end {
                    if film.looping {
                        restart = true;
                    } else {
                        finish = true;
                    }
                }
            }

            if restart {
                let _ = scene.set_video_time(node.id, 0.0);
                self.restart(node.id);
            } else if finish {
                let _ = scene.set_video_playing(node.id, false);
                self.films.remove(&node.id.0);
                audio::stop(node.id);
                let _ = scene.set_video_time(node.id, duration);
            }
        }
    }
}

/// Reads the video track's size, length and frame rate from the MP4 header.
fn probe(path: &str) -> Result<Meta, String> {
    let bytes = std::fs::read(path).map_err(|error| error.to_string())?;
    let stream = MediaSourceStream::new(Box::new(Cursor::new(bytes)), Default::default());
    let mut hint = Hint::new();
    hint.with_extension("mp4");
    let mut format = get_probe()
        .probe(
            &hint,
            stream,
            FormatOptions::default(),
            MetadataOptions::default(),
        )
        .map_err(|error| error.to_string())?;

    let track = format
        .tracks()
        .iter()
        .find(|track| {
            track
                .codec_params
                .as_ref()
                .and_then(|params| params.video())
                .is_some_and(|video| video.codec == CODEC_ID_H264)
        })
        .ok_or_else(|| "the file has no H.264 video track".to_owned())?;
    let video = track
        .codec_params
        .as_ref()
        .and_then(|params| params.video())
        .ok_or_else(|| "the video track names no codec".to_owned())?;
    let width = video.width.unwrap_or(0) as u32;
    let height = video.height.unwrap_or(0) as u32;
    if width == 0 || height == 0 {
        return Err("the video track has no size".to_owned());
    }

    let track_id = track.id;
    let time_base = track.time_base.unwrap_or_default();
    let duration = track
        .duration
        .and_then(|span| time_base.calc_duration(span))
        .map(|time| time.as_secs_f64() as f32)
        .unwrap_or(0.0);
    // MP4's num_frames is not reliable for every writer; one packet's duration is.
    let mut fps = 30.0;
    while let Ok(Some(packet)) = format.next_packet() {
        if packet.track_id != track_id {
            continue;
        }
        if let Some(seconds) = time_base
            .calc_duration(packet.dur)
            .map(|time| time.as_secs_f64() as f32)
            .filter(|seconds| *seconds > 0.0)
        {
            fps = 1.0 / seconds;
        }
        break;
    }
    Ok(Meta {
        width,
        height,
        fps: fps.max(0.1),
        duration,
    })
}

/// AVCC's four-byte NAL lengths become Annex-B start codes. SPS and PPS live in
/// the container, not in the packets, so they are prepended to each access unit.
fn avcc_to_annex_b(packet: &[u8], length_size: usize, parameter_sets: &[u8]) -> Vec<u8> {
    let mut out = Vec::with_capacity(packet.len() + parameter_sets.len() + 16);
    out.extend_from_slice(parameter_sets);
    let mut at = 0;
    while at + length_size <= packet.len() {
        let mut length = 0usize;
        for byte in &packet[at..at + length_size] {
            length = (length << 8) | *byte as usize;
        }
        at += length_size;
        if length == 0 || at + length > packet.len() {
            break;
        }
        out.extend_from_slice(&[0, 0, 0, 1]);
        out.extend_from_slice(&packet[at..at + length]);
        at += length;
    }
    out
}

/// Pulls SPS/PPS out of the `avcC` record and returns the NAL length size.
fn parameter_sets(extra: &[u8]) -> (usize, Vec<u8>) {
    if extra.len() < 7 {
        return (4, Vec::new());
    }
    let length_size = (extra[4] & 0x03) as usize + 1;
    let mut out = Vec::new();
    let count = (extra[5] & 0x1f) as usize;
    let mut at = 6;
    for _ in 0..count {
        if at + 2 > extra.len() {
            break;
        }
        let length = u16::from_be_bytes([extra[at], extra[at + 1]]) as usize;
        at += 2;
        if at + length > extra.len() {
            break;
        }
        out.extend_from_slice(&[0, 0, 0, 1]);
        out.extend_from_slice(&extra[at..at + length]);
        at += length;
    }
    if at < extra.len() {
        let count = extra[at] as usize;
        at += 1;
        for _ in 0..count {
            if at + 2 > extra.len() {
                break;
            }
            let length = u16::from_be_bytes([extra[at], extra[at + 1]]) as usize;
            at += 2;
            if at + length > extra.len() {
                break;
            }
            out.extend_from_slice(&[0, 0, 0, 1]);
            out.extend_from_slice(&extra[at..at + length]);
            at += length;
        }
    }
    (length_size, out)
}

/// Decodes the video track on a worker thread and sends display-ordered RGBA
/// frames. The pure-Rust decoder reorders B-pictures internally, so the whole
/// Annex-B stream is handed to `decode_stream` rather than feeding one packet at
/// a time (which yields decode order and mislabels B-frame timestamps).
fn spawn_frames(path: &str, meta: Meta, start: f32) -> Result<Receiver<Frame>, String> {
    let bytes = std::fs::read(path).map_err(|error| error.to_string())?;
    let stream = MediaSourceStream::new(Box::new(Cursor::new(bytes)), Default::default());
    let mut hint = Hint::new();
    hint.with_extension("mp4");
    let mut format = get_probe()
        .probe(
            &hint,
            stream,
            FormatOptions::default(),
            MetadataOptions::default(),
        )
        .map_err(|error| error.to_string())?;

    let track = format
        .tracks()
        .iter()
        .find(|track| {
            track
                .codec_params
                .as_ref()
                .and_then(|params| params.video())
                .is_some_and(|video| video.codec == CODEC_ID_H264)
        })
        .ok_or_else(|| "the file has no H.264 video track".to_owned())?;
    let track_id = track.id;
    let time_base: TimeBase = track.time_base.unwrap_or_default();
    let extra = track
        .codec_params
        .as_ref()
        .and_then(|params| params.video())
        .and_then(|video| video.extra_data.first())
        .map(|data| data.data.to_vec())
        .unwrap_or_default();
    let (length_size, sets) = parameter_sets(&extra);

    // SPS/PPS belong at the head of the stream, not on every access unit.
    let mut annex = sets.clone();
    let mut timestamps = Vec::new();
    while let Ok(Some(packet)) = format.next_packet() {
        if packet.track_id != track_id {
            continue;
        }
        let at = time_base
            .calc_time(packet.pts)
            .map(|time| time.as_secs_f64() as f32)
            .unwrap_or(timestamps.len() as f32 / meta.fps.max(1.0));
        timestamps.push(at);
        annex.extend_from_slice(&avcc_to_annex_b(&packet.data, length_size, &[]));
    }
    timestamps.sort_by(f32::total_cmp);

    let (sender, receiver): (SyncSender<Frame>, Receiver<Frame>) = std::sync::mpsc::sync_channel(8);
    std::thread::spawn(move || {
        let mut decoder = Decoder::new();
        let threads = std::thread::available_parallelism()
            .map(|n| n.get())
            .unwrap_or(2)
            .clamp(1, 4);
        let mut index = 0usize;
        let mut closed = false;
        let _ = decoder.decode_stream_threaded_sink(&annex, threads, |frame| {
            if closed {
                return;
            }
            let pts = timestamps
                .get(index)
                .copied()
                .unwrap_or(index as f32 / meta.fps.max(1.0));
            index += 1;
            if pts + 1.0 / meta.fps.max(1.0) < start {
                return;
            }
            let rgba = to_rgba(&frame);
            if sender
                .send(Frame {
                    pts: pts.max(start),
                    rgba,
                })
                .is_err()
            {
                closed = true;
            }
        });
    });
    Ok(receiver)
}

/// Planar 4:2:0 to RGBA, the full-range coefficient set a display expects.
/// Fixed-point coefficients keep a 1080p conversion inside a frame budget.
fn to_rgba(frame: &YuvFrame) -> Vec<u8> {
    const C: i32 = 1024;
    const YC: i32 = 1192; // 1.164 * C
    const RV: i32 = 1634; // 1.596 * C
    const GU: i32 = -402; // -0.392 * C
    const GV: i32 = -833; // -0.813 * C
    const BU: i32 = 2065; // 2.017 * C

    let width = frame.width;
    let height = frame.height;
    let mut out = vec![0u8; width * height * 4];
    let chroma_width = width / 2;
    for y in 0..height {
        let luma_row = y * width;
        let chroma_row = (y / 2) * chroma_width;
        let mut pixel = luma_row * 4;
        for x in 0..width {
            let luma = frame.y[luma_row + x] as i32 - 16;
            let ci = chroma_row + x / 2;
            let u = frame.u[ci] as i32 - 128;
            let v = frame.v[ci] as i32 - 128;
            let base = YC * luma;
            let r = (base + RV * v) / C;
            let g = (base + GU * u + GV * v) / C;
            let b = (base + BU * u) / C;
            out[pixel] = r.clamp(0, 255) as u8;
            out[pixel + 1] = g.clamp(0, 255) as u8;
            out[pixel + 2] = b.clamp(0, 255) as u8;
            out[pixel + 3] = 255;
            pixel += 4;
        }
    }
    out
}

pub(crate) fn play(
    node: NodeId,
    path: &str,
    volume: f32,
    looping: bool,
    start: f32,
) -> Result<Meta, String> {
    FILMS.with(|cell| cell.borrow_mut().play(node, path, volume, looping, start))
}

pub(crate) fn seek(node: NodeId, seconds: f32) {
    FILMS.with(|cell| cell.borrow_mut().seek(node, seconds));
}

pub(crate) fn stop(node: NodeId) {
    FILMS.with(|cell| cell.borrow_mut().stop(node));
}

pub(crate) fn set_looping(node: NodeId, looping: bool) {
    FILMS.with(|cell| {
        cell.borrow_mut().set_looping(node, looping);
    });
}

pub(crate) fn sync(scene: &mut Scene, renderer: Option<&mut Renderer>, dt: f32) {
    FILMS.with(|cell| cell.borrow_mut().sync(scene, renderer, dt));
}

pub(crate) fn stop_all() {
    FILMS.with(|cell| cell.borrow_mut().stop_all());
}

pub(crate) fn video_error(why: String) -> pyo3::PyErr {
    pyo3::exceptions::PyValueError::new_err(why)
}
