import os

__version__: str

# Permanent easter egg: one of the alien sayings, picked at random. No state change.
def alien() -> str: ...
def nick() -> str:
    """A small Nick Eh 30 easter egg; rolls one line, touches nothing."""

# A fresh chess board, with the rules in Rust.
def chess() -> Chess: ...


class Clock:
    """Frame timing. `variable` is the old wall-clock step, `fixed` spends whole
    ticks from an accumulator, `manual` leaves stepping to `carbine.step()`."""

    mode: str  # variable, fixed or manual
    tickRate: float  # ticks per simulated second in fixed mode, default 60
    maxStepsPerFrame: int  # missed ticks one frame may run, default 5
    @property
    def elapsed(self) -> float: ...  # simulated seconds
    @property
    def tickCount(self) -> int: ...
    @property
    def betweenTicks(self) -> float: ...  # fraction toward the next fixed tick
    @property
    def dt(self) -> float: ...
    @property
    def fps(self) -> float: ...
    def manual(self) -> None: ...
    def reset(self) -> None: ...

class Action:
    """A named action handle. `keybind` is the live raw binding in its context."""

    @property
    def name(self) -> str: ...
    @property
    def context(self) -> str: ...
    keybind: str | list[str]
    def down(self) -> bool: ...
    def pressed(self) -> bool: ...
    def released(self) -> bool: ...
    def buffered(self, seconds: float = 0.15) -> bool: ...
    def value(self) -> int: ...

class Actions:
    """Named inputs over the raw keys. Bindings are grouped in contexts; `game` is
    where scripts start, and the top context's bindings win."""

    @property
    def contexts(self) -> list[str]: ...
    def new(self, name: str) -> Action: ...
    def get(self, name: str) -> Action | None: ...
    def remove(self, name: str) -> bool: ...
    def bind(self, action: str, keys: str | list[str] | tuple[str, ...]) -> None: ...
    def axis(self, action: str, negative: str, positive: str) -> None: ...
    def unbind(self, action: str | None = None) -> None: ...
    def pushContext(self, name: str) -> None: ...
    def popContext(self) -> str: ...
    def bindings(self) -> dict[str, list[str]]: ...
    def down(self, action: str) -> bool: ...
    def pressed(self, action: str) -> bool: ...
    def released(self, action: str) -> bool: ...
    def buffered(self, action: str, seconds: float = 0.15) -> bool: ...
    def value(self, action: str) -> int: ...
    def clear(self) -> None: ...

class Terrain:
    """One map: a node wearing the ground it draws, laid by `carbine.procedural.map()`
    or `carbine.new("terrain")`. It is scenery rather than a body, so the knobs it adds
    are about the ground - how far it reaches, how tall its hills stand, how finely it
    is counted and the dice it was rolled from - rather than about a shape the solver
    shoves. It is parented, moved, colored, skinned and destroyed like any node, and
    anything the floor catches walks on it without it being cut into a collider."""

    id: int
    name: str
    # Always "terrain", which is what tells this node from a body.
    kind: str
    parent: Object | Entity | Particle | Terrain | Sound | Video | None
    children: list[Object | Entity | Particle | Terrain | Sound | Video]
    def addChild(self, child: Object | Entity | Particle | Terrain | Sound | Video) -> None: ...
    def removeChild(self, child: Object | Entity | Particle | Terrain | Sound | Video) -> None: ...
    # Meters from the scene origin. The map is laid centered on the node, so moving it
    # carries the ground - and the floor anything standing on it is caught by - along.
    position: Vec3
    # Turning the node turns the ground with it: on its side it is a cliff face.
    rotation: Quat
    rotationEuler: Vec3
    # How far the ground reaches along length and width, in meters, as a
    # `(length, width)` pair. Writing a new one lays the ground again at the new reach;
    # the hills keep their shape, counted across the map rather than by the meter.
    # A Vec3 is read for its first two axes; the height of the hills is `relief`.
    size: tuple[float, float] | Vec3
    # How tall the hills stand above the node, in meters. Zero lays the ground flat.
    relief: float
    # How finely the ground is counted: "low", "medium" or "high". A finer grid is the
    # same hills seen closer. `procedural.mapQualities()` is the list.
    quality: str
    # The dice the hills were rolled from. Writing a new one lays the map that seed
    # names. A word is as good as a number.
    seed: int | str
    # The country the ground lays: "meadow", "forest", "desert" or "alpine". Writing
    # a new one lays the hills again and regrows the stand. `mapBiomes()` is the list.
    biome: str
    # How many seeded trees grow on the map. Writing a new count regrows only the
    # generated stand; anything a script hung on the map stays where it was.
    treeCount: int
    # Ground color accepts Vec3, RGB tuples, named colors or hex strings.
    color: Vec3 | str
    @property
    def colorHex(self) -> str: ...
    # The packed `.ktx2` the ground is skinned with, as a path. None paints it flat.
    # The tile is laid by the meter across the map, so a grass skin reads as one lawn.
    texture: str | None
    # Meters one tile of the skin covers. 1.0 lays a tile every meter; 0 smears the
    # picture once across the whole map.
    textureTiling: float
    # Frame rate of a layered skin; zero uses the rate painted into the flipbook.
    textureFps: float
    # Opacity from 0 (invisible) to 255 (opaque).
    transparent: float
    # Whether the ground is drawn at all. Hidden, it still holds its floor: a walker
    # stands on a map they cannot see.
    visible: bool
    # Takes the map and everything hung on it out of the world. The floor goes with it.
    def destroy(self) -> None: ...

