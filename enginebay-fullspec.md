# Enginebay'N3 — full specification

Enginebay is Carbine's desktop editor. It is a normal Python application built
entirely on Carbine's public API; adding a cube calls `carbine.new("cube")`,
editing calls a handle's own properties, saving calls `carbine.saveProject`, and
the viewport is the engine's own offscreen renderer. Nothing reaches into Rust
internals, and no second renderer is involved.

    python -m carbine.editor
    carbine-editor

Source layout:

| File | Role |
|---|---|
| `pkg/carbine/editor.py` | Enginebay'N3 Qt shell, workspaces, input and APIs |
| `pkg/carbine/enginebay_widgets.py` | N3 widgets: viewport, scene, properties, terminal, REPL, output, usage |
| `pkg/carbine/enginebay_style.py` | N3 palette, QSS and SVG icon loader |
| `pkg/carbine/enginebay_code.py` | VS Code-style tabs, line numbers, syntax highlighting, find bar, status strip |
| `pkg/carbine/enginebay_gizmo.py` | Projected move / rotate / scale gizmo drawn over the viewport frame |
| `pkg/carbine/enginebay_undo.py` | Editor-side undo commands; every command uses the public API |
| `pkg/carbine/icons/` | The 97-file Carbine SVG pack (24px and legacy 64px generations) |
| legacy `editors.py` / `widgets.py` / `theme.py` | Original Tk prototypes, no longer used by the editor |
| `pkg/carbine/__main__.py` | `python -m carbine` entry into Enginebay |
| `pyproject.toml` | `carbine-editor = "carbine.editor:main"` console script |

---

## 0. Spec v3 visual design (current)

The shell is dark, crisp and low-glare: `#181A1F` outer, `#1E2128` panels,
`#121418` terminal/REPL, `#2C313C` hairline dividers, no shadows or bubbly
cards. Blender supplies the viewport/inspector organization; VS Code supplies
the terminal/code feel; KDE/OpenChamber supplies the calm modern shell. Accent
orange `#EB7A28` is used only for active Build-side state and selection; code
focus uses `#F6B27A`. Sans is IBM Plex Sans 12 px (Inter/Segoe UI are fallbacks); mono is IBM Plex
Mono 12 px for numbers, paths and terminal text, with axis tags coloured X/Y/Z.
The inspector keeps a vertical icon rail at the side. The shell ships dark only, in charcoal greys with one warm orange `#E8823A`
and its lighter tint `#F6B27A` for active/focus state. Build and Layout are
72% viewport / 28% right column, with hierarchy 42% / inspector 58%. Script is
22% hierarchy+file info / 22% terminal / 56% code editor, with REPL and Output
beneath. The inspector's tabs sit in a quiet side rail;
panels scroll instead of compressing rows. Numeric fields are 26 px, right
aligned tabular value and unit, drag-scrub; scrolling over a field only changes
it once focused. The focused pane gets a single thin orange border. Child
windows (dialogs, menus) are centred inside the editor, not the desktop.

Workspaces are **Layout, Build, Script** and `+` (placeholder): Layout browses
and inspects, Build exposes the G/R/S gizmo mode buttons, Script hosts the code
editor and terminal. There is no separate Animate workspace.

### Older spec v2 additions (superseded where they conflict)

- **Scene is a flat project view** rooted at the project location. Saved objects
  appear directly by name/kind — no World folder to open. Real files appear as
  files. Double-click opens a file in the Code workspace. Symbols:
  `.glb` cube, video shape, picture frame, yellow `.py`, yellow `.txt`, blue
  `.md`. A saved object folder is drawn as its **kind** (cube, video, sound),
  not as a folder; only real container folders use the folder symbol.
  `SceneView` hides the date/size columns and loads the user's SVG pack from
  `pkg/carbine/icons/`; on the dark shell the neutral SVG stroke is retinted to
  the theme foreground while accent colours are preserved.
- **Viewport workspace** — viewport left, flat Scene viewer right-top, Right
  Window right-bottom, Output/Usage dock under the viewport.
