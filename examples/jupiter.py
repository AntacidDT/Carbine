"""A Jupiter-like place, walked by link-duplicated pawns.

    python examples/jupiter.py [count]

The world starts empty except for a spawn point, then a seeded sphere is skinned
with a generated gas-giant surface. A second spawn point sits on top of the sphere.
The sky is black with an orange horizon and fog. The player wears the MIT Carbine
character GLB; `count` (default 20) pawns are link duplicated around the place.

    WASD walk - mouse look - space jump - R scatter - close quit
"""

import math
import random
import sys
from pathlib import Path

import carbine

CHARACTER = Path.home() / "Documents" / "carbinecharacterMITlicensed.glb"
PAWN = Path.home() / "Documents" / "carbinepawn.glb"
COUNT = int(sys.argv[1]) if len(sys.argv) > 1 and sys.argv[1].isdigit() else 20
GENERATED = Path(__file__).resolve().parent / "generated" / "jupiter"
SKIN = GENERATED / "jupiter.ktx2"


def paint_jupiter():
    """Carbine paints the bands from a seed; no image file is hunted for."""
    GENERATED.mkdir(parents=True, exist_ok=True)
    if not SKIN.exists():
        carbine.packager.image(generated_picture(), out=str(SKIN))
    return str(SKIN)


def generated_picture():
    """A banded authored PNG, made here because the texture generator writes KTX2."""
    import struct
    import zlib

    width, height = 256, 256
    rows = []
    rng = random.Random(27)
    palette = [
        (196, 150, 108), (226, 196, 150), (164, 104, 74),
        (240, 216, 180), (186, 132, 94), (208, 168, 126),
    ]
    bands = [palette[rng.randrange(len(palette))] for _ in range(28)]
    for y in range(height):
        color = bands[y * len(bands) // height]
        row = b"\x00" + bytes(color) * width
        rows.append(row)
    raw = b"".join(rows)

    def chunk(tag, data):
        return (
            struct.pack(">I", len(data))
            + tag
            + data
            + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)
        )

    png = (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0))
        + chunk(b"IDAT", zlib.compress(raw))
        + chunk(b"IEND", b"")
    )
    path = GENERATED / "jupiter.png"
    path.write_bytes(png)
    return str(path)


def build_world():
    carbine.destroy("all")
    # The sphere's top is the floor here. There is no groundplane; the flat floor is
    # set to the sphere's surface so walking and falling agree with what is drawn.
    carbine.groundHeight = 0.0
    world = carbine.new("World")
    # A world normally brings a green groundplane; this place has none.
    for child in list(world.children):
        if child.kind == "groundplane":
            child.destroy()

    sky = carbine.atmosphere.sky()
    sky.zenith = "#000000"
    sky.horizon = "#c45c1f"
    carbine.atmosphere.fog = 55.0
    carbine.atmosphere.fogColor = "#a84f1c"

    planet = carbine.new("sphere", name="Jupiter", parent=world)
    planet.position = (0.0, 0.0, -120.0)
    planet.scale = (240.0, 240.0, 240.0)
    planet.texture = paint_jupiter()
    planet.textureTiling = 0.0
    planet.anchored = True
    planet.collision = True
    planet.collisionType = "sphere"

    spawn = next(child for child in world.children if child.kind == "spawnpoint")
    spawn.position = (0.0, 0.0, 0.0)
    atop = carbine.new("Spawnpoint", name="Spawnpoint on Jupiter", parent=world)
    atop.position = (0.0, 0.0, 120.0)
    return world, planet, spawn, atop


def hang_from_joint(limb, parent):
    """Put a limb under a pivot at its shoulder or hip, so it swings from the joint
    rather than spinning around its own middle."""
    height = limb.size.z
    joint = carbine.new("Model", name=f"{limb.name} Joint", parent=parent)
    joint.position = (
        limb.position.x,
        limb.position.y,
        limb.position.z + height * 0.5,
    )
    limb.parent = joint
    limb.position = (0.0, 0.0, -height * 0.5)
    return joint


def make_player(parent, spawn):
    body = carbine.new("Model", name="Carbine Character", parent=parent)
    rig = {}
    if CHARACTER.exists():
        body.model = str(CHARACTER)
        body.scale = (0.52, 0.52, 0.52)
        # The GLB faces the other way: turn its own frame, not the player controller.
        body.rotationEuler = (0.0, 0.0, 180.0)
        # A mesh collider on the root cuts every child surface, legs included.
        # Adding colliders to the limbs as well only doubles the solver's work.
        body.collision = True
        body.collisionType = "mesh"
        torso = next(
            (child for child in body.children if child.name == "Torso"), None
        )
        if torso is not None:
            for name in ("LeftArm", "RightArm", "LeftLeg", "RightLeg"):
                limb = next(
                    (child for child in torso.children if child.name == name), None
                )
                if limb is not None:
                    rig[name] = hang_from_joint(limb, torso)
    player = carbine.player()
    player.enabled = True
    player.mode = "third"
    player.speed = 8.0
    player.eyeHeight = 1.7
    player.position = tuple(spawn.position)
    player.body = body
    return body, rig


