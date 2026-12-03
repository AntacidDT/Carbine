mod actions;
mod atmosphere;
mod audio;
mod camera;
mod chess_bind;
mod clock;
mod disaster;
mod entity;
mod film;
mod input;
mod light;
mod math;
mod mesh;
mod object;
mod packager;
mod player;
mod procedural;
mod scene;
mod sky;
mod sound;
mod ui;
mod video;

use std::cell::RefCell;
use std::path::PathBuf;
use std::sync::{Mutex, OnceLock};
use std::time::{Duration, Instant};

use carbine_core::{NodeId, Scene, SceneError};
use carbine_render::Renderer;
use pyo3::create_exception;
use pyo3::exceptions::{PyRuntimeError, PyTypeError, PyValueError};
use pyo3::prelude::*;
use pyo3::types::{PyAny, PyBytes};

use crate::actions::{PyAction, PyActions};
use crate::atmosphere::PyAtmosphere;
use crate::camera::PyCamera;
use crate::chess_bind::PyChess;
use crate::clock::PyClock;
use crate::disaster::{Disaster, PyPhysics};
use crate::entity::Entity;
use crate::input::PyMouse;
use crate::light::PyLight;
use crate::math::extract_vec3;
use crate::object::Object;
use crate::packager::PyPackager;
use crate::player::PyPlayer;
use crate::procedural::{Particle, PyProcedural, Terrain};
use crate::scene::PyScene;
use crate::sky::PySky;
use crate::sound::Sound;
use crate::ui::PyUi;
use crate::video::Video;

create_exception!(carbine, DestroyedError, PyRuntimeError);

/// The whole game lives in one scene, shared by every handle handed to Python.
static SCENE: OnceLock<Mutex<Scene>> = OnceLock::new();

thread_local! {
    /// A winit event loop and a wgpu surface cannot be moved between threads, so
    /// the renderer lives where it was created.
    static RENDERER: RefCell<Option<Renderer>> = const { RefCell::new(None) };

    /// Frame timing and measured FPS share the same native samples and lifetime.
    static CLOCK: RefCell<Clock> = const { RefCell::new(Clock::new()) };

    /// The frame limits as Python last asked for them. A game writes
    /// `carbine.fpsCap = 90` before there is a window to tell, so the numbers wait
    /// here until `init()` hands them over. Left alone, neither limit exists.
    static LIMITS: RefCell<Limits> = const {
        RefCell::new(Limits {
            fps_cap: None,
            monitor_sync: false,
        })
    };
}

/// The two frame settings, remembered apart from the renderer that enforces them.
#[derive(Clone, Copy)]
struct Limits {
    fps_cap: Option<u32>,
    monitor_sync: bool,
}

/// Runs a setting on the window when one exists; the caller decides what a game
/// that has not opened one yet should hear back.
fn on_renderer<T>(setting: impl FnOnce(&mut Renderer) -> T) -> Option<T> {
    RENDERER.with(|cell| cell.borrow_mut().as_mut().map(setting))
}

fn remembered() -> Limits {
    LIMITS.with(|cell| *cell.borrow())
}

#[derive(Clone, Copy, PartialEq, Eq, Debug)]
pub(crate) enum ClockMode {
    Variable,
    Fixed,
    Manual,
}

impl ClockMode {
    pub(crate) fn name(self) -> &'static str {
        match self {
            Self::Variable => "variable",
            Self::Fixed => "fixed",
            Self::Manual => "manual",
        }
    }

    pub(crate) fn from_name(name: &str) -> Option<Self> {
        match name.trim().to_ascii_lowercase().as_str() {
            "variable" | "wall" | "wallclock" => Some(Self::Variable),
            "fixed" | "sim" => Some(Self::Fixed),
            "manual" | "none" => Some(Self::Manual),
            _ => None,
        }
    }
}

struct Clock {
    previous: Option<Instant>,
    delta: f32,
    elapsed: Duration,
    frames: u64,
    fps: f64,
    mode: ClockMode,
    fixed_step: f32,
    max_catch_up: u32,
    accumulator: f32,
    simulated: f64,
    ticks: u64,
    alpha: f32,
}

impl Clock {
    const fn new() -> Self {
        Self {
            previous: None,
            delta: 0.0,
            elapsed: Duration::ZERO,
            frames: 0,
            fps: 0.0,
            mode: ClockMode::Variable,
            fixed_step: 1.0 / 60.0,
            max_catch_up: 5,
            accumulator: 0.0,
            simulated: 0.0,
            ticks: 0,
            alpha: 0.0,
        }
    }

