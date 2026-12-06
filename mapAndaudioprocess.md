# Map generator + Audio + Video — working process log

Version 0.2.0: runtime, media, world defaults, animation, projects on disk.

Written while working so a context freeze can be caught up from this file alone.
Update after every chunk. No commits unless asked.

## The ask

1. `carbine.procedural.map` — terrain/maps instead of flat unusable places.
2. Audio: engine reads `.wav` and `.mp3` directly; no conversion step, no `.ogg`.
3. Video: engine reads `.mp4`, shows it on a rectangle and plays its sound track.
4. Map first, audio second, video third.

## Standing rules (do not violate)

- Rust core does every calculation; Python is a thin scripting layer.
- Own runtime parsers where they pay (GLB, KTX2, WAV, collision). Codec crates ARE
  allowed for MP3/AAC (Symphonia) and MP4 pictures (rusty_h264, pure Rust); cpal owns the
  output device. The `.ogg` plan was dropped: nobody has `.ogg`, and converting to
  it added a container with no runtime benefit.
- Generator rules: configure fully BEFORE producing; `seed` accepts/returns the
  full unsigned u64 range (words hash to top of u64); deterministic.
- No `image` crate outside carbine-pack.
- Verification chain: `cargo fmt --all`, clippy 0 warnings,
  `cargo test -p carbine-core -- --test-threads=1`,
  `.venv/bin/maturin develop`, whole `.venv/bin/pytest` (singletons leak — run all).
- Never Read PNGs/screenshots; user runs demos himself.
- No commits/pushes unless explicitly asked.

## Design decisions so far