class Procedural:
    """The content generators, `carbine.procedural`. These make things rather than
    asking for them: the particle generator takes a shape, a color or an image and
    turns it into a crowd flying through the world, the texture generator paints
    a surface and writes it as the `.ktx2` an object is skinned with, and the map
    generator lays a heightfield of seeded hills as ground to walk on."""

    # Writes a system into the world and hands back its handle. Every knob is
    # optional; one left out keeps the value the engine gives a fresh system, so
    # `particles()` alone is a rain veil and
    # `particles(shape="circle", color="#fff8f0", speed=1.2)` is snow.
    def particles(
        self,
        *,
        name: str | None = None,
        parent: Object | Entity | Particle | Terrain | Sound | Video | None = None,
        shape: str | None = None,
        count: int | None = None,
        size: float | None = None,
        speed: float | None = None,
        direction: Vec3 | tuple[float, float, float] | None = None,
        area: Vec3 | tuple[float, float, float] | None = None,
        lifetime: float | None = None,
        seed: int | str | None = None,
        color: Vec3 | str | None = None,
        image: str | None = None,
        active: bool | None = None,
        collide: bool | None = None,
        splash: int | None = None,
        recycle: bool | None = None,
    ) -> Particle: ...
    # The shapes a `Particle.shape` accepts.
    def shapes(self) -> list[str]: ...

    # Paints a surface and writes it as a `.ktx2`, answering with the path it wrote,
    # which is the picture an object wants:
    # `ground.texture = carbine.procedural.texture("grass", variation="moss")`.
    # `surface` is what the thing is made of, from `textureTypes()`; `variation` is
    # what has gone wrong with it, from `textureVariations(surface)`; `quality` is one
    # word for both the size of the tile and how far its detail is summed, off
    # `textureQualities()`, and is `medium` left alone. The three names are read
    # forgivingly - `lawn`, `hi`, `small` all land somewhere - and a name the engine
    # does not recognize raises ValueError, which says what it does offer. The picture
    # comes out of `seed`, so the same word paints the same surface for anybody. An
    # `out` that names a folder writes into it and anything else is the exact file;
    # left alone the tile lands in the folder the game is run from, named for
    # everything asked for so a rerun overwrites its own picture instead of adding a
    # second one. A folder that cannot be made raises OSError.
    def texture(
        self,
        surface: str,
        *,
        variation: str | None = None,
        quality: str | None = None,
        seed: int | str | None = None,
        out: str | os.PathLike[str] | None = None,
    ) -> str: ...
    # Paints a surface into an animated `.ktx2`. Each `frames` is its own seeded
    # take on the same recipe, stored as a layer with a full mip chain; `fps` is
    # written into the file so a skin pointed at it loops without a script.
    # `frames` is 8 and `fps` is 8 left alone; two to sixty-four frames are allowed.
    # The other knobs and `out` follow `texture()`.
    def flipbook(
        self,
        surface: str,
        *,
        frames: int | None = None,
        fps: float | None = None,
        variation: str | None = None,
        quality: str | None = None,
        seed: int | str | None = None,
        out: str | os.PathLike[str] | None = None,
    ) -> str: ...

    # The surfaces the generator paints.
    def textureTypes(self) -> list[str]: ...
    # The ways one surface can be ruined, which is what a `variation` may be named for
    # it. A surface that is not one of the four raises ValueError.
    def textureVariations(self, surface: str) -> list[str]: ...
    # The qualities, from the smallest tile to the largest.
    def textureQualities(self) -> list[str]: ...

    # Lays a map into the world and hands back its handle: ground that is somewhere
    # to stand instead of a flat plane. Every knob is optional; one left out keeps the
    # value the engine gives a fresh map, so `map()` alone is a 64-meter hill field and
    # `map(size=(256, 256), relief=20, seed="valley")` is a wide valley. `size` is how
    # far the ground reaches along length and width in meters (a Vec3 is read for its
    # first two axes); `relief` is how tall the hills stand above the node; `quality`
    # is how finely the ground is counted, off `mapQualities()`, and a finer grid is the
    # same hills seen closer. The hills come out of `seed`, so the same word lays the
    # same ground for anybody. The ground is laid once with every knob it was given.
    # A map is scenery: it holds its place, is walked on by anything the floor catches,
    # and is not a body the solver shoves. Skin it like any object -
    # `ground.texture = carbine.procedural.texture("grass")` - and the tile is laid by
    # the meter across it. A quality the engine does not recognize raises ValueError.
    # `biome` is the country the ground lays - `mapBiomes()` names them - and
    # `trees` is how many seeded trees grow on it. Left alone the count is what that
    # biome plants by default: a few on a meadow, a stand in a forest, none in a desert.
    def map(
        self,
        *,
        name: str | None = None,
        parent: Object | Entity | Particle | Terrain | Sound | Video | None = None,
        size: Vec3 | tuple[float, float] | None = None,
        relief: float | None = None,
        quality: str | None = None,
        seed: int | str | None = None,
        biome: str | None = None,
        trees: int | None = None,
    ) -> Terrain: ...
    # Raises a building: floors, walls, windows and a roof hanging under one root as
    # ordinary nodes, all rolled from `seed` before the first piece is laid. `style`
    # is one of `buildingStyles()`; `floors`, `width` and `depth` are stories and meters.
    def building(
        self,
        *,
        name: str | None = None,
        parent: Object | Entity | Particle | Terrain | Sound | Video | None = None,
        position: Vec3 | tuple[float, float, float] | None = None,
        floors: int | None = None,
        width: float | None = None,
        depth: float | None = None,
        style: str | None = None,
        seed: int | str | None = None,
    ) -> Object: ...
    # The silhouettes a building can be raised as.
    def buildingStyles(self) -> list[str]: ...

    # The qualities a map's `quality` takes, from the coarsest grid to the finest.
    def mapQualities(self) -> list[str]: ...
    # The countries a map can lay, from the gentlest to the steepest.
    def mapBiomes(self) -> list[str]: ...