    /// The steps this frame should hand to the simulation. Variable mode keeps
    /// the old behavior; fixed mode spends whole ticks from an accumulator;
    /// manual mode never steps on its own.
    fn plan(&mut self, dt: f32) -> Vec<f32> {
        match self.mode {
            ClockMode::Variable => {
                if dt > 0.0 {
                    self.simulated += dt as f64;
                    self.ticks += 1;
                    vec![dt]
                } else {
                    Vec::new()
                }
            }
            ClockMode::Fixed => {
                let cap = self.fixed_step * self.max_catch_up.max(1) as f32;
                self.accumulator += dt.max(0.0).min(cap);
                let mut steps = Vec::new();
                while self.accumulator >= self.fixed_step {
                    self.accumulator -= self.fixed_step;
                    self.simulated += self.fixed_step as f64;
                    self.ticks += 1;
                    steps.push(self.fixed_step);
                }
                self.alpha = self.accumulator / self.fixed_step;
                steps
            }
            ClockMode::Manual => Vec::new(),
        }
    }

    /// A script's own `step(seconds)` still counts as simulated time.
    fn record_manual(&mut self, seconds: f32) {
        self.simulated += seconds as f64;
        self.ticks += 1;
    }

    /// Clears frame state without losing the mode a script chose before `init()`.
    fn reset_runtime(&mut self) {
        self.previous = None;
        self.delta = 0.0;
        self.elapsed = Duration::ZERO;
        self.frames = 0;
        self.fps = 0.0;
        self.accumulator = 0.0;
        self.simulated = 0.0;
        self.ticks = 0;
        self.alpha = 0.0;
    }

    fn tick(&mut self, now: Instant) -> f32 {
        if let Some(previous) = self.previous {
            let elapsed = now.duration_since(previous);
            self.delta = elapsed.as_secs_f32();
            self.elapsed += elapsed;
            self.frames += 1;
            if self.elapsed >= Duration::from_millis(250) {
                self.fps = self.frames as f64 / self.elapsed.as_secs_f64();
                self.elapsed = Duration::ZERO;
                self.frames = 0;
            }
        }
        self.previous = Some(now);
        self.delta
    }
}

/// Seconds since the previous frame, zero for the first one.
fn tick() -> f32 {
    CLOCK.with(|cell| cell.borrow_mut().tick(Instant::now()))
}

fn reset_clock() {
    CLOCK.with(|cell| cell.borrow_mut().reset_runtime());
}

pub(crate) fn clock_plan(dt: f32) -> Vec<f32> {
    CLOCK.with(|cell| cell.borrow_mut().plan(dt))
}

pub(crate) fn clock_record_manual(seconds: f32) {
    CLOCK.with(|cell| cell.borrow_mut().record_manual(seconds));
}

pub(crate) fn clock_mode() -> ClockMode {
    CLOCK.with(|cell| cell.borrow().mode)
}

pub(crate) fn set_clock_mode(mode: ClockMode) {
    CLOCK.with(|cell| {
        let mut clock = cell.borrow_mut();
        clock.mode = mode;
        clock.accumulator = 0.0;
        clock.alpha = 0.0;
    });
}

pub(crate) fn clock_fixed_step() -> f32 {
    CLOCK.with(|cell| cell.borrow().fixed_step)
}

pub(crate) fn set_clock_fixed_step(seconds: f32) {
    if !seconds.is_finite() || seconds <= 0.0 {
        return;
    }
    CLOCK.with(|cell| {
        let mut clock = cell.borrow_mut();
        clock.fixed_step = seconds;
        clock.accumulator = 0.0;
        clock.alpha = 0.0;
    });
}

pub(crate) fn clock_max_catch_up() -> u32 {
    CLOCK.with(|cell| cell.borrow().max_catch_up)
}

pub(crate) fn set_clock_max_catch_up(count: u32) {
    CLOCK.with(|cell| cell.borrow_mut().max_catch_up = count.max(1));
}

pub(crate) fn clock_elapsed() -> f64 {
    CLOCK.with(|cell| cell.borrow().simulated)
}

pub(crate) fn clock_tick_count() -> u64 {
    CLOCK.with(|cell| cell.borrow().ticks)
}

pub(crate) fn clock_alpha() -> f32 {
    CLOCK.with(|cell| cell.borrow().alpha)
}

pub(crate) fn scene_handle() -> &'static Mutex<Scene> {
    SCENE.get_or_init(|| Mutex::new(Scene::new()))
}

/// Whether the window is currently holding the pointer for the camera.
pub(crate) fn pointer_grabbed() -> bool {
    RENDERER.with(|cell| {
        cell.borrow()
            .as_ref()
            .is_some_and(|renderer| renderer.pointer_grabbed())
    })
}

/// Hands the scene's pointer wish to the window, and reports what it managed.
pub(crate) fn apply_pointer_grab(wants: bool) -> bool {
    RENDERER.with(|cell| {
        cell.borrow_mut()
            .as_mut()
            .map(|renderer| renderer.set_pointer_grab(wants))
            .unwrap_or(false)
    })
}

fn locked() -> PyResult<std::sync::MutexGuard<'static, Scene>> {
    scene_handle()
        .lock()
        .map_err(|_| PyRuntimeError::new_err("the scene lock was poisoned"))
}