- **Code workspace** — Scene left, real terminal right, REPL + Output bottom.
  Double-clicked files open as text tabs; Ctrl+S saves the active tab.
  The terminal tries to embed KDE Konsole via X11 foreign-window containers;
  where Konsole cannot be embedded, an in-process pty terminal takes over.
- **3D grid** — actual engine cubes forming a floor grid, not a 2D overlay.
  A fixed set of lines re-centres on the view focus and adapts its spacing to
  zoom distance (1/2/5/10/20/50/100/200 m), so the grid reads as infinite.
  Editor-only nodes are prefixed `__EB_` and removed before `saveProject`.
- **Import** — File → Import copies a file into the project folder and creates
  the matching node through `carbine.new` (model, video, sound or texture).
- **Selection outline** — an orange Blender/Roblox-style bounding box drawn by
  `Viewport` in Qt: projected edges, a soft glow pass and corner handles. It is
  not made of scene nodes, so it cannot alter or pollute a saved project.
- **Fly mode** — Shift + ` toggles WASD + mouse flight; click the viewport to
  lock the pointer, Esc to release. Fly rotation uses a gentler 0.12 factor than
  orbit dragging, and WASD moves at 3.5 m/s.
- **Modal transforms** — G move, R rotate, S scale; X/Y/Z lock an axis and
  typing a number enters an exact value. The projected gizmo highlights the
  locked axis; no separate HUD label is drawn. The Transform inspector separates
  position, rotation and size with hairline rules. Dragging calls `carbine.step(0)` so
  collidable bodies cannot be pushed through the floor.

---

## 1. Visual language

Enginebay is deliberately quiet. It borrows a *language* from Blender and VS
Code — flat dark/light strips, compact controls, tool icons, modal editing —
but does not clone Blender's Area/Workspace machinery.

### 1.1 Type

- UI: **IBM Plex Sans**, 10 pt, from Google Fonts (already installed locally).
- Numbers, console and code: **IBM Plex Mono**, 10 pt.
- No display face, no heavy letter spacing, no decorative headings.

### 1.2 Palette

Semantic tokens live in `theme.PALETTES` and are rebound at runtime:

| Token | Dark | Light | Use |
|---|---|---|---|
| `INK` | `#101215` | `#FFFFFF` | viewport / console background |
| `PANEL` | `#191C20` | `#ECECEF` | panel surface |
| `RAISED` | `#23272D` | `#FFFFFF` | controls, headers |
| `BORDER` | `#343A42` | `#D0D5DD` | separators, pressed fill |
| `TEXT` | `#E8EAED` | `#18181B` | normal foreground |
| `MUTED` | `#9AA1AA` | `#667085` | secondary labels |
| `ORANGE` | `#D9822B` | `#B45309` | warning text only |
| `RED` | `#FF6B6B` | `#DC2626` | error text |
| `SUCCESS` | `#00C853` | `#00C853` | successful operations |
| `GREEN` | `#4FD1A5` | `#047857` | engine green accent |
| `BLUE` | `#6FA8FF` | `#0369A1` | engine blue accent |

Light mode is the default startup mode. Orange is **never** chrome: no orange
labels, no orange tree selection, no orange button fill. It appears only in
warning text and the sun icon. Normal text is the surface foreground; error and
success text are coloured by role.

### 1.3 Buttons and states

- Fixed hit box; pressing never shrinks or reflows a button.
- Flat relief, thin border.
- Hover: subtle brightening toward `BORDER`.
- Pressed: `BORDER` fill, as if naturally pushed in.
- Active mode tab: a quiet fill, not an orange badge.
- No size animation, no icon swapping on press.

### 1.4 Text outlines

Engine text can carry its own outline colour:

```python
label = carbine.ui.new("Text")
label.color = "#FFFFFF"
label.outline = True
label.outlineWidth = 2
label.outlineColor = "#101010"   # Vec3, RGB tuple, named colour or hex
```

A writer normally picks a darker shade of the glyph colour: white text gets a
black edge, green text a dark green one. Core and renderer already consumed
`outline_color`; the Python binding was the missing piece. Text only — shapes
stroke with a numeric `outline` width.

---

## 2. Window structure