def scatter(parent, seed=7):
    rng = random.Random(seed)
    base = carbine.new("Model", name="Pawn Prime", parent=parent)
    base.model = str(PAWN) if PAWN.exists() else str(CHARACTER)
    # The pawn is a whole model, so its collision is the model's own surfaces.
    base.collision = True
    base.collisionType = "mesh"
    base.gravity = True
    base.anchored = False
    # Set the shape on the original before duplicating: every copy inherits it.
    base.collisionType = "mesh"
    pawns = carbine.linkDuplicate(base, COUNT)
    for index, pawn in enumerate(pawns):
        angle = index * 2.39996323
        radius = 30.0 * (index / max(COUNT, 1)) ** 0.5
        home = (
            rng.uniform(-radius, radius),
            rng.uniform(-radius, radius),
            rng.uniform(-4.0, 4.0),
        )
        pawn.position = home
        # They are copies of a model, not scenery: let the solver take them down to
        # the floor, and give each one its own slow drift.
        pawn.anchored = False
        pawn.gravity = True
        pawn.collision = True
        pawn.collisionType = "mesh"
    return base, pawns


def new_target(rng, around=34.0):
    angle = rng.uniform(0.0, math.tau)
    radius = rng.uniform(4.0, around)
    return (
        math.cos(angle) * radius,
        math.sin(angle) * radius,
        carbine.groundHeight,
    )


def walk_pawns(pawns, walkers, dt):
    """Pick a fresh seeded-looking target for each pawn when its stroll ends."""
    for index, pawn in enumerate(pawns):
        walker = walkers[index]
        walker["left"] -= dt
        if walker["left"] > 0.0:
            continue
        target = new_target(walker["rng"])
        seconds = walker["rng"].uniform(2.5, 6.0)
        pawn.animate(position=target, duration=seconds, easing="smooth")
        walker["left"] = seconds


def animate_player(player, rig, phase, dt=None):
    """One walk-cycle step: limbs swing from their joints, scaled by real speed."""
    seconds = carbine.dt() if dt is None else dt
    speed = (player.velocity.x**2 + player.velocity.y**2) ** 0.5
    phase += seconds * (2.0 + speed * 1.4)
    swing = min(1.0, speed / 6.0) * 32.0
    step = math.sin(phase) * swing
    for name, angle in (
        ("LeftLeg", step),
        ("RightLeg", -step),
        ("LeftArm", -step * 0.7),
        ("RightArm", step * 0.7),
    ):
        joint = rig.get(name)
        if joint is not None:
            joint.rotationEuler = (angle, 0.0, 0.0)
    return phase


def main() -> None:
    carbine.fpsCap = 90
    adapter = carbine.init(1280, 720, title="Carbine Jupiter")
    world, planet, spawn, atop = build_world()
    body, rig = make_player(world, spawn)
    base, pawns = scatter(world)
    walkers = [
        {"rng": random.Random(90210 + index), "left": random.uniform(0.5, 3.0)}
        for index in range(len(pawns))
    ]
    for index, pawn in enumerate(pawns):
        if index:
            walkers[index]["left"] = 0.05
    hud = carbine.ui.new("Text", name="HUD")
    hud.position = (24.0, 22.0, 0.0)
    hud.content = (
        f"Jupiter | {len(pawns):,} linked pawns | WASD walk, mouse look, space jump | "
        "1/3 camera, C toggle, R scatter | close quit"
    )
    print(f"{adapter}\n{hud.content}\nplanet skin {planet.texture}", flush=True)
    player = carbine.player()
    carbine.grabMouse(True)
    phase = 0.0
    frames = 0
    try:
        while carbine.running():
            carbine.render()
            frames += 1

            if carbine.pressed("1"):
                player.mode = "first"
            if carbine.pressed("3"):
                player.mode = "third"
            if carbine.pressed("c"):
                player.mode = "first" if player.mode == "third" else "third"

            # A walk cycle: legs and arms swing opposite ways from their joints.
            phase = animate_player(player, rig, phase)
            walk_pawns(pawns, walkers, carbine.dt())

            if carbine.pressed("r"):
                base.destroy()
                for pawn in pawns:
                    pawn.destroy()
                base, pawns = scatter(world, seed=random.randrange(1_000_000))
                walkers = [
                    {"rng": random.Random(random.randrange(1_000_000)), "left": 0.05}
                    for _ in pawns
                ]
                print(f"rescattered {len(pawns)} pawns", flush=True)
    finally:
        carbine.end()


if __name__ == "__main__":
    main()