pub(crate) fn with_scene<T>(
    operation: impl FnOnce(&mut Scene) -> Result<T, SceneError>,
) -> PyResult<T> {
    let mut scene = locked()?;
    operation(&mut scene).map_err(scene_error)
}

fn scene_error(error: SceneError) -> PyErr {
    match error {
        SceneError::NodeDestroyed => DestroyedError::new_err("this node has been destroyed"),
        SceneError::MissingComponent => {
            PyRuntimeError::new_err("this node has no such engine component")
        }
        other => PyValueError::new_err(other.to_string()),
    }
}

fn render_error(error: carbine_render::RenderError) -> PyErr {
    PyRuntimeError::new_err(error.to_string())
}

fn needs_renderer() -> PyErr {
    PyRuntimeError::new_err("the renderer is not running; call carbine.init() first")
}

/// Reads the node behind an Object, an Entity, a Particle, a Terrain or a Sound
/// handle.
pub(crate) fn node_id_of(value: &Bound<'_, PyAny>) -> PyResult<NodeId> {
    object::handle_id(value).ok_or_else(|| {
        PyTypeError::new_err(
            "expected an Object, an Entity, a Particle, a Terrain, a Sound or a Video, or \
             None for the scene root",
        )
    })
}

#[pyfunction]
#[pyo3(signature = (width = 1280, height = 720, *, window = true, title = "Carbine"))]
fn init(width: u32, height: u32, window: bool, title: &str) -> PyResult<String> {
    let mut renderer = if window {
        Renderer::window(title, width, height)
    } else {
        Renderer::offscreen(width, height)
    }
    .map_err(render_error)?;

    let stored = remembered();
    renderer.set_monitor_sync(stored.monitor_sync);
    renderer.set_fps_cap(stored.fps_cap);

    let adapter = renderer.adapter().unwrap_or("unknown").to_owned();
    // The light ladder reads the machine, so the scene is told what machine that
    // is before any frame is drawn. A renderer that never got as far as a device
    // leaves the scene unreported, which is the headless answer.
    if let Some(hardware) = renderer.hardware() {
        with_scene(|scene| {
            scene.report_gpu(hardware.kind, hardware.vram);
            Ok(())
        })?;
    }
    RENDERER.with(|cell| *cell.borrow_mut() = Some(renderer));
    reset_clock();
    Ok(adapter)
}

/// The frame rate the window is told not to pass, `None` for no cap — which is how
/// it starts. Whatever comes back is the rate the frames settle at: the screen's,
/// when monitor sync is on and the screen is the lower of the two.
#[pyfunction]
#[pyo3(name = "setFpsCap")]
fn set_fps_cap(fps: Option<u32>) -> Option<u32> {
    let fps = fps.filter(|fps| *fps > 0);
    LIMITS.with(|cell| cell.borrow_mut().fps_cap = fps);
    match on_renderer(|renderer| renderer.set_fps_cap(fps)) {
        Some(limit) => limit,
        None => fps,
    }
}

/// The cap as it was last set, `None` when nothing was asked of the frames.
/// A fresh chess board. The rules live in `carbine-core`; this is just a handle to
/// one game, so two scripts can play two boards without sharing a position.
#[pyfunction]
fn chess() -> PyChess {
    PyChess::new()
}

/// The flat floor the world is born with, in meters.
#[pyfunction]
#[pyo3(name = "groundHeight")]
fn ground_height() -> f32 {
    with_scene(|scene| Ok(scene.ground_height())).unwrap_or(0.0)
}

/// Moves the flat floor. A negative value lets a walker fall below zero.
#[pyfunction]
#[pyo3(name = "setGroundHeight")]
fn set_ground_height(meters: f64) {
    let _ = with_scene(|scene| {
        scene.set_ground_height(meters as f32);
        Ok(())
    });
}

#[pyfunction]
#[pyo3(name = "fpsCap")]
fn fps_cap() -> Option<u32> {
    on_renderer(|renderer| renderer.fps_cap()).unwrap_or_else(|| remembered().fps_cap)
}

/// Whether the screen is in charge of the pace. On, every frame waits for its
/// refresh; off, the window draws as fast as the cap allows, which is how it starts.
/// Either way the lower of the two holds, so the same setting is safe on any
/// monitor. Returns the rate the frames settle at.
#[pyfunction]
#[pyo3(name = "setMonitorSync")]
fn set_monitor_sync(sync: bool) -> Option<u32> {
    LIMITS.with(|cell| cell.borrow_mut().monitor_sync = sync);
    on_renderer(|renderer| renderer.set_monitor_sync(sync)).unwrap_or_else(|| remembered().fps_cap)
}

#[pyfunction]
#[pyo3(name = "monitorSync")]
fn monitor_sync() -> bool {
    on_renderer(|renderer| renderer.monitor_sync()).unwrap_or_else(|| remembered().monitor_sync)
}

/// The refresh rate of the screen the window stands on, zero when there is none to
/// ask — an offscreen target, or a compositor that will not say.
#[pyfunction]
#[pyo3(name = "monitorHz")]
fn monitor_hz() -> u32 {
    on_renderer(|renderer| renderer.monitor_hz()).unwrap_or_default()
}