```
┌───────────────────────────────────────────────────────────────┐
│ File  Edit  Help                       Layout Build …   Theme │ menu + mode strip
│ View  Select  Add  Object   Overlays  Shading                 │ viewport header
├──────────────────────────────────────┬────────────────────────┤
│ ▢ tools                              │ Filter        + Add    │ hierarchy
│                                      │ ▸ World                │
│            VIEWPORT                   ├────────────────────────┤
│                                      │ [selector]             │ side window
│                                      │ Scene / Object / …     │
├──────────────────────────────────────┴────────────────────────┤
│ Terminal │ REPL │ Output │ Usage                             │ dock
├───────────────────────────────────────────────────────────────┤
│ adapter / project                              fps | clock    │ status
└───────────────────────────────────────────────────────────────┘
```

There is deliberately **no** `ENGINEBAY`, `HIERARCHY` or `SIDE WINDOW` text
anywhere. No Play button. No decorative labels.

### 2.1 Top strip

- Menus: `File` (New, Open project, Save project, Quit), `Edit` (Duplicate,
  Delete, Clear selection), `Help` (About Enginebay).
- Mode tabs: `Layout`, `Build`, `Script`, `+`. Names are
  Carbine-flavoured, not a copy of Blender's workspace list. `+` exists as a
  placeholder.
- Mode selection changes which *panels exist* in the dock, not which tab happens
  to be selected: Layout/Build show Output and Usage; Script adds REPL
  and Terminal. The terminal is Script-area only.

### 2.2 Viewport header

Flat labels: `View`, `Select`, `Add`, `Object`, plus `Overlays` and `Shading`.
Menus are conventional dropdowns; no raised button boxes.

- `View`: Reset view, Focus selection.
- `Select`: Select all, Clear selection.
- `Add`: creates any of the 11 advertised kinds.
- `Object`: Duplicate, Delete.
- `Overlays`: toggles the corner axis gizmo.
- `Shading`: Solid / Wire / Flat, written to `carbine.lightType`.

### 2.3 Right column

Top pane is the hierarchy: a search filter, `+ Add`, and a recursive tree of
`carbine.objects()` with kind initial glyphs. Clicking a row selects the handle.
Expanded rows are recorded before a refresh and restored after it, so selecting
a child no longer collapses its parent.

Bottom pane is the side window. Its header contains only a compact selector
(`Properties`, `Procedural`, `Modifiers`, `etc.`) aligned right. It chooses the
property tab: Properties→Scene, Procedural→World, Modifiers→Physics, etc.→Render.
No heading text.

The hierarchy has a `Files` / `Scene` switch. `Scene` is the default and walks
the live engine tree (including state not yet saved). `Files` shows **only**
what is on disk in the project folder; an empty project shows *Save Project to
populate Files*. Both views have a **+** action: in Files it creates a real
directory on disk, in Scene it adds an invisible group node that becomes a
directory only on Save Project. Both refresh on editor actions and every 30
frames (selection and expanded rows survive a refresh).
Text files open in the code editor on double-click; assets (`.glb`, `.ktx2`,
pictures, `.mp4`, `.wav`, `.mp3`, `.blend`) import into the scene on double-click
or through **Import to scene** in the context menu. Rows can be dragged onto
the viewport. The same happens when a file is dropped from the desktop file
manager onto the viewport — both arrive as `text/uri-list` and travel through
`import_file` / `importBlend`.

### 2.4 Bottom dock

A `QTabWidget` with four tabs in this order:

1. **Terminal** — a real shell on a pty.
2. **REPL** — Python console.
3. **Output** — editor log with semantic colours.
4. **Usage** — live telemetry.

### 2.5 Status bar

Left: adapter string and current project folder. Right: fps and clock elapsed.

---

## 3. Theme transition

Light/dark is a real circular reveal, not a sliding rectangle:

1. A 192 px alpha PNG stamp of a soft-edged disc is generated once.
2. On toggle, the disc grows from the centre of the theme button.
3. Motion is smoothstep (`t²(3−2t)`) over 30 frames at 11 ms.
4. The widget is resized to the disc's bounding box every frame, so the old
   theme remains visible **outside** the circle.
