"""Walk around as the carbine pawn.

    python examples/pawn_walk.py

The MIT-licensed `carbinepawn.glb` in ~/Documents is worn as the player's body.
A World brings the green groundplane, sky ceiling, sky, sun and spawn point;
a seeded scatter of crates, balls and pillars gives you something to walk among.

    WASD        walk
    mouse       look (click to grab the pointer, Escape to release)
    space       jump
    R           scatter a new set of props
    close       quit
"""

import random
from pathlib import Path

import carbine

PAWN = Path.home() / "Documents" / "carbinepawn.glb"
COLORS = [
    "#eb7a34", "#4f7fbf", "#d95f5f", "#6aaa64",
    "#b07cc6", "#d8b24a", "#5c6b73", "#e8ded0",
]
KINDS = ["cube", "sphere", "cube", "rectangle"]


def make_player(world):
    """The pawn is a GLB worn by a player body, scaled to about two meters."""
    body = carbine.new("Model", name="Pawn", parent=world)
    body.model = str(PAWN)
    body.scale = (0.52, 0.52, 0.52)

    player = carbine.player()
    player.enabled = True
    player.mode = "third"
    player.speed = 6.0
    player.distance = 6.0
    player.position = (0.0, 0.0, 0.0)
    player.body = body
    return body


def scatter(parent, seed=7, count=28):
    """A few dozen ordinary objects around the spawn, kept off the start spot."""
    rng = random.Random(seed)
    props = []
    for index in range(count):
        kind = rng.choice(KINDS)
        x = rng.uniform(-38.0, 38.0)
        y = rng.uniform(-38.0, 38.0)
        if abs(x) < 6.0 and abs(y) < 6.0:
            continue

        prop = carbine.new(kind, name=f"Prop {index + 1}", parent=parent)
        size = rng.uniform(0.8, 2.2)
        if kind == "rectangle":
            prop.size = (size, size, rng.uniform(2.0, 5.0))
        else:
            prop.size = (size, size, size)
        prop.color = rng.choice(COLORS)
        prop.position = (x, y, rng.uniform(2.0, 9.0))
        if kind == "cube":
            prop.collision = True
            prop.collisionType = "box"
            prop.gravity = True
        elif kind == "sphere":
            prop.collisionType = "sphere"
            prop.gravity = True
        props.append(prop)
    return props


def clear_props(props):
    for prop in props:
        prop.destroy()


def main() -> None:
    if not PAWN.exists():
        raise SystemExit(f"No pawn model at {PAWN}")

    carbine.fpsCap = 90
    adapter = carbine.init(1280, 720, title="Carbine Pawn Walk")
    carbine.atmosphere.time("14:00")
    carbine.grabMouse = True

    world = carbine.new("World")
    body = make_player(world)
    props = scatter(world)

    hud = carbine.ui.new("Text", name="HUD")
    hud.position = (24.0, 22.0, 0.0)
    hud.content = "WASD walk - mouse look - space jump - R new props - close to quit"
    print(f"{adapter}\n{hud.content}\nusing {PAWN}")

    try:
        while carbine.running():
            carbine.render()
            hud.content = (
                f"WASD walk - mouse look - space jump - R new props | "
                f"pos {tuple(round(v, 1) for v in carbine.player().position)}"
            )
            if carbine.pressed("r"):
                clear_props(props)
                props = scatter(world, seed=random.randrange(1_000_000))
                print(f"scattered {len(props)} new props")
    finally:
        carbine.end()


if __name__ == "__main__":
    main()