/// The rate the frames actually settle at: the lower of the cap and the screen,
/// `None` when neither holds them.
#[pyfunction]
#[pyo3(name = "fpsLimit")]
fn fps_limit() -> Option<u32> {
    on_renderer(|renderer| renderer.limit_fps()).unwrap_or_else(|| remembered().fps_cap)
}

/// Draws one frame: the keyboard and mouse are collected, the world steps by
/// the time the last frame took, and the result goes to the window.
#[pyfunction]
fn render() -> PyResult<()> {
    RENDERER.with(|cell| {
        let mut slot = cell.borrow_mut();
        let renderer = slot.as_mut().ok_or_else(needs_renderer)?;
        let dt = tick();
        let steps = clock_plan(dt);
        let frame = renderer.poll();
        let mut scene = locked()?;
        scene.update_input(&frame);
        for step in steps {
            scene.step(step);
            audio::sync(&mut scene, step, true);
            film::sync(&mut scene, Some(renderer), step);
        }
        let wants = scene.wants_pointer_grab();
        renderer.set_pointer_grab(wants);
        renderer.render(&scene).map_err(render_error)
    })
}

/// Saves the authored scene as a project folder: one folder per object, geometry
/// in `.glb`, audio in `.wav`/`.mp3`, and everything else in RON. Answers the path.
#[pyfunction]
#[pyo3(name = "saveProject")]
fn save_project(path: PathBuf) -> PyResult<String> {
    let scene = locked()?;
    let written = carbine_project::save(&scene, &path).map_err(project_error)?;
    Ok(written.display().to_string())
}

/// Loads a project folder, replacing the authored scene.
#[pyfunction]
#[pyo3(name = "loadProject")]
fn load_project(path: PathBuf) -> PyResult<()> {
    let mut scene = locked()?;
    carbine_project::load(&mut scene, &path).map_err(project_error)
}

fn project_error(error: carbine_project::ProjectError) -> PyErr {
    PyValueError::new_err(error.to_string())
}

/// A word from the aliens. Each call rolls one out of the canon; the scene is not
/// touched, so a script can ask whenever it likes without changing the game.
/// A small nod to the streamer. Like the alien, it touches nothing in the
/// scene and rolls from the wall clock so no engine seed moves forward.
#[pyfunction]
fn nick() -> &'static str {
    const WORDS: &[&str] = &[
        "Hey guys, Nick Eh 30 here — stay positive!",
        "It's Nick Eh 30, and we're not done yet.",
        "Stay positive. Keep grinding.",
        "Thanks for the support, eh?",
        "Another win for the positive squad.",
        "Nick Eh 30 — still got it.",
    ];
    let nanos = std::time::SystemTime::now()
        .duration_since(std::time::UNIX_EPOCH)
        .map(|time| time.as_nanos() as u64)
        .unwrap_or(0x3030_5EED_1234_0001);
    WORDS[(nanos as usize) % WORDS.len()]
}

#[pyfunction]
fn alien() -> &'static str {
    const WORDS: &[&str] = &[
        "ONLY AN ALIEN CAN DEFEAT A MITTEN",
        "MY GAMBIT MY LEGACY MY PRECIOUS",
        "ARE YOU NOT ENTERTAINED?!",
        "I have become alien, the destroyer of Caro-Kann",
        "She could beat humans, but not an alien.",
        "I PREMOVED THE GAME!! WHILE SHAVING!!!",
        "SHES UNBEATABLE? ALMOST, WITH THE SOLE EXCEPTION OF ME!",
    ];
    // A few operations on the wall clock, mixed so the low bits are not just the
    // same few nanoseconds every call. No dice from the engine's own seeds: an
    // easter egg should not move a generator forward.
    let nanos = std::time::SystemTime::now()
        .duration_since(std::time::UNIX_EPOCH)
        .map(|time| time.as_nanos() as u64)
        .unwrap_or(0x5EED_1234_ABCD_0001);
    let mixed = (nanos ^ (nanos >> 30)).wrapping_mul(0xbf58_476d_1ce4_e5b9);
    let mixed = (mixed ^ (mixed >> 27)).wrapping_mul(0x94d0_49bb_1331_11eb);
    let index = ((mixed ^ (mixed >> 31)) as usize) % WORDS.len();
    WORDS[index]
}

/// Seconds between the two most recent frames. The first frame reports zero.
#[pyfunction]
fn dt() -> f32 {
    CLOCK.with(|cell| cell.borrow().delta)
}

/// Measured FPS, refreshed every 0.25s of frame time; zero before a full sample.
#[pyfunction]
fn fps() -> f64 {
    CLOCK.with(|cell| cell.borrow().fps)
}