class Packager:
    """The importer, `carbine.packager`. Carbine reads images as `.ktx2` and objects
    as `.glb`; audio (`.wav`/`.mp3`) and video (`.mp4`) go straight to a node. This
    turns an authored picture into the one format the engine reads; Enginebay
    does the same work when a file is dropped into a project."""

    # Converts a picture to `.ktx2` — BC7 blocks with a full mip chain, the bytes a
    # GPU reads without decoding — and returns the path it wrote. Left alone the file
    # lands beside its source under the same stem, so `assets/wood.png` answers
    # `assets/wood.ktx2`; an `out` that names a folder packs into it, and anything
    # else is the exact file to write. Skin objects with the path it hands back:
    # `carbine.new("cube").texture = carbine.packager.image("assets/wood.png")`.
    # Reading the source takes png, jpg, webp, tga and bmp; anything else raises
    # ValueError, and a folder it cannot make raises OSError. A `pathlib.Path` is as
    # good as a string for either name.
    def image(
        self, path: str | os.PathLike[str], *, out: str | os.PathLike[str] | None = None
    ) -> str: ...


scene: Scene
ui: Ui
physics: Physics
atmosphere: Atmosphere
procedural: Procedural
packager: Packager

# The frame limits, both absent until a game asks for them. `fpsCap` is a ceiling the
# window is told not to pass — `None`, or `0`, for no ceiling — and `monitorSync` hands
# the pace to the screen the window stands on, off by default so nothing but a cap the
# game named holds the frames. The lower of the two is what runs, so one game holds 90
# on a 144 Hz desktop and 60 on the laptop at the café without anyone noticing the
# difference. `monitorHz` is what the screen asks for — zero on some desktops until the
# first `render()` puts a frame up, and then re-asked every second, so unplugging is
# noticed — and `fpsLimit` is the rate the two settle at, `None` when neither holds.
# The flat floor the world is born with. Below zero, a walker can fall past it.
groundHeight: float
fpsCap: int | None
monitorSync: bool
monitorHz: int
fpsLimit: int | None
# Read-only measured FPS, refreshed every 0.25s; zero until sampled and after init/end.
fps: float