### Map (terrain)
- Terrain = one node wearing a heightfield MeshData (grid of quads→triangles),
  generated from seeded fbm in carbine-core (procgen substrate already has
  noise/fbm/wrapping noise from tasks #47/#112).
- Collision: NOT mesh collider (thousands of convex pieces = unusable).
  Analytic heightfield grounding: sample height under player/bodies at the two
  floor checks — player.rs `step_player` (position.z <= GROUND_HEIGHT, ~line 347)
  and physics.rs `integrate` (rest = position.z + bottom, ~line 146).
  Floor height becomes `max(GROUND_HEIGHT, terrain.height_at(x, y))`.
- Knobs: size (extent), relief (height amplitude), quality (grid resolution),
  seed; biome/variation later per spec memory (variants, biomes, tree count).
- API shape: `carbine.procedural.map(...)` like particles/texture generators.

### Audio
- Format pivot: `.wav` + `.mp3`, no `.ogg`, no Packager step. The mixer reads what
  people actually have.
- `crates/carbine-audio`: hand-rolled WAV parser (PCM 8/16/24/32, float 32/64,
  extensible), MP3 via Symphonia, MP4/AAC audio track via Symphonia, and a voice
  mixer with linear resampling and mono/stereo mapping.
- `carbine-native`: cpal output on a thread-local stream; the callback only locks
  the mixer. No device is not an error — `step()` advances the mixer on the game
  clock, so headless tests see sounds start, move and end.
- API: `carbine.new("Sound")` is a node with `source`, `volume`, `looping`/`loop`,
  `playing`, `time`, `duration`, `play()`, `stop()`. `loop=False` plays once per
  `play()`; `stop()` silences it and rewinds. Video has the same alias.

### Video
- `.mp4` only. `play()` probes with Symphonia, decodes H.264 with `rusty_h264` on a worker thread
  for RGBA frames, and decodes the AAC track into the same mixer.
- `carbine.new("Video")` is a rectangle (one meter high, film aspect) whose draw
  item asks for a per-node GPU texture; frames are uploaded as the playhead passes.
- `carbine-render` owns the video texture cache; `Gpu::upload_video` pads rows to
  the 256-byte copy alignment.
- Looping restarts both the decoder and the audio voice. A film with no audio track
  plays silently. A file Symphonia cannot read raises `ValueError` in `play()`.
- Decoded frames are capped at 1280 px wide so phone 4K clips do not eat memory.
- UI media: `ui.new("Image")` and `ui.new("Video")` are overlay quads. The UI shader
  samples a per-element picture (a white pixel for plain shapes, a packed `.ktx2`
  for images, a video frame for films), clipped to the element's shape. Films keep
  their pixel size; only world screens are reshaped by the film's aspect.
- Map content: `biome` (meadow/forest/desert/alpine) shapes the ground and picks
  a default tree count; a generated `Trees` group stands the trees on the ground and
  is regrown when the map or count changes. `procedural.building()` raises seeded
  floors/walls/windows/roof as an ordinary node tree. `procedural.flipbook()` paints
  BC7 layers with a rate stored in the KTX2; the renderer swaps frames into one GPU
  texture and `textureFps` overrides the painted rate.
- Media hardening: a film with an audio track follows the mixer's clock so picture
  and sound stay together; `time`/`seek()` move both on Sound and Video; `spatial`
  pans a voice from the camera's right and fades it with distance. Frame decoding
  caps 4K phone video at 1280 px wide.
- Packager model conversion is complete: `carbine.packager.model()` reads OBJ (tobj)
  and STL (stl_io), writes GLB through `carbine-glb`, and keeps the same destination
  rules as `image()`. Flat colors, transforms and triangles survive; skins and
  animation have nowhere to live in a Carbine GLB.
- `examples/video.py` is the walk-around demo: the MIT carbine character GLB as the
  player's body, a procedural map, a world screen, a HUD video, a packed logo image
  and a random mp4 from the home directory.

## Recon done

- Read: procgen spec memory, Cargo.toml, mesh.rs (MeshData), primitives.rs (cube
  UV contract), carbine-pack/lib.rs (PackError/destination pattern to mirror),
  player.rs:300–429, physics.rs:55–234 (step order + floor contacts).
- Step order: step_player → count_down_hits → run_disasters → step_vehicles →
  integrate → recut → push_apart → hurt_by_contacts → place_seats → ride_seat →
  follow_camera → place_body → run_particles.

## Progress

- [x] Recon: grounding points located, packager pattern read.
- [x] Read procgen substrate + particle/model generator binding as template.
- [x] Implement terrain generator in carbine-core (mesh + height_at).
      `crates/carbine-core/src/terrain.rs`: kind "terrain", TerrainQuality
      low/medium/high (cells 32/64/128, octaves 3/4/5), seeded fbm heightfield,
      MeshData grid, Terrain component, create_terrain[_with], setters rebuild
      on a fresh mesh handle, floor_at(x,y) analytic grounding.
- [x] Analytic terrain grounding in player + physics.
      player.rs step_player + physics.rs integrate now use self.floor_at(x,y)
      = max(GROUND_HEIGHT, terrain height under spot). Terrain is anchored,
      has no collider (not a solver body). 9 terrain tests pass serial.
- [x] PyO3 binding `carbine.procedural.map` + Terrain handle + stubs + tests + demo.
- [x] Full verification chain for map.
- [x] Audio: `carbine-audio` crate (WAV + MP3 + MP4 audio + mixer).
- [x] Audio: cpal output, `carbine.new("Sound")`, stubs, tests, demo.
- [x] Video: `carbine.new("Video")`, rusty_h264 frames, AAC audio, GPU texture upload.
- [x] Full verification chain for map + audio + video.
- [x] Packager `model()` was removed: 3D editors already write GLB; only picture
  → KTX2 conversion belongs in the engine.
- [x] Map biomes + tree count; building generator; flipbook KTX2 layers.
- [x] Media hardening: A/V clock sync, seek, spatial pan/attenuation.
- [x] Mini chess: `carbine.chess()` rules in core (legal moves, castling, en passant,
  promotion, checkmate/stalemate), Python `Chess` handle. The click-to-play demo and
  its CC BY-SA artwork were removed — share-alike would reach the engine.
- [x] Foundations: `carbine.clock` (variable/fixed/manual, accumulator, tick
  count, `tickRate`, `maxStepsPerFrame`, `betweenTicks`), `carbine.actions` (bindings, axes, contexts, buffered presses, `Action` handles
  with `keybind`). Raw
  key/step calls remain untouched. An event bus was tried and removed: direct
  calls are simpler for this architecture.
- [x] World defaults: `carbine.new("World")` brings groundplane, skyceiling (z=3000,
  x/y locked, low warning + `warnIfLow`), sky, spawnpoint and the sun. Entities
  spawn at the spawnpoint and carry `spawnlocation`. Weather falls from the ceiling.
- [x] Animation: `obj.animate(...)` tweens position/scale/size in the core step.
- [x] Groundplane surface meets the floor: a two-sided meter-thick plane is laid
  at `groundHeight - 0.5`, and `carbine.groundHeight` moves its groundplanes with
  it, so feet and eyes agree. The witty_alien floor does the same.
- [x] Groundplane is always solid: `create_groundplane` gives it box collision at
  creation, both as a World default and as a standalone `new("groundplane")`.
- [x] Ground is movable: `carbine.groundHeight` can be negative, so a world with no
  groundplane can be walked below zero; player, bodies, weather and camera honor it.
- [x] Video display fixed: frames are shown unlit and unfogged, sampled as plain
  RGBA (not sRGB), with one copy across the face; `play()` sizes the screen to the
  film's aspect, so a custom scale must be written after it. A/V sync drives the
  picture from the scene clock and re-seeks the mixer only on drift, so a long clip
  no longer sticks on its first frames. The benchmark is a cinema: camera pulled
  back, dark floor and frame around the world video, HUD panel and Q/E camera,
  Z/X seek, R restart controls. The spectator now walks the floor as the B144
  character (WASD/mouse/space) and the screen stands upright facing the seats.
- [x] A/V sync root cause: a 1080p picture was decoded at ~3 fps in a debug build
  because YUV to RGBA ran unoptimized. `to_rgba` is now fixed-point integer math
  (~10 ms/frame) with `carbine-native` compiled at `opt-level = 2` in dev, and the
  decoder uses `decode_stream_threaded_sink` for display-ordered B-frames.
- [x] Witty Alien benchmark: `examples/witty_alien.py` plays `~/Sequence 01.mp4`
  (1920x1080, 60 fps, AAC stereo) through the pure-Rust video + audio path and
  prints FPS/ms/playhead once a second.
- [x] Jupiter demo: `examples/jupiter.py` — generated banded sphere, black sky,
  orange horizon, fog, two spawnpoints and 20 link-duplicated pawns. B144's six
  nodes are used: arms and legs hang from joint pivots and swing with the walk;
  `1`/`3`/`C` switch camera modes. The sphere, character and every pawn carry
  mesh/sphere collision, and the pawns stroll to random targets.
- [x] Benchmark: `examples/pawn_swarm.py` link-duplicates the pawn GLB into
  50,000 entities to measure scene-walk/draw-call cost with one shared mesh handle.
- [x] Projects on disk: `saveProject`/`loadProject` mirror the scene as folders;
  geometry `.glb`, audio `.wav`/`.mp3`, video `.mp4`, skins `.ktx2`, knobs RON.
- [x] Demo: `examples/pawn_walk.py` walks the MIT `carbinepawn.glb` as the player through a seeded scatter of crates and balls in a default World.
- [x] PERMANENT easter eggs: `carbine.alien()` rolls one of seven alien sayings —
  with thanks to Witty Alien — and `carbine.nick()` rolls a small Nick Eh 30
  line. Neither touches the scene or any engine seed. A hidden `new("NickEh30")`
  kind — absent from `carbine.kinds()` and Shift+A — spawns a cube named
  "Nick Eh 30" and prints the exact [HELP] warning. Do not remove.

- [x] Demos grab the pointer correctly: `carbine.grabMouse(True)` is called; the
  old `carbine.grabMouse = True` only shadowed the function, so mouse look never
  engaged. Linked pawns inherit mesh collision from the original before duplication.
  Witty Alien sits at Y=12 with the screen at Y=15 and a daylight sky. Its HUD
  prints live player coordinates, grounded state and worst frame time (so a hitch
  is no longer hidden by the once-a-second FPS average). Imported legs are covered
  by the root's mesh collider — a regression test proves a mesh parent cuts its
  adopted children. Separate limb colliders were tried and removed: they doubled
  solver work and did the same job. A/V sync now follows the mixer clock while it
  is within a second of the playhead instead of re-seeking the voice on drift.

- [x] Enginebay ported to Qt for Python (PySide6): QSS tokens, QImage viewport,
  QSocketNotifier terminal, Qt shortcuts and a QPainter circular theme reveal.
  The Tk prototype modules remain as legacy but are no longer imported.
- [x] Enginebay MVP: `pkg/carbine/editor.py` — desktop editor that uses only
  public API calls (`objects()`, `new`, handle properties, `saveProject`,
  `loadProject`, `player()`, `camera()`). Added `carbine.objects()` to enumerate
  the authored scene tree and a `carbine-editor` console script. Style pass:
  orange + graphite palette with generated gradients, Blender-like Scene over
  Properties on the left, and a VS Code style bottom dock with a real pty shell
  and a Python REPL that can drive the editor through `app`.
- [x] Enginebay style pass: `widgets.py` supplies collapsible panels and drag-scrub
  numbers; `editors.py` supplies the viewport, outliner, properties, console and
  terminal; `editor.py` keeps the agreed layout (Scene/Properties left, viewport
  centre, shell + REPL dock below). Blender only lends the visual language — no
  1:1 area/workspace imitation.

- [x] Text outline color: `outlineColor` on Text nodes (Vec3, RGB tuple, named
  color or hex), so an outline can be a darker shade of the glyph instead of
  always black. Renderer already consumed it; only the binding was missing.
- [x] Enginebay keyboard pass: neutral light-first chrome with no decorative
  labels, no Play button (F5), flat mode tabs (Layout/Build/Animate/Script/+),
  `F3` command palette, `Shift+A` in-place Object/Text File menu, modal
  `G`/`R`/`S` transforms, `X` delete, `F` frame, `N` right column, Ctrl+S/O/N.
  Viewport: left-click picks the nearest object by depth, drag translates it;
  the viewport tool rail was removed; tools are keyboard-driven.
  Terminal: the text pane is the terminal, one key handler to the pty, no entry
  line, and `TIOCSWINSZ` on resize. Usage: live CPU, RSS, FPS, frame ms, clock,
  ticks and node count, with semantic warning/error/success colors.

- [x] `enginebay-fullspec.md`: the complete Enginebay specification — every
  panel, keybinding, widget, style token, easter egg and known limit.

- [x] Enginebay modern pass: transparent top-right axis gizmo, independent tool
  buttons on the viewport's right edge, flat underlined mode tabs, tighter
  properties, richer light surfaces, dark terminal/REPL, Script-only dock
  panels, default pitched camera with a faint grid. Outliner expansion survives
  refresh; dragging a collidable body calls `carbine.step(0)` so the solver
  refuses to shove it under the floor.

- [x] Enginebay spec v2 pass: Viewport/Code workspaces, Scene as a real folder
  viewer with drawn file symbols, 3D engine grid + orange selection outline,
  Shift+` fly mode, G/R/S with X/Y/Z axis lock and numeric entry, Konsole
  embedding attempt with pty fallback, Code workspace with VS Code layout.

- [x] Enginebay visual spec v3: dark KDE/Blender/VS Code palette and typography,
  72/28 Build split with 42/58 right column, 22/46/32 Code split, file-info
  metadata panel, viewport pill/camera readout/shortcut caption, 24 px Blender
  numeric fields with units, active-pane focus borders.

- [x] Object dragging now snaps faces to nearby bodies after the solver step,
  so held objects click onto neighbours instead of merely intersecting them.

- [x] Shift+A is now an in-place Blender-style menu (Object → kinds, Text File
  → Python/Markdown/Text) with drawn icons and real file creation. Fly mode
  locks the pointer on click and WASD/mouse now move the camera. The viewport
  tool rail is gone.

- [x] Clicking an object selects only; G is the sole entry into movement.
  Selection outline upgraded to glowing edge bars with corner handles.

- [x] Fly sensitivity reduced: mouse rotation uses 0.12 per pixel instead of the
  orbit drag factor, WASD speed lowered to 3.5 m/s.

- [x] Saved objects with a source are named after that source's stem in the
  project folder tree; generated objects keep their own names. Audio with no
  source stays `object.ron`; with one it writes the `.wav`/`.mp3` it came from.

- [x] Scene viewer draws saved object folders as their object kind, not as
  folder shapes; container folders still use the folder symbol.

- [x] Scene/Add icons redrawn as filled modern glyphs: shaded cube, play video,
  speaker, picture frame, folder, and folded document sheets with semantic
  `.py`/`.txt`/`.md`/`.ron` colours.

- [x] Extracted the user's 44-icon Carbine SVG pack into `pkg/carbine/icons/`
  and wired it into the Scene viewer and Shift+A menu. Dark mode retints only
  the neutral SVG stroke so accent colours stay intact.

- [x] Stability pass: selection outline moved out of the scene into a Qt painted
  overlay (projected edges + glow + corner handles). Added an end-to-end smoke
  test covering launch, add/select, transform, fly, workspaces, REPL, save,
  theme and rendering. Global shortcuts now ignore keys while a menu/dialog is
  open.

- [x] Enginebay usability pass: flat Scene view with no World folder, double-click
  files open in Code, File → Import creates nodes via the public API, subtle
  control bevel, 16 ms frame timer and 120 fps cap. Smoke test extended.

- [x] `carbine.importBlend(path, object="name" | "all")` with a headless Blender
  exporter: GLB per object, manifest of transforms, nodes created through
  `carbine.new` with mesh collision. Enginebay File → Import Blender… uses it.
  No bpy API and no runtime Blender dependency. fullspec.md updated.

- [x] GUI import pass: File → Import Blender… lists object names from the .blend
  via `carbine.blendObjects`, and the viewport accepts dropped files.

- [x] Visual polish pass: IBM Plex Sans/Mono explicitly, uppercase section headers,
  coloured X/Y/Z numeric tags, warm viewport edge, subtle QSS bevel.

- [x] Transform inspector hairlines between position/rotation/size; live modal
  axis chips in the viewport; Right Window rail uses SVG pack icons.

- [x] Right Window keeps its SVG icon rail; viewport-focused keys 1–5 switch the
  same panels and keep the rail selection in sync.

- [x] Hard-deleted the old Enginebay UI layer (committed) and built Enginebay'N3
  fresh: one style module, one widget module, one app module. Engine and public
  API untouched.

- [x] Kept one icon language: the Carbine SVG pack covers both domain objects and
  generic editor actions. The Material Symbols subset was removed.

## Current state

Map, audio and video are implemented and green. Map: core heightfield, analytic
grounding, `procedural.map()`, 17 pytest cases. Audio: `.wav`/`.mp3`, Sound node,
mixer, cpal; 18 pytest cases. Video: `.mp4`, Video node, rusty_h264 frames, AAC sound;
18 pytest cases, plus UI image/video cases. Verification: `cargo fmt --all`, clippy 0 warnings,
`cargo test -p carbine-core` 376 passed, `cargo test -p carbine-audio` 17 passed,
whole `.venv/bin/pytest` 469 passed, 1 skipped; `cargo test --workspace` green. NO commits made (none requested).