/// Advances the world by a number of seconds without drawing. Use it when the
/// frame pacing is yours, or when there is no window at all.
#[pyfunction]
fn step(seconds: f64) -> PyResult<()> {
    with_scene(|scene| {
        let seconds = seconds as f32;
        scene.step(seconds);
        audio::sync(scene, seconds, false);
        film::sync(scene, None, seconds);
        clock_record_manual(seconds);
        Ok(())
    })
}

#[pyfunction]
fn running() -> bool {
    RENDERER.with(|cell| {
        cell.borrow()
            .as_ref()
            .is_some_and(|renderer| renderer.is_running())
    })
}

#[pyfunction]
fn viewport() -> PyResult<(u32, u32)> {
    RENDERER.with(|cell| {
        cell.borrow()
            .as_ref()
            .map(|renderer| renderer.viewport())
            .ok_or_else(needs_renderer)
    })
}

/// Renders one frame and returns it as packed RGBA bytes, top row first.
#[pyfunction]
#[pyo3(name = "readPixels")]
fn read_pixels(py: Python<'_>) -> PyResult<Bound<'_, PyBytes>> {
    RENDERER.with(|cell| {
        let mut slot = cell.borrow_mut();
        let renderer = slot.as_mut().ok_or_else(needs_renderer)?;
        let scene = locked()?;
        let pixels = renderer.read_pixels(&scene).map_err(render_error)?;
        Ok(PyBytes::new(py, &pixels))
    })
}

#[pyfunction]
fn close() {
    if let Ok(mut scene) = locked() {
        for sound in scene.sound_nodes() {
            let _ = scene.set_sound_playing(sound.id, false);
        }
        for video in scene.video_nodes() {
            let _ = scene.set_video_playing(video.id, false);
        }
    }
    film::stop_all();
    audio::stop_all();
    RENDERER.with(|cell| *cell.borrow_mut() = None);
}

/// Throws away what a script made. A handle takes that node and its whole subtree
/// out of the tree; `"all"` clears the scene of every node, weather and disaster
/// alike, which is the one call a game wants at the end instead of one per object.
/// The camera, the backdrop and the light are settings rather than content, so
/// `destroy("all")` leaves them where the game left them.
#[pyfunction]
fn destroy(target: &Bound<'_, PyAny>) -> PyResult<()> {
    if let Ok(word) = target.extract::<String>() {
        if word.eq_ignore_ascii_case("all") {
            film::stop_all();
            audio::stop_all();
            return with_scene(|scene| {
                scene.clear();
                Ok(())
            });
        }
        return Err(PyValueError::new_err(format!(
            "{word} names no node: pass a handle or \"all\""
        )));
    }

    let id = node_id_of(target)?;
    audio::stop(id);
    film::stop(id);
    with_scene(|scene| scene.destroy(id))
}

/// Ends the scene, which is what `init()` started. Everything `destroy("all")`
/// takes goes, the player gives its camera back, and the window closes behind it.
/// The frame settings — the cap and the monitor sync — belong to the engine rather
/// than to the scene, so they stay as they were set.
#[pyfunction]
fn end() -> PyResult<()> {
    with_scene(|scene| {
        scene.reset();
        Ok(())
    })?;
    reset_clock();
    close();
    Ok(())
}

/// Creates an object: authored geometry in the world, a light with
/// `carbine.new("Light")`, which draws nothing and lights what stands near it, a
/// vehicle with `carbine.new("Vehicle")`, or a seat - `new("Seat")` for a passenger's,
/// `new("DriverSeat")` for the one that drives what it hangs on. A model anchor -
/// `new("Model")` - is a node waiting for a `.glb` to be hung on it as children.
/// `new("Terrain")` lays a map with the engine's defaults; `carbine.procedural.map()`
/// is the way to name its size, relief and seed as it is laid. `new("Sound")` is a
/// node that plays a `.wav` or `.mp3` without drawing anything. The handle comes back
/// as the class the node actually is, so a map answers as a `Terrain` and a sound as
/// a `Sound`.
#[pyfunction]
#[pyo3(signature = (kind, *, name=None, parent=None))]
fn new<'py>(
    py: Python<'py>,
    kind: &str,
    name: Option<String>,
    parent: Option<Bound<'py, PyAny>>,
) -> PyResult<Bound<'py, PyAny>> {
    let parent = parent.as_ref().map(node_id_of).transpose()?;
    let id = with_scene(|scene| scene.create(kind, name, parent))?;
    object::handle_for(py, id)
}

/// Spawns an actor. Without a `kind` it has no body and draws nothing.
#[pyfunction]
#[pyo3(signature = (kind=None, *, name=None, parent=None, position=None, health=1.0, damage=0.0))]
#[pyo3(name = "spawnEntity")]
fn spawn_entity<'py>(
    kind: Option<&str>,
    name: Option<String>,
    parent: Option<Bound<'py, PyAny>>,
    position: Option<Bound<'py, PyAny>>,
    health: f64,
    damage: f64,
) -> PyResult<Entity> {
    let parent = parent.as_ref().map(node_id_of).transpose()?;
    let position = position.as_ref().map(extract_vec3).transpose()?;
    let id = with_scene(|scene| {
        scene.spawn_entity(kind, name, parent, position, health as f32, damage as f32)
    })?;
    Ok(Entity::from_id(id))
}