# How the edge of a shade is laid over the ground. `carbine.lightType = "blocky"`
# keeps the steps a single cast texel per pixel makes, which is a look of its own;
# "straight" — what the world starts with — weaves the readings of the cast together,
# turns the weave by where the pixel stands, lets the far readings count for less, and
# takes the cut off the border of the cast's picture. It costs the same either way: how
# much light is worked at all is `atmosphere.lightQuality`, and `lightTypes()` lists
# both looks.
lightType: str

def init(
    width: int = 1280,
    height: int = 720,
    *,
    window: bool = True,
    title: str = "Carbine",
) -> str: ...
def render() -> None: ...
def running() -> bool: ...
def viewport() -> tuple[int, int]: ...
def readPixels() -> bytes: ...
def close() -> None: ...

# Throws away what the script made. A handle takes that node and everything under it;
# "all" empties the scene of every node — objects, actors, UI, particle crowds, weather —
# and removes the disasters with it, which is the one call a teardown wants instead of
# one per object. The camera, the backdrop and the light are settings the game tuned, so
# `destroy("all")` leaves them alone. `end()` is `init()` in reverse: the scene comes back
# brand new, the player gives its camera and the pointer up, and the window closes. The
# frame limits are engine settings rather than scene content, so those stay as named.
def destroy(target: Object | Entity | Particle | Terrain | Sound | Video | str) -> None: ...
# Saves the authored scene as a project folder: one folder per object, geometry in
# `.glb`, audio in `.wav`/`.mp3`, and knobs in RON. Returns the folder path.
def saveProject(path: str | os.PathLike[str]) -> str: ...
# Loads a project folder, replacing the authored scene.
def loadProject(path: str | os.PathLike[str]) -> None: ...
def end() -> None: ...

# Creates a node and hands it back as the class it actually is: an `Object` for
# geometry, a light, a model anchor, a vehicle or a seat, a `Terrain` for
# `new("terrain")`, which lays a map with the engine's defaults, and a `Sound` for
# `new("sound")`, which plays a `.wav` or `.mp3` without drawing anything, and a
# `Video` for `new("video")`, a rectangle showing an `.mp4` with its sound. To name a
# map's size, relief and seed as it is laid, use `carbine.procedural.map()` instead.
def new(
    kind: str,
    *,
    name: str | None = None,
    parent: Object | Entity | Particle | Terrain | Sound | Video | None = None,
) -> Object | Terrain | Sound | Video: ...

# More of the same thing. Each copy hangs beside the original, starts where it stood
# and stands still from there, and comes back as the class the node is - a body's
# copies are `Object`s, an actor's are `Entity`s, a crowd's are `Particle`s. Left
# alone `count` is 1, and 0 makes none. Whatever the node carries is carried: size,
# color, skin, whether it takes gravity, what shape it is cut as, a UI element's
# corners, a crowd's knobs and its air, and the branch under it as copies of their
# own. Each copy then has its own place, turning, size and hit points.
def duplicate(
    target: Object | Entity | Particle | Terrain | Sound | Video,
    count: int = 1,
) -> list[Object | Entity | Particle | Terrain | Sound | Video]: ...