5. At completion, `theme.restyle` walks every live widget and repaints raw
   colour options, then the overlay is removed.
6. The sun/moon rotates in sync above the reveal.

Because the PNG has alpha, corners stay transparent — the result reads as a
real wipe rather than a rectangle sliding over the window.

---

## 4. Viewport

### 4.1 Rendering

- Engine initialised offscreen at `800 × 450` with `window=False`.
- Each frame: `carbine.render()` → `carbine.readPixels()` → `QImage` →
  `QPainter.drawImage` scaled to the widget.
- No PNG encoding: the measured viewport handoff is ~0.12 ms/frame instead of
  ~17 ms with Tkinter.

### 4.2 Navigation

| Input | Action |
|---|---|
| right-drag | orbit (`yaw`, `pitch`) |
| shift + right-drag | pan (`focus`) |
| wheel / Button-4/5 | zoom (`distance`, 1.5–200 m) |
| Home | reset view |

Camera position is derived from `focus`, yaw, pitch and distance;
`camera.lookAt(focus)`. The default view is yaw 35°, pitch 18°, distance 18 m,
which shows sky, horizon, groundplane and a faint scale grid on launch.

### 4.3 Picking and dragging

`pick_at(x, y)` projects every authored node (and its children) through the
camera basis and returns the nearest match by depth within a screen-space
radius derived from the node's `size`. This is an approximation — accurate
enough for primitives and anchors, not a true raycast against model triangles.

- Left click selects only; it never moves the object.
- G enters move mode, then:
  `position += right·dx·scale − up·dy·scale`, where `scale` comes from the
  camera FOV, depth and viewport height.
- After setting the target position the editor calls `carbine.step(0)`, so the
  solver gets a say: a collidable body will not be pushed under the groundplane
  or through another collider. Anchored, non-collidable scenery stays where the
  script puts it.
- `G` uses the same path, so mouse drag and keyboard grab agree.

A future engine-level `viewportPick` raycast would replace the projection
approximation without changing editor behaviour. Ctrl/shift+click toggles
objects into a multi-selection; G/R/S then transform every selected node.

### 4.4 Gizmos

An orange selection outline is computed from each node's real mesh: triangles
are transformed by the node's public position/rotation/scale (and child meshes
are included), and closed shapes draw their silhouette where a front-facing
triangle meets a back-facing one.  Open shapes draw their boundary.  Marker
kinds and editor grid nodes are excluded.  The outline is still Qt painting,
not engine content. The projected 3D gizmo
(coloured X/Y/Z axes for move, rings for rotate, square handles for scale)
hovers and locks to an axis when clicked. Its screen-space geometry is never
engine content, so it cannot enter a saved project. `G`, `R` and `S` open the
same modal transform with the gizmo visible; typing a number sets an exact
world value.

---

## 5. Keyboard model

A Qt event filter on `QApplication` handles key presses globally. They are
ignored while focus is in a `QLineEdit` or `QPlainTextEdit` (terminal, REPL,
filter field, picker) except `Escape`, `F3`, and `F5`, so typing is never
hijacked.

| Key | Action |
|---|---|
| `F3` | command palette |
| `F5` | toggle play |
| `F6` | freeze / resume simulation time |
| `F4` | hide / show the 2D UI layer |
| `Shift+A` | in-place Add menu: Object → kinds, Text File → Python/Markdown/Text |
| `G` | grab/move selection |
| `R` | rotate selection |
| `S` | scale selection |
| `X` / `Delete` | delete selection |
| `A` | select all authored roots; `Alt+A` clears |
| `Shift+D` | duplicate selection |
| `Ctrl+Z` / `Ctrl+Shift+Z` | undo / redo (also `Ctrl+Y`) |
| `F` | frame selection |
| `N` | toggle right column |
| `Home` | reset view |
| `Ctrl+S` | save active code file, or the project |
| `Ctrl+O` | open project |
| `Ctrl+N` | new scene |
| `1` / `3` | first / third person while playing |
| `Escape` | cancel modal transform, close picker, or clear selection |

### 5.1 Modal transforms