#[pyfunction]
#[pyo3(name = "killEntity")]
fn kill_entity(entity: &Bound<'_, PyAny>) -> PyResult<()> {
    let id = node_id_of(entity)?;
    with_scene(|scene| scene.kill_entity(id))
}

/// Writes more of the same thing. Each copy hangs beside the original, starts where
/// it stood and is still, and from then on has its own place, turning and hit
/// points; its children come along as copies of their own. Left alone it makes one.
#[pyfunction]
#[pyo3(signature = (target, count = 1))]
fn duplicate<'py>(
    py: Python<'py>,
    target: &Bound<'py, PyAny>,
    count: usize,
) -> PyResult<Vec<Bound<'py, PyAny>>> {
    let id = node_id_of(target)?;
    let copies = with_scene(|scene| scene.duplicate(id, count))?;
    object::handles_for(py, copies)
}

/// The same as `duplicate`, and the copies tied to the original: a write about what
/// the thing *is* - color, skin, gravity, collider shape, a crowd's knobs - lands on
/// every member, while place, turning, size and hit points stay each member's own.
/// Text font size is shared configuration; its position and scale remain local.
/// Copying a twin joins the group it was copied from.
#[pyfunction]
#[pyo3(signature = (target, count = 1))]
#[pyo3(name = "linkDuplicate")]
fn link_duplicate<'py>(
    py: Python<'py>,
    target: &Bound<'py, PyAny>,
    count: usize,
) -> PyResult<Vec<Bound<'py, PyAny>>> {
    let id = node_id_of(target)?;
    let copies = with_scene(|scene| scene.link_duplicate(id, count))?;
    object::handles_for(py, copies)
}

#[pyfunction]
#[pyo3(name = "camera")]
fn get_camera() -> PyCamera {
    PyCamera::new()
}

#[pyfunction]
fn get_scene() -> PyScene {
    PyScene::new()
}

/// The screen overlay: `carbine.ui.new("square")`.
#[pyfunction]
fn get_ui() -> PyUi {
    PyUi::overlay()
}

/// The weather: `carbine.physics.new("earthquake")`.
#[pyfunction]
#[pyo3(name = "physics")]
fn get_physics() -> PyPhysics {
    PyPhysics::new()
}

/// The environment: `carbine.atmosphere.new("rain")`, `atmosphere.time("07:30")`.
#[pyfunction]
#[pyo3(name = "atmosphere")]
fn get_atmosphere() -> PyAtmosphere {
    PyAtmosphere::new()
}

/// The content generators: `carbine.procedural.particles(shape="circle")`.
#[pyfunction]
#[pyo3(name = "procedural")]
fn get_procedural() -> PyProcedural {
    PyProcedural::new()
}

/// The importer: `carbine.packager.image("assets/wood.png")`.
#[pyfunction]
#[pyo3(name = "packager")]
fn get_packager() -> PyPackager {
    PyPackager::new()
}

/// The WASD-and-mouse controller: `carbine.player().enabled = True`.
#[pyfunction]
#[pyo3(name = "player")]
fn get_player() -> PyPlayer {
    PyPlayer::new()
}

/// The authored nodes at the top of the scene tree, as their real handles.
/// This is the tree an editor walks; it excludes the root and the sun.
#[pyfunction]
fn objects<'py>(py: Python<'py>) -> PyResult<Vec<Bound<'py, PyAny>>> {
    let roots = with_scene(|scene| Ok(scene.authored_roots()))?;
    object::handles_for(py, roots)
}

/// The object kinds `new()` and `spawnEntity()` accept.
#[pyfunction]
fn kinds() -> Vec<&'static str> {
    let mut kinds = carbine_core::PRIMITIVE_KINDS.to_vec();
    kinds.push(carbine_core::LIGHT_KIND);
    kinds.push(carbine_core::MODEL_KIND);
    kinds.push(carbine_core::VEHICLE_KIND);
    kinds.push(carbine_core::SEAT_KIND);
    kinds.push(carbine_core::DRIVER_SEAT_KIND);
    kinds.push(carbine_core::TERRAIN_KIND);
    kinds.push(carbine_core::SOUND_KIND);
    kinds.push(carbine_core::VIDEO_KIND);
    kinds.push(carbine_core::WORLD_KIND);
    kinds.push(carbine_core::GROUNDPLANE_KIND);
    kinds.push(carbine_core::SKYCEILING_KIND);
    kinds.push(carbine_core::SKY_KIND);
    kinds.push(carbine_core::SPAWNPOINT_KIND);
    kinds
}

/// The ways a body can be read by the solver, for `obj.collisionType`.
#[pyfunction]
#[pyo3(name = "collisionTypes")]
fn collision_types() -> Vec<&'static str> {
    carbine_core::CollisionType::NAMES.to_vec()
}

