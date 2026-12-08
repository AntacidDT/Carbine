# Carbine — Full Specification (0.2)

The complete engine surface as it stands: every subsystem, every API entry, and the
mechanisms underneath them. Written against the live code — the Python stub
(`pkg/carbine/__init__.pyi`) is the contract, the Rust crates are the truth behind it.

Version **0.2.0**. Status markers: everything below is **implemented**.

---

## 1. What Carbine is

- A 3D game engine: **Rust does every calculation**, Python is a thin scripting layer.
  The native module (`carbine._native`, PyO3) holds the scene, the solver, the
  generators and the renderer; a script only asks and writes.
- **z-up world**, meters and seconds throughout. `size = (length, width, height)`
  along x, y, z. Perspective camera is the default; orthographic is a mode.
- **Common formats in, no conversion detour**: objects `.glb`, images `.ktx2`,
  audio `.wav`/`.mp3`, video `.mp4`. The Packager converts pictures into `.ktx2`
  and authored models into `.glb`; audio and video are read where they are. The
  engine keeps one loader per class.
- **Own runtime parsers where they pay**: GLB reader, KTX2 reader, WAV reader,
  hand-rolled GJK/EPA collision. Codec crates are allowed for the formats it would
  be irresponsible to re-implement: MP3 (pure-Rust Symphonia), MP4 audio (AAC via
  Symphonia), and MP4 pictures (`rusty_h264`, pure Rust). cpal owns the output device.
- Desktop first, GPLv3 with exception. Projects are folders of RON and native assets
  (`.glb`, `.wav`/`.mp3`, `.mp4`, `.ktx2`), so a shell and Git see the world.
- Self-hosted accounts and 5-player P2P are planned. Editor layer ("Enginebay")
  rides the same core.
- Keep it simple: understandable APIs over realism. `gravityPull = 10` is Earth;
  no gravity vectors, presets or drag knobs.

### Workspace

| Crate | Job |
|---|---|
| `carbine-core` | Scene/ECS (bevy_ecs), transforms, physics, player, vehicles, particles, lights, atmospheres, procgen substrate, texture + terrain generators |
| `carbine-render` | wgpu renderer, winit window, sky/shadow/UI passes, frame pacing, input collection |
| `carbine-audio` | WAV parser, MP3/MP4-audio decoding, voices and mixing (no device) |
| `carbine-glb` | Own GLB container reader + minimal writer, Y-up→Z-up crossing |
| `carbine-ktx` | Own KTX2 reader + BC7 packer interface (decoder-free loader) |
| `carbine-pack` | The Packager: authored file in, engine format out (only crate that knows PNG/OBJ/STL) |
| `carbine-project` | Project folders: one directory per object, `.glb` geometry, audio files and RON knobs |
| `carbine-native` | PyO3 bindings — the whole Python surface, cpal output, pure-Rust MP4 decoding |

Python package: `pkg/carbine` (`__init__.py` + `_native` + `.pyi` stubs).
`import carbine` stands alone; `atexit` closes the engine cleanly if the script never does.

---

## 2. Module-level API (`carbine.*`)

### Lifecycle

| Entry | Signature | Meaning |
|---|---|---|
| `init` | `init(width=1280, height=720, *, window=True, title="Carbine") -> str` | Start the engine; returns the GPU adapter name (`"unknown"` if no device was reached). `window=False` is the headless/offscreen path. |
| `render` | `render() -> None` | Draw one frame (and collect input). |
| `running` | `running() -> bool` | Whether the window is still open. |
| `viewport` | `viewport() -> tuple[int, int]` | Current drawable size in pixels. |
| `readPixels` | `readPixels() -> bytes` | Last frame's pixels (replay/tooling). |
| `close` | `close() -> None` | Shut the renderer down. Registered with `atexit`. |
| `destroy` | `destroy(target: Object \| Entity \| Particle \| Terrain \| Sound \| Video \| str) -> None` | A handle: that node + its whole subtree. `"all"`: every authored node (objects, actors, UI, crowds, weather, maps, sounds, films) + all disasters. Camera, backdrop, player settings and the sun stay — they are settings, not content. |
| `end` | `end() -> None` | `init()` in reverse: brand-new scene, player gives up camera and pointer, window closes. Frame limits survive (engine settings, not scene content). |

### Creation and copies

| Entry | Signature | Meaning |
|---|---|---|
| `new` | `new(kind, *, name=None, parent=None) -> Object \| Terrain \| Sound \| Video` | One world node of `kind` (see `kinds()`). Returns the class the node is: an `Object` for geometry/light/model/vehicle/seat, a `Terrain` for `"terrain"` (a map laid with the engine's defaults — use `procedural.map()` to name its size/relief/seed as it is laid), a `Sound` for `"sound"` and a `Video` for `"video"`. |
| `spawnEntity` | `spawnEntity(kind=None, *, name=None, parent=None, position=None, health=1.0, damage=0.0) -> Entity` | An actor: a node with hit points. `kind` skins its body. |
| `killEntity` | `killEntity(entity) -> None` | Deal death through the engine's own rules. |
| `duplicate` | `duplicate(target, count=1) -> list[...]` | Independent copies beside the original, standing where it stood, at rest. Everything carried: size, color, skin, gravity, collider cut, UI knobs, crowd knobs + its air, a map's hills, and the branch under it as copies. Each copy then owns its place, turning, size and health. Returns the class the node is (Object/Entity/Particle/Terrain/Sound/Video). `count=0` makes none. |
| `linkDuplicate` | `linkDuplicate(target, count=1) -> list[...]` | Copies tied in one configuration group (Blender-style linked data). **Shared writes** (what a thing *is*): color, `transparent`, `texture`, `textureTiling`, `gravity`, `gravityPull`, `mass`, `anchored`, `collision`, `collisionType`, actor `hitPause`/`stayAfterDeath`, UI `corner`/`polygon`/`outline`, vehicle `type`/`topSpeed`/`turnRate`/`grip`, every particle knob except `active`, a map's `relief`/`quality`/`seed`/`size`, Text content/size/wrap/outline. **Local writes** (where/what's left): `position`, `rotation`, `size` (bodies), `scale`, `health`, `damage`, `visible`, crowd `restart()`. A copy of a member joins its group; plain `duplicate` leaves the group; the original gains a group only when first link-copied. Linked maps share their hills but not their place. |

### Registers and lookups

| Entry | Meaning |
|---|---|
| `scene` | The `Scene` register (root, sun, counts). |
| `ui` | The `Ui` register (pixel overlay). |
| `physics` | The `Physics` register (disasters). |
| `atmosphere` | The `Atmosphere` register (sky, light, time, fog, weather). |
| `procedural` | The `Procedural` generators. |
| `packager` | The `Packager` importer: `image()` (pictures → `.ktx2`). |
| `chess()` | A fresh `Chess` board; the rules live in `carbine-core`. |
| `saveProject` / `loadProject` | The scene as a folder of objects, readable with `ls`. |
| `clock` | Frame timing: variable/fixed/manual, accumulator, tick count. |
| `actions` | Optional named inputs over raw keys and mouse buttons. |
| `camera()` | The `Camera` handle. |
| `player()` | The `Player` controller handle. |
| `mouse()` | The `Mouse` read-only state. |
| `objects()` | Top-level authored nodes as their real handles; the scene tree an editor walks. The root and the sun are settings and are excluded. |
| `importBlend` | `importBlend(path, object="all", *, into=None) -> Object \| list[Object]`. Imports a Blender object by name, or every mesh with `"all"`. Blender runs headlessly as an authoring tool; the result is GLB and normal Carbine nodes. |
| `kinds()` | What `new` accepts: `cube, plane, sphere, rectangle, square, cylinder, cone, light, model, vehicle, seat, driverSeat, terrain, sound, video, world, groundplane, skyceiling, sky, spawnpoint`. |
| `collisionTypes()` | `["box", "sphere", "mesh"]`. |
| `lightTypes()` | `["straight", "blocky"]` (shade-edge looks). |
| `handlingTypes()` | `["arcade", "drift"]`. |