`G`, `R` and `S` record the selected node's original transform, camera basis,
depth and pointer position. Mouse movement applies the change continuously.
Click confirms and logs success; `Escape` restores the original values and logs
a warning. `X`/`Y`/`Z` lock one axis; `Shift+X`/`Y`/`Z` locks *all but* that
axis (Blender's exclusion lock). The gizmo marks active axes with `[X]` labels
and thicker strokes. The editor records confirmed transforms on its own undo
stack; the engine still has none.

### 5.2 Add picker

`Shift+A` pops a Blender-style `QMenu` at the pointer — no separate dialog.

- **Object** → Cube, Plane, Sphere, Cylinder, Cone, Light, Model, Vehicle,
  Terrain, Sound, Video, World. Each entry calls `carbine.new(kind)`.
- **UI (2D overlay)** → Square, Rectangle, Triangle, Hexagon, Circle, Text,
  Image, Video. Every entry calls `carbine.ui.new(kind)`: these are pixel-space
  elements on the overlay branch, never 3D world objects. `F4` hides or shows
  the whole UI layer; View → Show / hide UI does the same.
- **Physics** → every `carbine.physics.kinds()` disaster. Each is created with
  `carbine.physics.new(kind)` and immediately stopped, so nothing is running
  until its Start button in the Physics tab is pressed.
- **Text File** → Python (`.py`), Markdown (`.md`), Text (`.txt`), each created
  as a real file in the project folder with a drawn symbol icon.

Hidden kinds are not offered.

### 5.3 Context menus

Right-click a node in the scene/file tree, or right-click the viewport without
dragging (a right-drag still orbits), opens one menu: **Rename…**, **Duplicate**,
**Move / Rotate / Scale**, **Frame**, **Union**, **Add property**, **Delete**. **Union** groups two or
more selected objects under one invisible `Union` node by writing each child's
public `parent` property; it is an editor group, not a mesh boolean. **Add
property → Procedural texture** skins the node with `procedural.texture(...)`
(brick/grass/rock/sad) and **Enable collision / gravity / Make driveable** switch
on the matching knob when the handle has it. Rename is undoable. Right-click
empty viewport space offers **Add…** and **Reset view**. The gizmo and its
pointer maths follow whichever viewport is being driven, not just Layout.
Transform keys (G/R/S/X/A/F/Home) only act while the viewport has focus, so
typing in a panel is never hijacked; text fields keep plain characters except
Esc/F3/F5, which stay global. Shift+right-click the viewport places a projected
**3D cursor** on the ground under the pointer (right-drag still pans; plain
right-click opens the menu). It is drawn as an orange crosshair only in the
viewport and never during play; the next object added with Shift+A spawns there.
Destroyed handles are pruned from an active
transform, so a deletion mid-drag cancels quietly instead of repeating an error
on every mouse move; unexpected UI errors are logged at most once every two
seconds.

Viewport picking casts a ray against the real transformed mesh triangles
(Möller–Trumbore) and takes the nearest hit; markers without triangles fall
back to a small centre radius. A right-click menu is raised from Qt's
`customContextMenuRequested` slot, after the mouse event, so it cannot be
dismissed by the release that opened it. `F6` freezes the
simulation — render and stepping stop while the last frame stays on screen, so
objects can be placed and edited without gravity moving them.

### 5.4 Play and main.py

`F5` toggles play. Starting play enables `player()`, grabs the pointer, and runs
the project's `main.py` (the same entry a shipped build uses) in a namespace with
`carbine` and `app`. A fresh project is written with a starter `main.py`. While
playing, WASD/arrows and mouse motion over the viewport are fed to the player
via `injectKey` / `injectMouse`, and `1`/`3` pick first/third person. Number
fields change on the wheel only once they already have focus, so scrolling a
panel never bumps a value.

Picking caps a node's screen radius at 36 px, so the 1000 m groundplane no
longer swallows every click and an empty click leaves nothing selected (no
floating gizmo). Flat kinds (`plane`, `rectangle`, `square`) are all the same
unit quad in the engine — shape comes from `size`; the editor spawns a
rectangle at 2 × 1 × 1 m so it reads as a rectangle. Selecting a `sky` or
`skyceiling` opens the World tab, where both the `Sky` and `Skyceiling` panels
live (height and `warnIfLow` for the ceiling).

### 5.5 Command palette

`F3` opens the same filtered-list widget over a registry of 15 commands:

```
Add Cube, Add Sphere, Add Light, Delete Selected, Duplicate Selected,
Frame Selected, Reset View, Play / Stop, Toggle Theme, New Scene,
Save Project, Open Project, Toggle Side Panel, Nick Eh 30
```

Every command is a callable that uses the public API. `Nick Eh 30` logs one of
`carbine.nick()`'s lines as success text.

---

## 6. Dock panels

### 6.1 Terminal

A real `bash -i` on a pty. There is no separate input area — the `Text` widget
is the terminal:

- printable characters → `os.write(fd, char)`
- Enter → `\r`, Backspace → `\x7f`, Tab → `\t`
- arrows → ANSI escape sequences
- `Ctrl+C` → `\x03`, `Ctrl+D` → `\x04`
- Tk's default insertion is suppressed; the shell's echo is the only output.
- `TIOCSWINSZ` is updated on `<Configure>` so line editing wraps correctly.
- A `QSocketNotifier` drains pty bytes in the Qt event loop; ANSI escape
  sequences are stripped before display.

### 6.2 REPL

Python's real `code.InteractiveConsole` with `app`, `carbine` and `theme` in
scope. `>>>` / `...` prompts reflect continuation state. `Clear` empties the
pane. This is the intended path for hidden easter eggs and any API not exposed
in the UI.

### 6.3 Output

A disabled `Text` pane with four tags:

| Kind | Colour |
|---|---|
| normal | surface foreground |
| warning | orange |
| error | red |
| success | Bambu green `#00C853` |

Messages are written when objects are added, copied or deleted, the theme
changes, a mode is chosen, a transform is applied or cancelled, and projects
are saved or opened.

### 6.4 Usage

Live telemetry, refreshed every 10 frames:

- CPU % (process ticks vs wall time from `/proc/self/stat`)
- resident memory (from `/proc/self/statm`)
- engine FPS and frame ms (`carbine.fps`, `carbine.dt()`)
- clock mode and elapsed time
- tick count
- authored node count

This is system/engine usage, **not** a help page.

---

## 7. Properties editor

Vertical icon tabs: **World, Object, Materials, Physics, Player, Camera,
Atmosphere, Procedural, Render** (`1`–`9`). Fields share one column grid with
hairline rules between groups; the inspector scrolls instead of compressing
rows. World holds scene, clock and frame pacing
(groundHeight, fpsCap, monitorSync, monitorHz, fpsLimit, fps); Atmosphere holds
fog, time, Sky and Skyceiling; **Player** exposes `enabled`, `mode`, view/motion settings and the player's body:
a combo of authored nodes, **Use selected**, **Model… (.glb)** and **Add cube
body** all write `player.body` through the public API. **Eyes** shows eyeHeight
plus writable world eye coordinates — setting `eye.z` solves feet from
`eye - eyeHeight`, so the two stay consistent. **Feet** is read-only with
explicit **At 3D cursor / spawnpoint / selection / origin** actions; the editor
never silently chooses a player position, and Play does not place the player
without one of these actions (or a project `main.py`).
**Materials** edits a selected node's colour, opacity, texture and tiling, and
has an **Autoscale texture on resize** switch (on by default): when a node's
size is written through the editor, any skinned node in its branch whose
`textureTiling` is `0` (authored-UV smear) is raised to `1.0`, so a tile keeps
its metre size and does not stretch with the object. **Fix textures now** does
the same on demand; the engine's world-space tiling is used rather than a
second renderer trick.
opens **Procedural material…**: a dialog with presets (brick/grass/rock/sand and
mossy/dusty variants), surface, variation, quality, seed, tint and opacity. It
bakes into `<project>/Materials`, never into the engine folder, and leaves the
project file untouched until Save Project. **Render** carries light quality and
type plus quality/LOD readouts; the engine has no LOD knob, so none is faked. Panels are
collapsible (`Panel` widget). Numeric fields are `NumberField`: click-and-drag
to scrub, wheel to adjust (shift for fine steps), Enter to commit; axis tags
are coloured X/Y/Z and units are shown. Text fields commit on Enter.
Checkboxes and combos write immediately. With several nodes selected, a write
broadcasts to every selected handle that supports the property and is recorded
as one undo step. The inspector grows extra panels for the node's real role —
Actor, Light, Vehicle, Particles, Terrain, Media — and never offers a knob the
handle does not have. Marker kinds (`world`, `sky`, `skyceiling`, `spawnpoint`)
get a Scenery panel instead of physics controls; a selected `sky` points to the
World tab for its colours, and all of them have their own tree icons.
`touching()` is a method and is called, never shown as a raw value.

| Tab | Panels / fields |
|---|---|
| Scene | Scene: `groundHeight`, `fpsCap`. Clock: `mode`, `tickRate` |
| Object | Transform: name, position, rotationEuler, size. Appearance: color, visible, texture, model |
| Physics | Collision: collision, anchored, gravity, collisionType |
| World | Atmosphere: fog, fogColor. Sky: enabled, zenith, horizon |
| Render | Lighting: lightType, lightQuality |

When nothing is selected, the Properties editor still shows the Scene/World
panels, so the side window is never blank.

---

## 8. Dogfooding contract

Every editor verb goes through the same call a script makes:

| Editor action | Public call |
|---|---|
| Add | `carbine.new(kind)` |
| Duplicate | `carbine.duplicate(handle)` |
| Delete | `handle.destroy()` |
| Select | `carbine.objects()` + `children` |
| Edit transform | `handle.position`, `rotationEuler`, `size` |
| Save / open | `carbine.saveProject`, `carbine.loadProject` |
| Play | `carbine.player().enabled`, `mode` |
| Camera | `carbine.camera()` |
| Clock | `carbine.clock.mode`, `carbine.step()` |

The editor never imports engine internals. If a widget needs a new capability,
that capability should be added to the public API first.

---

## 9. Engine pieces Enginebay depends on

- `carbine.objects()` — top-level authored nodes as real handles; root and sun
  excluded. Added for the editor.
- Text `outlineColor` — described in §1.4.
- Groundplane collision and aligned top surface — the walkable floor.
- Fixed-mode video sync and display — the viewport frame path.
- Hidden `new("NickEh30")` — an easter egg, absent from `kinds()` and Add.

---

## 10. Easter eggs

| Entry | Effect |
|---|---|
| `carbine.alien()` | rolls one of seven permanent alien sayings |
| `carbine.nick()` | rolls one of six Nick Eh 30 lines |
| `carbine.new("NickEh30")` | spawns a cube named `Nick Eh 30` and prints the exact `[HELP]` warning |
| F3 → `Nick Eh 30` | logs a `carbine.nick()` line in Output |

None of these advance an engine seed or modify the scene beyond the hidden
cube.

---

## 11. Known limits / not yet built

- Viewport picking is projection-based, not a true triangle raycast.
- The `+` mode tab is a placeholder.
- Undo is an editor command stack (property writes and whole subtrees), not a
  continuous engine snapshot; it does not cross `loadProject`.
- No material, modifier, or asset-browser system.
- No editor state persistence for panel layout or open modes.
- Free (unlocked) modal transforms move in the camera's screen plane; axis locks
  move in world metres. The gizmo is projected geometry, not a true 3D widget.

These are deliberate boundaries, not bugs.

---

## 12. Verification

- `cargo fmt --all`, `cargo clippy --workspace --all-targets`.
- `cargo test --workspace`.
- `.venv/bin/pytest -q` covers UI nodes, outline colour, hidden kind, objects,
  projects, rendering, video and editor helpers; `tests/test_enginebay.py`
  covers launch, four workspaces, G/R/S with numeric entry, undo/redo,
  multi-select, the code editor and the icon pack.
- Headless smoke runs under `xvfb-run -a` exercise: launching, adding an
  object, REPL commands, terminal commands, theme toggling, workspace/mode
  switching, and clean shutdown.

No commits are made unless explicitly requested.