/// How the edge of a shade is laid: `"straight"` weaves the readings of the cast
/// together, `"blocky"` keeps them in steps. Straight is what the world starts with.
#[pyfunction]
#[pyo3(name = "lightType")]
fn light_type() -> PyResult<String> {
    with_scene(|scene| Ok(scene.light_style().name().to_owned()))
}

/// Writes the light type and hands back what the world is now using.
#[pyfunction]
#[pyo3(name = "setLightType")]
fn set_light_type(name: &str) -> PyResult<String> {
    with_scene(|scene| {
        scene.set_light_style_name(name)?;
        Ok(scene.light_style().name().to_owned())
    })
}

/// The light types `carbine.lightType` takes.
#[pyfunction]
#[pyo3(name = "lightTypes")]
fn light_types() -> Vec<&'static str> {
    carbine_core::LightType::NAMES.to_vec()
}

/// The handlings a vehicle's `type` takes: `"arcade"`, where the nose decides the line
/// the car follows, and `"drift"`, where the tyres have a grip and it can be beaten.
#[pyfunction]
#[pyo3(name = "handlingTypes")]
fn handling_types() -> Vec<&'static str> {
    carbine_core::HandlingType::NAMES.to_vec()
}

#[pymodule]
fn _native(module: &Bound<'_, PyModule>) -> PyResult<()> {
    module.add_class::<PyAction>()?;
    module.add_class::<PyActions>()?;
    module.add_class::<PyChess>()?;
    module.add_class::<PyClock>()?;
    module.add_class::<Object>()?;
    module.add_class::<Entity>()?;
    module.add_class::<Particle>()?;
    module.add_class::<Terrain>()?;
    module.add_class::<Sound>()?;
    module.add_class::<Video>()?;
    module.add_class::<PyScene>()?;
    module.add_class::<PyUi>()?;
    module.add_class::<PyPhysics>()?;
    module.add_class::<Disaster>()?;
    module.add_class::<PyAtmosphere>()?;
    module.add_class::<PyProcedural>()?;
    module.add_class::<PyPackager>()?;
    module.add_class::<PyCamera>()?;
    module.add_class::<PySky>()?;
    module.add_class::<PyLight>()?;
    module.add_class::<PyPlayer>()?;
    module.add_class::<PyMouse>()?;
    module.add_class::<math::PyVec3>()?;
    module.add_class::<math::Vec3Iterator>()?;
    module.add_class::<math::PyQuat>()?;
    module.add_class::<mesh::PyMesh>()?;
    module.add_function(wrap_pyfunction!(init, module)?)?;
    module.add_function(wrap_pyfunction!(render, module)?)?;
    module.add_function(wrap_pyfunction!(set_fps_cap, module)?)?;
    module.add_function(wrap_pyfunction!(ground_height, module)?)?;
    module.add_function(wrap_pyfunction!(set_ground_height, module)?)?;
    module.add_function(wrap_pyfunction!(fps_cap, module)?)?;
    module.add_function(wrap_pyfunction!(set_monitor_sync, module)?)?;
    module.add_function(wrap_pyfunction!(monitor_sync, module)?)?;
    module.add_function(wrap_pyfunction!(monitor_hz, module)?)?;
    module.add_function(wrap_pyfunction!(fps_limit, module)?)?;
    module.add_function(wrap_pyfunction!(alien, module)?)?;
    module.add_function(wrap_pyfunction!(nick, module)?)?;
    module.add_function(wrap_pyfunction!(save_project, module)?)?;
    module.add_function(wrap_pyfunction!(load_project, module)?)?;
    module.add_function(wrap_pyfunction!(chess, module)?)?;
    module.add_function(wrap_pyfunction!(clock::clock, module)?)?;
    module.add_function(wrap_pyfunction!(actions::actions, module)?)?;
    module.add_function(wrap_pyfunction!(dt, module)?)?;
    module.add_function(wrap_pyfunction!(fps, module)?)?;
    module.add_function(wrap_pyfunction!(step, module)?)?;
    module.add_function(wrap_pyfunction!(running, module)?)?;
    module.add_function(wrap_pyfunction!(viewport, module)?)?;
    module.add_function(wrap_pyfunction!(read_pixels, module)?)?;
    module.add_function(wrap_pyfunction!(close, module)?)?;
    module.add_function(wrap_pyfunction!(destroy, module)?)?;
    module.add_function(wrap_pyfunction!(end, module)?)?;
    module.add_function(wrap_pyfunction!(new, module)?)?;
    module.add_function(wrap_pyfunction!(spawn_entity, module)?)?;
    module.add_function(wrap_pyfunction!(kill_entity, module)?)?;
    module.add_function(wrap_pyfunction!(duplicate, module)?)?;
    module.add_function(wrap_pyfunction!(link_duplicate, module)?)?;
    module.add_function(wrap_pyfunction!(get_camera, module)?)?;
    module.add_function(wrap_pyfunction!(get_scene, module)?)?;
    module.add_function(wrap_pyfunction!(get_ui, module)?)?;
    module.add_function(wrap_pyfunction!(get_physics, module)?)?;
    module.add_function(wrap_pyfunction!(get_atmosphere, module)?)?;
    module.add_function(wrap_pyfunction!(get_procedural, module)?)?;
    module.add_function(wrap_pyfunction!(get_packager, module)?)?;
    module.add_function(wrap_pyfunction!(get_player, module)?)?;
    module.add_function(wrap_pyfunction!(objects, module)?)?;
    module.add_function(wrap_pyfunction!(kinds, module)?)?;
    module.add_function(wrap_pyfunction!(collision_types, module)?)?;
    module.add_function(wrap_pyfunction!(light_type, module)?)?;
    module.add_function(wrap_pyfunction!(set_light_type, module)?)?;
    module.add_function(wrap_pyfunction!(light_types, module)?)?;
    module.add_function(wrap_pyfunction!(handling_types, module)?)?;
    module.add_function(wrap_pyfunction!(input::key, module)?)?;
    module.add_function(wrap_pyfunction!(input::pressed, module)?)?;
    module.add_function(wrap_pyfunction!(input::released, module)?)?;
    module.add_function(wrap_pyfunction!(input::keys, module)?)?;
    module.add_function(wrap_pyfunction!(input::mouse, module)?)?;
    module.add_function(wrap_pyfunction!(input::grab_mouse, module)?)?;
    module.add_function(wrap_pyfunction!(input::inject_key, module)?)?;
    module.add_function(wrap_pyfunction!(input::inject_mouse, module)?)?;
    module.add_function(wrap_pyfunction!(input::inject_button, module)?)?;
    module.add("__version__", env!("CARGO_PKG_VERSION"))?;
    module.add("DestroyedError", module.py().get_type::<DestroyedError>())?;
    Ok(())
}