### `world` and the things it brings
`new("World")` is a node holding the five objects a playable world starts with: a
green `groundplane` (a 1000 m plane with box collision from birth, authored content
you can delete), an invisible
`skyceiling` at **z = 3000**, a `sky` marker and a `spawnpoint`. All are ordinary
objects with the normal node surface. The sun stays at the scene root so destroying
the world does not take the daylight with it.

`skyceiling` is the height weather is laid over: in a world that has one, rain, snow
and ash spawn above it and follow the viewer in x and y. A bare scene with no ceiling
keeps its old veil around the eyes. Its own x and y cannot be written — the ceiling is
always overhead. A height below **z = 15** prints:

```
[WARNING]: Skyceiling is very low. To turn off warning, add skyceiling.warnIfLow = False.
```

`warnIfLow` is on by default; `skyceiling.warnIfLow = False` silences it.

`spawnpoint` is where an entity with no position of its own appears. An `Entity`'s
`spawnlocation` reads the point it came from; writing one puts the actor there at once.

### Clock and actions
Two optional layers sit beside the raw API; nothing is replaced.

`carbine.clock` has `mode` (`variable` default, `fixed`, `manual`), `tickRate`
(ticks per simulated second, like Minecraft's 20 TPS — default 60) and
`maxStepsPerFrame` (how many missed ticks one frame may run after a stall — default
5). Read-only: `elapsed`, `tickCount`, `betweenTicks`, `dt`, `fps`. Fixed mode spends
whole ticks from an accumulator; manual mode leaves stepping to `carbine.step()`.
`clock.manual()` and `clock.reset()` are helpers. The older `fixedStep`,
`maxCatchUp` and `alpha` names remain as aliases.

`carbine.actions` names inputs over the unchanged raw keys: `bind("jump", ["space",
"w"])`, `axis("moveX", "a", "d")`, `pushContext`/`popContext`, then `down`,
`pressed`, `released`, `buffered` and `value`. An action can also be a handle:
`crouch = actions.new("crouch"); crouch.keybind = "ctrl"`; `actions.get(name)` finds
one and `actions.remove(name)` deletes it. Mouse buttons are `mouse.left`,
`mouse.right`, `mouse.middle`. Topmost context wins; `clear()` resets everything.

### Flows, not teleports
Any world object or overlay element can animate a value:
`obj.animate(position=(x, y, z), duration=1.0, easing="smooth")` — name one of
`position`, `scale` or `size`. `smooth` (the default) eases in and out; `linear`
moves at one pace. The core advances the tween each step, so it is deterministic.
`obj.stopAnimation()` leaves the node where it currently stands.

### The alien — permanent
`carbine.alien() -> str` is a permanent easter egg. It rolls one of the alien sayings each call — `"ONLY AN ALIEN
CAN DEFEAT A MITTEN"`, `"MY GAMBIT MY LEGACY MY PRECIOUS"`, `"ARE YOU NOT
ENTERTAINED?!"`, `"I have become alien, the destroyer of Caro-Kann"`, `"She could
beat humans, but not an alien."`, `"I PREMOVED THE GAME!! WHILE SHAVING!!!"` or
`"SHES UNBEATABLE? ALMOST, WITH THE SOLE EXCEPTION OF ME!"`. It touches no engine
state — words from the aliens, with thanks to Witty Alien.


### Simulation clock and input

| Entry | Signature | Meaning |
|---|---|---|
| `dt` | `dt() -> float` | Seconds the last step ran. |
| `step` | `step(seconds) -> None` | Advance the world explicitly (replays/tooling); clamped to `MAX_STEP`. |
| `key` | `key(name) -> bool` | Held now. Keys are **positional**: `"w"` is the key a French keyboard labels `z`. |
| `pressed` / `released` | `(name) -> bool` | This frame only. |
| `keys` | `keys() -> list[str]` | Every key name the engine knows. |
| `grabMouse` | `grabMouse(grab) -> bool` | Take/give the pointer; reports what the compositor actually allowed. Only a player holds it. |
| `injectKey` | `injectKey(name, down) -> None` | Synthetic input (replay/tooling). |
| `injectMouse` | `injectMouse(dx, dy) -> None` | Synthetic relative motion. |
| `injectButton` | `injectButton(name, down) -> None` | Synthetic mouse button. |

### Module properties (frame pacing + light look)

Live on the module itself (`_Carbine(ModuleType)`), because a game names them before
it has a window:

| Property | Type | Default | Meaning |
|---|---|---|---|
| `groundHeight` | `float` | `0.0` | The flat floor everything falls onto. Write a negative value to let a walker or a body go below zero. |
| `fpsCap` | `int \| None` | `None` | Ceiling the window must not pass; `None`/`0` = no ceiling. |
| `monitorSync` | `bool` | `False` | Hand the pace to the screen. |
| `monitorHz` | `int` (ro) | — | What the panel asks; 0 on some desktops until the first `render()`, re-asked every second (unplugging noticed). |
| `fpsLimit` | `int \| None` (ro) | `None` | The rate the two settle at: **min(cap, panel)**; `None` when neither holds. |
| `fps` | `float` (ro) | `0.0` | Measured FPS, refreshed every 0.25 s; zero until sampled and after init/end. |
| `lightType` | `str` | `"straight"` | Shade-edge look: `"straight"` weaves cast readings (turned by pixel position, far readings count less, cut kept off the cast border); `"blocky"` keeps single-texel steps. Same cost either way — cost is `atmosphere.lightQuality`. |

---

## 3. Math types

### `Vec3`
`Vec3(x=0.0, y=0.0, z=0.0)`; fields `x, y, z`; `len() == 3`, iterable
(`Vec3Iterator`), `+`, `-`, scalar `*` both ways, `toTuple() -> (x, y, z)`.
Every vector *write* in the API also accepts a plain `(x, y, z)` tuple in which
`None` or `...` **preserves that axis**.

### `Quat`
`Quat(x=0, y=0, z=0, w=1)`; `Quat.identity()`, `Quat.fromEuler(x, y, z)` (degrees),
`toEuler() -> (x, y, z)` degrees. Rotations read as Quat, write as Quat or euler tuple.

### `Mesh` (read-only view of a node's geometry)
`positions: list[Vec3]`, `normals: list[Vec3]`, `uvs: list[(u, v)]`,
`indices: list[int]`, `vertexCount`, `triangleCount`,
`bounds -> (min, max) | None`.

### `DestroyedError(RuntimeError)`
Raised by any handle whose node has been destroyed. (A destroyed **Disaster**
answers `ValueError` instead — it was never a node.)

---

## 4. Scene graph — the one tree

Everything is a **node**: objects, actors, lights, seats, vehicles, particle
systems, maps, UI elements. One tree under `scene.root`; transforms compose down it,
so a turret rides its tank and embers ride their chimney.

- `parent` reads back as the class the parent really is (Object / Entity / Particle /
  Terrain); writing `None` moves to root. A root-level node reads its parent as the
  root Object handle (`scene.root`, id 0), not `None`.
- `children` is the walk order — also the **UI paint order** (last sits on top).
  Writing a list (or single node) replaces the branch: listed order becomes walk
  order, omitted children move to root, nodes hanging elsewhere are adopted.
  **Nothing is destroyed** by re-listing.
- `addChild` appends; `removeChild` detaches to root (leaves the world — `destroy`
  is the call that means removal).
- **One-branch rule**: the overlay is pixels, the world is meters; a branch never
  crosses between them except at the root, where both hang.
- `find(name)` searches the whole branch downward (imports name their parts, so
  this is how a turret/door/seat is reached again).

### `Scene` register
| Entry | Meaning |
|---|---|
| `root` (ro) | The root Object. |
| `sun` (ro) | The daylight node every world is born with — color it, turn it (turning = aiming), brighten it, `brightness = 0` for night. `None` if destroyed. `atmosphere.time(...)` turns it. |
| `nodeCount` (ro) | Authored nodes (root and born sun excluded). |
| `entityCount` (ro) | Actors among them. |

---

## 5. Object — the world node API

`carbine.new(kind)` returns an `Object`. Kind words are read forgivingly
(trim + lowercase). Knobs that belong to another role (light/vehicle/seat/UI/text)
**raise** on a node that isn't one — the handle tells you what it is.

### Identity & tree
`id: int`, `name: str`, `kind: str` (ro), `parent`, `children`, `addChild`,
`removeChild`, `find(name)`, `destroy()`.

### Transform
| Property | Type | Notes |
|---|---|---|
| `position` | Vec3 | Meters from scene origin (through the parent chain). |
| `size` | Vec3 *(float for Text)* | Live (length, width, height). Writing size scales the node to those meters against its mesh's natural extent. Text: font size 1..400 px. |
| `scale` | Vec3 | The scale itself. |
| `rotation` | Quat | Write Quat or euler degrees tuple. |
| `rotationEuler` | Vec3 | Degrees. |

### Appearance
| Property | Type | Notes |
|---|---|---|
| `color` | Vec3 \| str | Vec3, RGB tuple, **named color** or hex (`#rgb`, `#rgba`, `#rrggbb`, `#rrggbbaa`). |
| `colorHex` (ro) | str | `#rrggbb`. |
| `texture` | str \| None | A packed `.ktx2` path painted over the color; any other format refused (pack it first). `None` = flat. |
| `textureTiling` | float | **Meters per tile**, default 1.0. Every face measured along its own two axes, laid once per meter — a tile stays the size it was painted for on any face. `0` smears one whole picture per face (how a model's own UVs arrive). Multi-tile faces are *run in*: repeats nudged off their lattice and worn to their own tone, so a long wall reads as one surface. |
| `model` | str \| None | A `.glb` worn here: the file's nodes come in as **children**, named what the file named them; `None` takes that branch off, leaving script-authored children. `path#Name` hangs one named branch of a hangar file. Only `.glb` is read (FBX refused with advice). |
| `visible` | bool | False hides the node and everything under it. |
| `transparent` | float | Opacity 0..255. |
| `mesh` (ro) | Mesh | The node's own geometry. |

### Physics participation
| Property | Type | Default | Notes |
|---|---|---|---|
| `anchored` | bool | false | Holds its ground: no gravity, no shoves, no rolling/pivoting. |
| `gravity` | bool | **false** | Nothing falls until a script says so. |
| `gravityPull` | float | 10 | m/s²; 10 Earth, 1.6 Moon, 0 hangs. |
| `mass` | float | box × 200 kg/m³ | Kilograms. Decides how much of a push a body takes — **never** how fast gravity pulls it. |
| `collision` | bool | false | In the solver or out; nothing collides until asked. |
| `collisionType` | str | box | `"box"` = the size drawn around it; `"sphere"` = ball as wide as its widest way; `"mesh"` = the body's own surfaces, **one convex solid per surface** (the room inside a loaded vehicle stays empty). Writing switches collision on; reading before that gives the type it would be cut as. |
| `touching()` | list | — | Bodies in contact as of the last step. |

### Light knobs (only on `new("Light")`)
| Property | Notes |
|---|---|
| `shape` (ro) | `"point"` (lamp) or `"sun"` (daylight). The world's sun is `scene.sun`; a lamp never becomes a second one. |
| `brightness` | 1 at birth, 0 dark. |
| `reach` | Meters a lamp lights; past it, nothing. |
| `type` | `"straight"`/`"blocky"` per-light override; unwritten follows `carbine.lightType`. |

### Vehicle knobs (only on a vehicle)
`driveable: bool` — `new("Vehicle")` is one from birth (a hatchback 4.4 × 2 × 1.2 m,
in the solver, held by gravity); **anything else becomes one by writing
`driveable = True`**, which hangs a drive on the node and asks nothing else of it —
a loaded tank keeps its size, mass and collider.

| Property | Notes |
|---|---|
| `type` | Handling: `"arcade"` (the nose decides the line) or `"drift"` (tyres can be beaten, the car slides across its old line). |
| `topSpeed` | m/s full throttle chases. |
| `turnRate` | deg/s the nose turns at full lock. |
| `grip` | 0 ice .. 1 gripper tarmac — how much of a sideways shove the tyres keep. Arcade reads it as 1 and never slides. |
| `throttle`, `steer`, `brake` | Each −1..1: accelerator forwards, wheel across, brake down. **Wishes, not speeds** — the handling works out where the car goes. A keyboard-reading script writes them every frame. These three are one car's own business: writes do **not** travel through a link group. |
| `driver` (ro) | First driving seat with somebody in it; `None` for an empty car. |

### Seat knobs (only on a seat)
| Entry | Notes |
|---|---|
| `drives` (ro) | True for `new("DriverSeat")` (drives the vehicle it hangs on), false for `new("Seat")` (rides along). The kind word said it at creation. |
| `seated` (ro) | Whoever rides here, as the handle they really are; `None` empty. |
| `seatedIn` (ro) | (On any node) which seat this node rides in, `None` on its own feet. |
| `sit(seat)` | Sits this node in the seat. It **stays on its own branch** — name, children, nothing re-parented; the step holds it at the seat's place. Whoever was in the seat gets out. |
| `stand()` | Gets out exactly where the seat had it, **keeping the seat's speed** — stepping out of a moving car is a moment of running. Safe to call while on foot. |

Seat kind words are forgiving: `"chair"`, `"passenger"`, `"Driver's Seat"` all work.

### UI knobs (only on overlay nodes — world objects raise)
| Property | Notes |
|---|---|
| `corner` | Corner rounding, pixels. |
| `polygon` | Side count (shape preset). |
| `outline` | Text: bool (black outline); shapes: float pixel thickness. |
| `size` | Pixels (Vec3 for shapes, float font size for Text). |

### Text-only properties
| Property | Notes |
|---|---|
| `content` | The string. Bundled SDF font covers ASCII + Latin-1; unsupported chars show `?`. |
| `wordWrap` | bool. |
| `width` | Wrap width px, clamped 1..16384. |
| `outlineWidth` | Stored 0..32 px, drawn up to 0.6 × font size. |
Numeric Text inputs reject NaN/infinity with `ValueError`. Text position is
**top-left**.

---

## 6. Entity — the actor API

`carbine.spawnEntity(...)` returns an `Entity`: a node with hit points. It hangs in
the same tree and rides whatever it is pinned to, body or no body. It carries the
full node surface — `id, name, kind, parent, children, addChild, removeChild,
position, size, rotation, rotationEuler, color, texture, textureTiling, model,
find, visible, anchored, gravity, gravityPull, mass, collision, collisionType,
touching, seatedIn, sit, stand, destroy` — with the same meanings as Object, plus:

| Entry | Type | Notes |
|---|---|---|
| `object` (ro) | Object \| None | The body node the actor wears. |
| `health` | float | HP remaining. At zero the engine has already dealt with death. Writing a positive number back is the **only revive**. What death means for the run (end it, spectate, let the player up) is the **script's** decision, not the engine's. |
| `damage` | float | HP this actor deals, on contact and through `hit`. |
| `alive` (ro) | bool | A corpse answers false, takes no more hits, and cannot hurt anything. |
| `hitPause` | float | Seconds one hit holds the next off (contact or scripted). Default 0.5. |
| `stayAfterDeath` | bool | True: body lies in the world, inert but still falling. False: node removed with everything under it. |
| `hit(other) -> float` | method | Bites `other` for this actor's `damage`; answers HP actually landed — 0 when the target was dead/still hurting, or this actor is a corpse. |
| `kill()` | method | Death through the engine's rules. |

**Engine vs script**: mechanics live in the core, game rules in the script. A dead
worn body is dropped (visibility restored, taken off the player), not judged.
Contact damage lands on whatever the player wears — a player a script wants hurt
wears an Entity as `player.body`.

---

## 7. Vehicles & seats — the mechanism

- A **drive is a component any node can wear** (`driveable`). `new("Vehicle")` is a
  ready hatchback; an imported `.glb` tank becomes a vehicle by writing
  `driveable = True` and keeps everything it arrived with.
- **Arcade**: the nose decides the line; grip read as 1; the car never slides.
  **Drift**: sideways velocity survives according to `grip`, so the car can be
  thrown across its old line. Both calibrated.
- Driver wishes (`throttle/steer/brake`) are read **before anything moves** in the
  step, so the speed asked for is the speed integrated this step.
- A **DriverSeat drives the vehicle it hangs on**; a plain Seat only rides. Seats
  are nodes: hang them anywhere in the vehicle's branch.
- **Sitting**: the rider keeps its own branch; each step welds it to the seat's
  world place after the solver moves the car. A rider neither falls nor shoves;
  its jump key does nothing until it stands. The player's eyes ride the same seat,
  and a third-person camera in a car keeps behind the **chassis nose**, not the
  driver's mouse.
- **Standing**: left where the seat was, carrying the seat's velocity. A dying
  actor is stood out by the engine with a shove, asked or not.
- Anchored vehicles refuse shoves — and refuse to roll or pivot.
- Floor drag never second-guesses tyres: a driven body's floor contact does not
  apply the sliding grip that un-driven bodies get.

---

## 8. Player — the WASD-and-mouse controller

`carbine.player()`; turn it on and the engine drives the camera.

| Property | Type | Notes |
|---|---|---|
| `enabled` | bool | Master switch. |
| `mode` | str | `"first"` (camera in the eyes) / `"third"` (behind the body). |
| `position` | Vec3 | The feet; a write arrives **at rest** (no throwing). |
| `yaw`, `pitch` | float | Degrees; yaw about vertical, pitch never passes it. |
| `speed` | float | m/s at full tilt. |
| `sensitivity` | float | Degrees per pixel of mouse. |
| `eyeHeight` | float | Meters. |
| `distance` | float | Third-person only: meters behind the body. |
| `gravityPull` | float | 10 Earth, 1.6 Moon. |
| `jumpStrength` | float | Upward kick, m/s. |
| `grounded` (ro) | bool | Standing on something this step. |
| `velocity` (ro) | Vec3 | Current pace. |
| `body` | Object \| None | The node drawn as the player (hidden in first person, moved every step). Write Object or Entity; read Object. Contact damage lands on it. When that actor dies the engine takes it off, leaves it in the world, restores its visibility; the controller has no HP and walks on until the script says otherwise. |
| `grabMouse` | bool | Escape hands the pointer back; a click asks again. |
| `jump()` | method | Pushes off the ground (not while seated). |
| `isKeyDown(name)` | method | Convenience read. |

Mechanism: keys set a **target velocity** the body chases (`1 − e^(−12·dt)`), so
releasing a key slides to a stop instead of snapping. Grounding is the floor under
the feet — flat ground, or the terrain surface beneath a map. Quake shake moves the
**view
only**, never `position` — the collider walks the floor while the eyes rattle.
A script that places the camera itself owns it; the follow step stands down.

---

## 9. Camera

`carbine.camera()` — meters, z-up. `position` floats above the world, `target` is
the point the lens aims at (that's what gives the frame depth).

| Property | Notes |
|---|---|
| `position`, `target` | Vec3. |
| `mode` | `"perspective"` (default) or `"orthographic"`. |
| `fov`, `near`, `far` | Perspective lens. |
| `viewHeight` | Orthographic only: vertical meters of visible world. |
| `lookAt(target)` | Aim (Vec3 or tuple). |

---

## 10. Input & Mouse

Module functions `key/pressed/released/keys`, `grabMouse`, and the three injectors
(see §2). Positional key names; `pressed`/`released` are last-frame-only.

`carbine.actions` is the optional layer over those: `bind`, `axis`, contexts, and
`Action` handles with `keybind`. A game names its own intents (`jump`, `crouch`, or
anything else), binds them to keys or mouse buttons, and asks `down`/`pressed`/
`released`/`buffered`/`value`. Nothing in the engine interprets the name.

`carbine.mouse()` — read-only, as the last frame saw it:
`dx, dy` (pixels since last frame — only useful while grabbed), `x, y`,
`left, right, middle` (bool), `wheel` (float), `grabbed` (bool).

---

## 11. Physics — collision, contacts, damage

### The solver
- Hand-rolled **support-function collision (GJK/EPA)** — no third-party physics.
- Nothing collides until `collision = True`. Collider types: **box** (the drawn
  size), **sphere** (widest way), **mesh** (one convex piece per surface — hull,
  turret, wheel are three solids with real air between them).
- Cuts are **cached between steps** and re-cut only when the node or its model
  branch moves (`recut`); a standing thousand-point body costs nothing per step.
- Contacts push pairs apart over several passes, scenery holding its ground;
  **mass decides the share** of a push, and the pair **trades pace** along the
  contact normal instead of teleporting. A pair whose answer cannot be checked
  (degenerate maths, too-flat shapes) is left alone rather than pushed worse.
- Two nodes in the same branch never shove each other (a turret doesn't dig
  itself out of its hull).
- Gravity: `velocity.z -= gravityPull·dt`; bodies rest on their **lowest drawn
  point** (an import's wheels, not its pivot). Landing applies floor drag unless
  the body is being driven.

### `Scene.step` order (the whole mechanism, once per step)
1. `step_player` — the camera follows it, so it goes first
2. `count_down_hits` — hit-pause timers
3. `run_disasters` — the weather's shove
4. `step_vehicles` — driver wishes read before anything moves
5. `integrate` per node — gravity, spin, floor contact
6. `recut` — every body carried into world meters once
7. `push_apart` — overlap resolution + pace trade
8. `hurt_by_contacts` — what the touches cost
9. `place_seats` → `ride_seat` — riders held where their seats ended up
10. `follow_camera` → `place_body` — eyes and drawn body read the settled world
11. `run_particles` — crowds fly last, over a world that is where it will be drawn

### Contact damage
Bodies with `damage` bite what they touch; `hitPause` holds repeat hits off.
`Entity.hit(other)` is the scripted door to the same rules. Death is the engine's
mechanic (corpse or removal per `stayAfterDeath`); what death *means* is the script's.

### Disasters — `carbine.physics`
Not nodes: no place in the tree, nothing to draw. An acceleration the whole world
is asked about once a step; only bodies that asked for gravity and aren't anchored
are shoved.

`Physics.new(kind, *, name=None) -> Disaster`; `kinds()`, `running()`, `stopAll()`
(what the weather already did stays done).

| Disaster entry | Notes |
|---|---|
| `id`, `kind` (ro) | `"earthquake"`, `"wind"`, `"tornado"`, `"blast"` (aliases: quake, twister, gale/windstorm, explosion). Kind never changes — write another. |
| `name` | Defaults to the kind. |
| `magnitude` | **Every step up the scale doubles the shove.** 5 = everyday weather, 7 = the news, past 10 the engine stops listening (clamped). |
| `duration` | Seconds; 0 (wind/funnel default) runs until `stop()`; a blast arrives with < 0.5 s. |
| `elapsed` (ro) | Seconds already run. |
| `epicenter` | Where it's worst; ignored while `node` is set. |
| `reach` | Meters before unfelt; 0 = whole world. |
| `direction` | Which way a wind blows; other kinds find their own. |
| `node` | The event rides this node's world place (a funnel bolted to a fan follows it). `None` restores the epicenter. |
| `running` | Whether the solver is asking it now. |
| `start()`, `stop()`, `destroy()` | Lifecycle. Destroyed handles answer `ValueError`. |
| `accelerationAt(point) -> Vec3` | How hard/which way it shoves at one point; zero while off. A script may ask the weather a question. |

Quake shove is bursty; damage reads the decaying peak (calibrated).

---

## 12. Atmosphere — `carbine.atmosphere`

The environment register: time, visibility, light budget, sky, and the weather
that falls (written by the particle generator).

| Entry | Notes |
|---|---|
| `sky() -> Sky` | The backdrop handle. |
| `lightQuality` | `"auto"` (default), `"low"`, `"medium"`, `"high"`, `"extra"`. Auto reads the card: **> 4 GB → high; 0.1–4 GB → medium; smaller or shared memory → low**. Aliases: best/default, fast, mid/balanced, great, max/ultra. |
| `lightQualities()` | The rungs. |
| `light() -> Light` | What the light turned out to be (read-only report). |
| `time(clock=None) -> float` | Hours past midnight. Write `"07:30"` or `18`; reading returns hours; past midnight wraps. Turns the sun. |
| `fog` | 0 bright day .. 100 can't see your hand. Fog is the air — nothing to start/stop. |
| `fogColor` | Vec3/tuple/named/hex. |
| `new(kind, *, name=None) -> Particle` | One of the known weathers, **already flying and hung on the sky** (box rides with the eyes). Handle is a Particle with every particle knob. |
| `kinds()` | `["ash", "dust", "rain", "snow"]` (aliases: cinder/emberfall; sand/grit; drizzle/shower/downpour; blizzard/sleet). |
| `running()` | Sky systems falling over the view now (local crowds don't answer). |
| `stopAll()` | Every sky system off; each stays written and startable. Clears the air, not the fog. |

### `Sky`
`enabled`, `zenith`, `horizon` (color writes), `noise` (grain), `sun: Vec3`
(direction), `ambient`, `colors(zenith, horizon)` convenience.

### `Light` (read-only report — nothing here is a knob)
`quality` (never `"auto"` — the machine has been read by ask time), `style`
(= `carbine.lightType`), `shadows` (sun pre-renders a cast), `shadowMap` (texels a
side, 0 when none), `softness` (readings per pixel; 1 hard edge, more fades),
`reach` (meters around the eyes the cast covers), `gloss` (0..1 sheen a square face
throws back), `skyFill` (unlit faces borrow the backdrop), `device`
(`discrete/integrated/cpu/virtual/other`, None until a renderer starts), `memory`
(bytes the card owns outright; None for shared or coy cards).

### Light nodes
Lights are **nodes** (`carbine.new("Light")`): brightness/color/reach/type. The
born sun node mirrors `Sky.sun`; lamps light but cast no shade yet. Light quality
ladder decides how much work a frame takes; `lightType` decides the edge look at
the same cost.

---

## 13. Particles — crowds as nodes

A system is a **node**, not a register: it hangs in the tree (a chimney parent =
embers from its top), moves, takes color, skins its drops, is destroyed like any
object. It has no body, so its knobs are about the crowd.

### Generator: `carbine.procedural.particles(...) -> Particle`
All keyword-only, all optional; one left out keeps the fresh-system value.
`particles()` alone is a rain veil; `particles(shape="circle", color="#fff8f0",
speed=1.2)` is snow. Knobs: `name, parent, shape, count, size, speed, direction,
area, lifetime, seed, color, image, active, collide, splash, recycle`. The crowd is
laid **once every knob is written** (the seed last of the placement knobs), so the
veil on screen is the one the script named. `procedural.shapes()` lists the cuts.

### `Particle` handle
Tree/identity: `id, name, kind ("particles"), parent, children, addChild,
removeChild, position, rotation, rotationEuler, color, colorHex, texture,
transparent, visible, destroy`.

| Knob | Notes |
|---|---|
| `shape` | `"streak"` (long along travel, 6 × size), `"square"` (keeps edges), `"circle"` (soft). Aliases — circle: disc/dot/round/snow/spark; square: box/quad/ash/leaf; streak: dash/line/drop/rain. |
| `count` | In the air. Growing lays new drops without moving the old; shrinking takes the extras out. Cap 20,000. |
| `size` | Meters across a drop. |
| `speed` | m/s along `direction`. |
| `direction` | World meters; zero = straight down. Turning the node turns the fall. |
| `area` | Box new drops are placed in, centered on the node. |
| `lifetime` | Seconds a drop lives. |
| `seed` | Word or full u64. Writing re-lays the whole veil. |
| `active` | Off keeps node + settings + tree place, empties the air. |
| `collide` | Drops stopped by bodies (floor + colliders) or fall through. |
| `splash` | Droplets an impact throws back (0 none; ≤ 32 per hit; 4,096 splash cap; 0.3 s life). |
| `recycle` | Off: the system runs out and the sky clears on its own. |
| `onSky` | Box rides with the eyes — the weather veil. |
| `inAir` (ro) | Live count now. |
| `impacts` (ro) | Drops brought up short last step. |
| `restart()` | Re-lay the crowd where the node stands now (after moving/turning/re-hanging). |

Mechanism: drops are depth-tested world billboards; collision is budgeted
(2,048 queries a step — a storm that overshoots by a frame is unnoticed, one that
takes a frame to answer is not). Each drop keeps a random part of the color so a
thousand drops don't read as one flat sheet. Image particles skin the quad from a
`.ktx2`.

---

## 14. UI — the pixel overlay

`carbine.ui.new(kind="square", *, name=None, parent=None) -> Object | Video`. The
overlay is measured in **pixels**, not meters, and hangs off the scene root on its
own branch (the one-branch rule: a UI element never sits inside a world branch, root
excepted). A `Video` element comes back as a `Video` handle so it has `play()`;
every other UI element is an `Object` handle with the shared node surface
(`id, name, kind, parent, children, addChild, removeChild, position, rotation,
color, colorHex, transparent, visible, destroy`) plus the overlay knobs below.
World objects **raise** on the overlay knobs; UI elements raise on physics knobs.

Paint order is children order — the last child sits on top. `position` is the
element's anchor in pixels (Text anchors top-left; shapes center on it).

### The presets

All case-insensitive. Every shape is the same unit quad — the UI pass decides how
it is filled, so `polygon`/`corner` turn a square into a circle without a second
mesh.

| Kind | Sides | What it draws |
|---|---|---|
| `square` | 4 | Equal-sided card; the default. |
| `rectangle` | 4 | A card sized freely by `size = (w, h, 1)`. |
| `triangle` | 3 | Three-sided polygon. |
| `hexagon` | 6 | Six-sided polygon. |
| `circle` | 64 | A disc (a 64-gon reads as round). |
| `text` | — | The SDF glyph path, not a polygon (see below). |
| `image` | 4 | A packed `.ktx2` painted on the quad; write its path to `texture`. |
| `video` | 4 | A film frame on the quad; write `source` and call `play()` (see §18). |

### Pictures and films on the overlay

`ui.new("image")` writes a packed `.ktx2` to `texture` (the Packager makes one from
a PNG/JPG/WebP/TGA/BMP). `ui.new("video")` returns a `Video`: set `source` to an
`.mp4`, `size` in pixels and call `play()`. Both are clipped to the element's shape
and tinted by its `color`; frames are uploaded to the same per-node texture the
world screen uses. A plain shape binds a white pixel, so it still draws its flat
color.

### Shape properties (square / rectangle / triangle / hexagon / circle)

| Property | Type | Notes |
|---|---|---|
| `position` | Vec3 | Pixels; the shape centers on x, y. |
| `size` | Vec3 | `(width, height, 1)` in pixels. |
| `color` | Vec3 \| str | Fill color (named / hex / tuple). |
| `transparent` | float | Opacity 0..255. |
| `corner` | float | Corner rounding in pixels (a circle is already round). |
| `polygon` | int | Side count override — turns the preset into another n-gon. |
| `outline` | float | Outline thickness in pixels. |
| `visible` | bool | Hide without destroying. |

### Text — `ui.new("Text")`

A baked **SDF atlas** (ASCII + Latin-1); unsupported glyphs render `?`. Position is
**top-left**. Numeric inputs reject NaN/infinity with `ValueError`.

| Property | Type | Notes |
|---|---|---|
| `content` | str | The string drawn. |
| `size` | float | Font size in pixels, 1..400 (scalar, not a vector). |
| `color` | Vec3 \| str | Glyph color. |
| `outline` | bool | Outline on/off (a bool here, a float on shapes). |
| `outlineWidth` | float | Outline pixels, stored 0..32, drawn up to 0.6 × font size. |
| `outlineColor` | Vec3 \| str | The outline's own color, set like `color`. Write a darker shade of the glyph color — white text keeps a black edge, green text a dark green one. Text only. |
| `wordWrap` | bool | Wrap long lines. |
| `width` | float | Wrap width in pixels, clamped 1..16384. |
| `position` | Vec3 | Pixels, top-left anchor. |
| `transparent` | float | Opacity 0..255. |
| `visible` | bool | Hide without destroying. |

`carbine.fps` (measured FPS) written into a Text node's `content` each frame is the
live readout pattern.

---

## 15. Procedural — `carbine.procedural`

Generators make content instead of asking for it. Rules they all keep:
- **Configure fully before producing** — the thing laid is the one the knobs name.
- **Seeds are the full unsigned u64 range**; a word hashes (FNV-1a, never changed)
  to the top of it, so a seed read off one system writes straight into another.
  Same seed = same answer on every machine in a session.
- The substrate lives once in core: splitmix64 mixer, lattice hash, value noise,
  fbm octaves (≤ 8), wrapping tile noise, index-salted scatter (growing a scatter
  never moves the places it had).

### `particles(...)` and `shapes()` — see §13.

### `texture(surface, *, variation=None, quality=None, seed=None, out=None) -> str`
Paints a surface and writes the `.ktx2` an object skins with; answers the path.
- `surface` ∈ `textureTypes()` = `["brick", "grass", "rock", "sand"]`.
- `variation` ∈ `textureVariations(surface)`: grass — dry/moss; sand — dust/pebble;
  rock — cracked/mossy; brick — dusty/mossy. Unknown names raise `ValueError`
  listing what's offered; names read forgivingly (lawn, hi, small all land).
- `quality` ∈ `textureQualities()`: **low = 256² / 3 octaves, medium = 512² / 5
  (default), high = 1024² / 7**. Patterns are *counted*, not measured — six courses
  of brick are six courses at any quality.
- `seed`: same word paints the same surface for anybody.
- `out`: folder → into it; anything else → exact file; left alone → the run folder,
  named for everything asked so a rerun overwrites its own picture. Unmakeable
  folder → `OSError`. `pathlib.Path` accepted.
- Bake is spread over the cores; height and color passes **share the fbm fields**
  (one noise evaluation per texel feeds both). Output is BC7 + full mip chain —
  the bytes the GPU wants, no decode at scene load.

### `chess() -> Chess`
A fresh chess board whose rules live in Rust. `board()` is eight rows from rank eight
down, each square `None` or `(color, piece)`. `turn`, `status`
(`playing`/`checkmate`/`stalemate`), `winner` and `last` read the position;
`inCheck(color=None)`, `moves("e2")` and `play("e2", "e4", promotion=None)` are the
moves. Legal moves include castling, en passant and four promotion choices (`e7e8q`);
a move that exposes its own king is refused with `ValueError`. `reset()` starts again.
No piece artwork ships with it yet: the test demo used CC BY-SA pieces and was
removed so it cannot pull a share-alike obligation onto the engine.

### `flipbook(surface, *, frames=8, fps=8, variation=None, quality=None, seed=None, out=None) -> str`
Paints a surface into an animated `.ktx2`: **two to sixty-four frames**, each its own
seeded take on the same recipe, packed as BC7 array layers with a full mip chain per
frame. The frame rate is written into the file, so pointing `obj.texture` at the
answer loops the picture without a script timing it. `textureFps` on any skinned node
writes a rate over the painted one; zero hands timing back to the file. The other
knobs and `out` follow `texture()`.

### `map(*, name=None, parent=None, size=None, relief=None, quality=None, seed=None, biome=None, trees=None) -> Terrain`
Lays a heightfield of seeded hills as ground to walk on — somewhere to stand
instead of a flat plane. Every knob is optional; one left out keeps the fresh-map
value, so `map()` alone is a 64 × 64 m hill field and `map(size=(256, 256),
relief=20, seed="valley")` is a wide valley. The ground is laid **once every knob
is written**. `new("terrain")` lays the same defaults but returns without naming
them. `mapQualities()` lists the grid rungs; `mapBiomes()` lists the countries.
`biome` (`meadow`, `forest`, `desert`, `alpine`) shapes the ground and chooses how
many trees it plants when `trees` is not named. The stand hangs under one generated
`Trees` group and stands on the ground the map laid; a ground or count change regrows
only the stand, leaving anything a script hung on the map where it was.

| Knob | Default | Notes |
|---|---|---|
| `size` | `(64, 64)` | Reach along length and width, meters. A `(length, width)` tuple or a Vec3 (first two axes read). |
| `relief` | `6.0` | How tall the hills stand above the node, meters; 0 lays flat. |
| `quality` | `"medium"` | Grid fineness — see the ladder below. Unknown name → `ValueError`. |
| `seed` | engine default | Word or full u64; same seed lays the same ground for anybody. |
| `biome` | `"meadow"` | `meadow`, `forest`, `desert` or `alpine`; the country's shape and default tree count. |
| `trees` | biome's default | Seeded trees planted on the map; `0` lays no stand. |

Quality ladder (`mapQualities()` = `["low", "medium", "high"]`): **low = 32 cells /
3 octaves, medium = 64 / 4, high = 128 / 5**. A finer grid is the *same hills seen
closer*, not different hills — the fbm is counted across the map (three features
wide), so quality changes resolution, never the shape.

### `building(*, name=None, parent=None, position=None, floors=2, width=8, depth=6, style="house", seed=None) -> Object`
Raises a building as a **node tree**, not a welded mesh: one floor slab, four walls
and two to four windows per story, then a roof. Every piece is an ordinary Object
hanging under the root, so a script can move a window, skin a wall or hide a floor.
Everything is rolled from `seed` before the first piece is laid — the same word raises
the same building for anybody. `style` ∈ `buildingStyles()` =
`["house", "tower", "cabin"]`; `floors` is stories (3 m each), `width`/`depth` meters.
The root is anchored scenery; no collider is cut.

### `Terrain` — the map node handle

A map is **scenery, not a body**: it holds its place, is never shoved by the
solver, and is walked on without being cut into collider pieces. It hangs in the
tree, is parented, moved, turned, colored, skinned and destroyed like any node.
Its added knobs are about the ground rather than a shape.

Tree/identity: `id, name, kind ("terrain"), parent, children, addChild,
removeChild, position, rotation, rotationEuler, color, colorHex, texture,
textureTiling, transparent, visible, destroy`.

| Knob | Type | Notes |
|---|---|---|
| `size` | `(float, float)` \| Vec3 | Reach in meters; reads back as a `(length, width)` pair. Writing re-lays the ground at the new reach — hills keep their shape (counted across the map, not by the meter). |
| `relief` | float | Hill height above the node, meters; 0 flat. Writing re-lays. |
| `quality` | str | `"low"`/`"medium"`/`"high"`; writing re-lays finer/coarser. |
| `seed` | int \| str | The dice the hills were rolled from; writing lays the map that seed names. |
| `biome` | str | `meadow`/`forest`/`desert`/`alpine`; writing re-lays the hills and regrows the stand. |
| `treeCount` | int | How many seeded trees grow; writing regrows only the generated stand. |
| `position` | Vec3 | The map is laid centered on the node, so moving it carries the ground — and the floor anything standing on it is caught by — along. |
| `rotation` | Quat | Turning the node turns the ground; on its side it is a cliff face. |
| `texture` / `textureTiling` | str \| None / float | Skin like any object; the tile is laid by the meter across the map, so a grass skin reads as one lawn. A layered `.ktx2` animates. |
| `textureFps` | float | Frame rate over a flipbook's painted rate; zero uses the file's own. |
| `visible` | bool | Hidden, it **still holds its floor** — a walker stands on a map they cannot see. |

**Analytic grounding**: the floor under any spot is `max(flat ground, terrain
surface beneath it)`, hooked into the player's feet and every falling body's
underside. Maps are walked on directly — no thousands of collider pieces. Each
re-layout (size/relief/quality/seed write) rebuilds the mesh on a fresh GPU handle.
In a link group the ground knobs (`size/relief/quality/seed`) broadcast to every
member while `position` stays local — linked twins share their hills but stand in
their own places. A `duplicate` of a map is real walkable ground too.

---

## 16. Packager — `carbine.packager`

An authored file in, a Carbine-format file out. The same work Enginebay does on
drop; a script can do it in real time. Only this layer knows what a PNG, an OBJ or
an STL is — the runtime loaders stay decoder-free.

### `image(path, *, out=None) -> str`
Picture → `.ktx2` (BC7 blocks, full mip chain). Reads **png, jpg, webp, tga, bmp**;
anything else `ValueError`; unwriteable target `OSError`. No `out`: beside the
source, same stem (`wood.png → wood.ktx2`). `out` naming a folder (exists, or
trailing separator) packs into it keeping the stem; anything else is the exact
file. `pathlib.Path` fine for both.


### Audio and video
There is no converter entry for either. `packager.image` is the only Packager call; audio and video are handed straight to a node's `source` (§18).

---

## 16.5 Projects on disk

`saveProject(path) -> str` writes the authored scene as a directory tree and
`loadProject(path)` replaces the authored scene with the tree. The point is that a
project is made of files Git and a shell already understand — no single `.blend`-like
blob.

```text
MyWorld/
  project.ron
  World/
    object.ron
    Groundplane/
      object.ron
      geometry.glb
    Crate/
      object.ron
      geometry.glb
    Tone/
      object.ron
      audio.wav
  Field/
    object.ron
    geometry.glb
  Label/
    object.ron
    geometry.glb
```

- A node with geometry writes a `geometry.glb` (through `carbine-glb`); the node
  keeps its kind and transform when loaded, not a model anchor.
- A sound writes the audio it plays as `audio.wav` or `audio.mp3`.
- A node wearing a file is named after that file's stem in the folder tree;
  a generated body with no source keeps its own name. Audio with no source is
  just `object.ron`; with a source it writes the `.wav`/`.mp3` it came from.
- `object.ron` carries the knobs a model or audio container cannot: kind, transform,
  color, opacity, visibility, motion, collision, terrain/sound/video/particles/text/
  entity settings.
- `project.ron` lists the root folders.
- Saving into an existing folder replaces it.
- Scene settings (camera, sky colors, light quality, frame limits) are not project
  content and are not saved. A building's generated children are saved; the small
  `Building` marker itself is not restored.
- `saveProject` returns the folder path; `loadProject` raises `ValueError` when the
  folder has no `project.ron`.

## 17. Frame pacing & teardown semantics

- Pacing: `fpsCap`/`monitorSync` absent by default (`None`/`False`); the limit is
  **min(cap, panel)**; Wayland names Hz only after frame one; `monitorHz` re-asked
  every second. `fpsLimit` reports the settled rate; `fps` the measured one.
- `carbine.clock` chooses how wall time becomes simulation time: `variable` (one
  step per frame, the default), `fixed` (`tickRate` ticks per second from an
  accumulator, `maxStepsPerFrame` after a stall) or `manual` (`carbine.step()`
  only). `elapsed`, `tickCount`, `betweenTicks`, `dt` and `fps` report it.
- `destroy("all")` drops **authored content only**; camera/backdrop/player/sun are
  settings and stay. `end()` = new scene + window shut, keeps the frame limits.
- `atexit.register(close)` — a game that never calls `close()` still leaves the
  window and device cleanly (renderer dropped before the GPU library tears down).

---

## 18. Audio and video

### Sound — `carbine.new("Sound")`
A sound is a node with a `.wav` or `.mp3`, a volume, a loop flag and a playhead. It
draws nothing and the solver does not push it, but it hangs in the tree, so it can
ride on a moving object.

| Member | Meaning |
|---|---|
| `source: str \| None` | `.wav` or `.mp3` path. A new source stops the node; `play()` starts it. |
| `volume: float` | 0 silence to 1 full; held at the edge outside that. |
| `looping: bool` / `loop: bool` | Whether the clip starts again at the end. `loop` is an alias; `False` means one `play()` plays the clip once. |
| `playing: bool` | Settable; `True` starts, `False` stops. A finished non-looping clip reads `False`. |
| `spatial: bool` | Places the voice: stereo pan from the camera's right and a gentle distance fade. Off keeps centered playback. |
| `time: float` | Playhead in seconds. Writable: seeks a live voice, and a stopped sound starts there next `play()`. `seek(seconds)` is the same write. |
| `duration: float` | Clip length in seconds, read-only; first ask loads and caches it. |
| `play()` / `stop()` | Start at the current playhead / silence and rewind. `play()` raises `ValueError` for a missing or undecodable file. |

Under it: `carbine-audio` parses WAV itself (PCM 8/16/24/32, float 32/64, extensible
headers), decodes MP3 with Symphonia, and mixes one voice per node with linear
resampling and mono/stereo mapping. `carbine-native` opens cpal and fills the device
buffer; the callback only touches the mixer. A machine with no output device is not
an error: `step()` advances the mixer on the game clock, so a headless sound still
starts, moves and ends.

### Video — `carbine.new("Video")`
A video is a rectangle showing an `.mp4`, with the film's own sound played by the
mixer. `play()` probes the file with Symphonia, shapes the rectangle to the film's
aspect ratio (one meter high), decodes H.264 with `rusty_h264` on a worker thread
for RGBA frames, and decodes the AAC track into a clip. The whole Annex-B stream is
decoded with `decode_stream` so B-pictures arrive in display order; a packet-at-a-time
decode would mislabel reorder frames and stick on the first GOP. No external binary runs.
A film is shown unlit and unfogged, with one copy of the frame across the screen;
setting `scale` after `play()` overrides the aspect-sized default. Frames are uploaded to a per-node GPU texture
as the playhead passes them; a draw item asks for that texture instead of a skin.

| Member | Meaning |
|---|---|
| `source: str \| None` | `.mp4` path. A new source stops the film. |
| `playing: bool` | Settable; starts/stops the picture and the sound track. |
| `volume`, `looping`/`loop`, `time`, `duration`, `spatial` | As for Sound. |
| `seek(seconds)` | Moves picture and sound together without stopping. |
| `width`, `height`, `fps` | What the probe found; zero until first `play()`. |
| `play()` / `stop()` | Probe and start / stop and rewind. A file Symphonia cannot read raises `ValueError`. |

The scene clock drives the picture, and the mixer voice is pulled into line when it
drifts, so picture and sound stay together
even if a frame was slow to arrive. A silent film uses the game clock instead.

A film with no audio track plays silently. H.264 is decoded by `rusty_h264` and the MP4 container by Symphonia;
AAC comes from Symphonia. No external video binary is involved. `ui.new("video")` gives the same
film on the pixel overlay; a world `new("Video")` puts it in the map. Both share the
decoder, the mixer and the per-node frame texture.

### Longer horizon
Enginebay (editor — see §19), self-hosted accounts and five-player P2P. The
permanent easter eggs `carbine.alien()` and `carbine.nick()` live here too, as
does the hidden `new("NickEh30")` kind — a cube with a loud [HELP] warning,
kept out of `kinds()` and the editor's Add menu.

---

## 18a. Blender import

`carbine.importBlend(path, object="all")` is the only Blender bridge. Blender is
**not** a runtime dependency and `bpy` is never imported into Carbine. The call
runs Blender in the background with a small exporter, which writes one GLB per
requested object and a manifest of names and transforms. Carbine then creates
every result with the ordinary public API:

```python
node = carbine.importBlend("scene.blend", object="Crate")
nodes = carbine.importBlend("scene.blend", object="all")
```

- `object="Crate"` returns one `Object`; `object="all"` returns a list.
- An unknown name raises `ValueError` listing the available objects.
- Imported nodes are `model` nodes with `collision=True` and mesh collision.
- GLB files are written under `~/Documents/Carbine Projects/Imports/<blend>_<hash>/`
  unless `into=` names another folder. `saveProject()` copies them into the
  project as usual.
- Enginebay exposes this through **File → Import Blender…**, which lists the
  `.blend`'s mesh objects in a picker (`all` plus each name) and calls the same
  API. Files can also be dragged onto the viewport: `.blend` opens the picker,
  other supported files go through the normal import path.
- `carbine.blendObjects(path) -> list[str]` provides the names for that picker
  without creating nodes.
- No OBJ/STL conversion, no `bpy`-style `context`/`ops`/`data` layer.

## 19. Named colors

Accepted anywhere a color is written (objects, sky, fog, particles, UI):
red, dark red, light red, light orange, orange, dark orange, yellow, banana,
light yellow, skin color, white, black, gray (+ light/dark), green
(+ light/dark), blue (+ light/dark), cyan, teal, purple, pink, brown, cream, navy,
gold — plus hex `#rgb`, `#rgba`, `#rrggbb`, `#rrggbbaa`.

---

## 20. Conventions that explain the edges

- **Handles tell you what they are**: light knobs raise on a cube, UI knobs raise
  on a world object, vehicle knobs raise on anything not driven. A destroyed node
  answers `DestroyedError`; a destroyed disaster `ValueError`.
- **Writes arrive at rest**: placing the player doesn't throw it; copies stand
  still from where the original stood.
- **Wishes vs speeds**: driver inputs are wishes the handling resolves; keys are
  target velocities the body chases.
- **Nothing is destroyed by accident**: re-listing children moves them to root;
  `removeChild` detaches; only `destroy`/`end`/death-with-removal take things out.
- **The engine deals mechanics, the script deals meaning**: death, revive, what a
  corpse is for, what the weather is for — all script decisions on top of fixed
  core rules.
## 19. Enginebay'N3 (desktop editor)

The complete editor specification lives in **`enginebay-fullspec.md`** — layout,
style tokens, keyboard model, dock panels, properties, easter eggs,
limits and verification. The summary below stays as the quick reference.

`python -m carbine.editor` (or `carbine-editor`) opens Enginebay, a Qt for Python
desktop
window with the engine's own offscreen renderer in the middle. It eats its own
dogfood: every content verb is a public Python call. Adding a node calls
`carbine.new(kind)`, the tree walks `carbine.objects()` and each handle's
`children`, the inspector writes the handle's own properties, and File →
Save/Open call `carbine.saveProject` / `carbine.loadProject`. Right-drag orbits,
the wheel zooms, shift+right-drag pans, and Play toggles `carbine.player().enabled`.

The look is Blender-*styled*, not a Blender clone: compact dark headers, glyph
icons, collapsible panels, drag-scrub numbers, a corner axis gizmo and an orange
work-light accent. The layout stays simple — Scene above Properties on the left,
a big viewport in the middle, and a VS Code style dock below with a real shell
Terminal and a Python REPL (with `app` and `carbine` in scope). The viewport is
RGBA from `readPixels()` encoded as a PNG for Tk; no second renderer and no image
library are involved. The palette lives in a `theme.py` registry:
dark graphite panels, an orange work-light gradient over the viewport, monospace
numbers and Blended Blender-style stacking. The left side holds Scene above
Properties (a selected handle's fields, or the world's when nothing is chosen).
The bottom dock has two real panes: a shell on a pty (Terminal) and Python's
`InteractiveConsole` (Python REPL), where `app` is the editor and `carbine` the
engine.