# Like `duplicate`, and the copies tied to the original in one configuration, the way
# Blender's linked duplicates share a data block. A write about what the thing *is*
# lands on every member - color, `transparent`, `texture`, `textureTiling`, `gravity`,
# `gravityPull`, `mass`, `anchored`, `collision`, `collisionType`, an actor's
# `hitPause` and `stayAfterDeath`, a UI element's `corner`, `polygon` and `outline`, a
# vehicle's `type`, `topSpeed`, `turnRate` and `grip`, and every particle knob except
# `active`.
# A write about where a member is, or how much of it is left, stays with that member:
# `position`, `rotation`, `size`, `scale`, `health`,
# `damage`, `visible`, a crowd's `restart()` - so twins can stand at fifty different
# windows and die one at a time. A copy of a member joins the group it was copied
# from; `duplicate` of one leaves the group, and the original only picks up a group
# when it is first copied by link.
# Text content, font size, wrapping and outline are shared; position and scale stay local.
def linkDuplicate(
    target: Object | Entity | Particle | Terrain | Sound | Video,
    count: int = 1,
) -> list[Object | Entity | Particle | Terrain | Sound | Video]: ...

def spawnEntity(
    kind: str | None = None,
    *,
    name: str | None = None,
    parent: Object | Entity | Particle | Terrain | Sound | Video | None = None,
    position: Vec3 | tuple[float, float, float] | None = None,
    health: float = 1.0,
    damage: float = 0.0,
) -> Entity: ...

def killEntity(entity: Entity) -> None: ...
def camera() -> Camera: ...
def player() -> Player: ...
def mouse() -> Mouse: ...
# What `new` accepts: the geometry kinds, plus "light", which lights rather than fills,
# "model", an empty node there to wear a `.glb`, "vehicle", which is a body wearing a
# drive, the two seats - "seat" to ride along in and "driverSeat", which drives the
# vehicle it hangs on - "terrain", which lays a map with the engine's defaults, and
# "sound", which plays a `.wav` or `.mp3` without drawing anything.
# A seat reads whatever a script feels like calling it: "chair", "passenger" and
# "Driver's Seat" all work.
def importBlend(
    path: str,
    object: str = "all",
    *,
    into: str | None = None,
) -> Object | list[Object]:
    """Import a Blender object by name, or every mesh with `object="all"`.

    Blender runs headlessly as an authoring tool; the result is GLB and normal
    Carbine nodes. No bpy-style API is added to Carbine.
    """
def blendObjects(path: str) -> list[str]:
    """Mesh object names in a `.blend`, for GUI pickers. No nodes are created."""
def objects() -> list[Object | Entity | Particle | Terrain | Sound | Video]:
    """Top-level authored nodes as their real handles; the root and sun are excluded."""
def kinds() -> list[str]: ...
# How the solver reads a body: "box", "sphere" and "mesh".
def collisionTypes() -> list[str]: ...
def lightTypes() -> list[str]: ...
# What a vehicle's `type` takes: "arcade" and "drift".
def handlingTypes() -> list[str]: ...
def dt() -> float: ...
def step(seconds: float) -> None: ...

# Keys are named by the position they sit in, so "w" means the key a French
# keyboard labels "z". `pressed` and `released` describe the last frame only.
def key(name: str) -> bool: ...
def pressed(name: str) -> bool: ...
def released(name: str) -> bool: ...
def keys() -> list[str]: ...

# Takes the pointer from the desktop, or hands it back. Reports what the window
# actually did, since a compositor can refuse. Only a player holds it.
def grabMouse(grab: bool) -> bool: ...

# For a test or a replay: input that did not come from a window.
def injectKey(name: str, down: bool) -> None: ...
def injectMouse(dx: float, dy: float) -> None: ...
def injectButton(name: str, down: bool) -> None: ...