#[cfg(test)]
mod clock_tests {
    use super::*;

    #[test]
    fn first_frame_has_no_elapsed_sample() {
        let mut clock = Clock::new();
        assert_eq!(clock.fps, 0.0);
        assert_eq!(clock.tick(Instant::now()), 0.0);
        assert_eq!(clock.fps, 0.0);
        assert_eq!(clock.frames, 0);
    }

    #[test]
    fn fps_waits_for_a_quarter_second_and_uses_all_elapsed_time() {
        let mut clock = Clock::new();
        let start = Instant::now();
        clock.tick(start);
        clock.tick(start + Duration::from_millis(50));
        clock.tick(start + Duration::from_millis(200));
        assert_eq!(clock.fps, 0.0);
        clock.tick(start + Duration::from_millis(250));
        assert_eq!(clock.fps, 12.0);
        assert_eq!(clock.elapsed, Duration::ZERO);
        assert_eq!(clock.frames, 0);
    }

    #[test]
    fn fps_holds_between_windows_and_refreshes_from_new_samples() {
        let mut clock = Clock::new();
        let start = Instant::now();
        clock.tick(start);
        clock.tick(start + Duration::from_millis(250));
        assert_eq!(clock.fps, 4.0);
        clock.tick(start + Duration::from_millis(300));
        assert_eq!(clock.fps, 4.0);
        clock.tick(start + Duration::from_millis(500));
        assert_eq!(clock.fps, 8.0);
        clock.tick(start + Duration::from_millis(1000));
        assert_eq!(clock.fps, 2.0);
    }

    #[test]
    fn a_slow_frame_replaces_fast_fps_without_clamping_the_interval() {
        let mut clock = Clock::new();
        let start = Instant::now();
        clock.tick(start);
        for frame in 1..=5 {
            clock.tick(start + Duration::from_millis(frame * 50));
        }
        assert_eq!(clock.fps, 20.0);
        assert_eq!(clock.tick(start + Duration::from_millis(2250)), 2.0);
        assert_eq!(clock.fps, 0.5);
    }

    #[test]
    fn zero_length_frames_never_divide_by_zero() {
        let mut clock = Clock::new();
        let start = Instant::now();
        for _ in 0..10 {
            assert_eq!(clock.tick(start), 0.0);
            assert_eq!(clock.fps, 0.0);
        }
        clock.tick(start + Duration::from_millis(250));
        assert!(clock.fps.is_finite());
    }

    #[test]
    fn resetting_drops_complete_and_partial_samples() {
        let mut clock = Clock::new();
        let start = Instant::now();
        clock.tick(start);
        clock.tick(start + Duration::from_millis(250));
        clock.tick(start + Duration::from_millis(300));
        assert!(clock.fps > 0.0);
        assert!(clock.frames > 0);
        clock = Clock::new();
        assert_eq!(clock.fps, 0.0);
        assert_eq!(clock.delta, 0.0);
        assert_eq!(clock.frames, 0);
        assert_eq!(clock.elapsed, Duration::ZERO);
        assert_eq!(clock.tick(start + Duration::from_secs(60)), 0.0);
        assert_eq!(clock.fps, 0.0);
    }
}
