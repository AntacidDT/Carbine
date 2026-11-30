"""Witty Alien audio benchmark: "Sequence 01.mp4" played through Carbine.

    python examples/witty_alien.py [path]

The clip is a world object on a cinema screen: its H.264 picture is decoded by
rusty_h264, its AAC track by Symphonia and the mixer, and both share one playhead.
You can walk around the screen as the MIT-licensed Carbine character. The console
prints FPS and the frame time once a second so the A/V path can be judged live.

    WASD walk - mouse look - space jump
    P pause - L loop - up/down volume - Q/E camera - Z/X seek - R restart - close quit
"""

import sys
import time
from pathlib import Path

import carbine

CLIP = Path(sys.argv[1]) if len(sys.argv) > 1 else Path.home() / "Sequence 01.mp4"
CHARACTER = Path.home() / "Documents" / "carbinecharacterMITlicensed.glb"
# The screen hangs 3 m above the floor, and the whole cinema sits at Y=12.
LEVEL = 12.0


def frame_controls(screen, player, state):
    """Read the keys once per frame and apply them to the film and camera."""
    if carbine.pressed("p"):
        if screen.playing:
            screen.stop()
        else:
            screen.play()
            screen.scale = (16.0, 9.0, 1.0)
            screen.rotationEuler = (90.0, 0.0, 0.0)
    if carbine.pressed("l"):
        screen.looping = not screen.looping
    if carbine.key("up"):
        screen.volume = min(1.0, screen.volume + 0.02)
    if carbine.key("down"):
        screen.volume = max(0.0, screen.volume - 0.02)
    if carbine.pressed("q"):
        state["distance"] = min(16.0, state["distance"] + 1.0)
        player.distance = state["distance"]
    if carbine.pressed("e"):
        state["distance"] = max(2.0, state["distance"] - 1.0)
        player.distance = state["distance"]
    if carbine.pressed("z"):
        screen.time = max(0.0, screen.time - 2.0)
    if carbine.pressed("x"):
        screen.time = min(screen.duration, screen.time + 2.0)
    if carbine.pressed("r"):
        screen.stop()
        screen.play()
        screen.scale = (16.0, 9.0, 1.0)


def describe_parts(node, depth=0):
    """A one-off console dump so the collider tree can be inspected."""
    lines = [
        f"{'  ' * depth}{node.kind} {node.name}: size "
        f"({node.size.x:.2f}, {node.size.y:.2f}, {node.size.z:.2f}) "
        f"collision={node.collision} shape={node.collisionType}"
    ]
    for child in node.children:
        lines.extend(describe_parts(child, depth + 1))
    return lines


def make_cinema():
    """Dark room, walkable floor, framed screen and a player body."""
    # A real sky, not a black void: the engine's daylight gradient.
    sky = carbine.atmosphere.sky()
    sky.enabled = True
    sky.colors("#2f6cb3", "#cfe1ee")
    carbine.atmosphere.fog = 0.0
    carbine.groundHeight = LEVEL

    floor = carbine.new("plane", name="Cinema floor")
    floor.scale = (40.0, 24.0, 1.0)
    floor.position = (0.0, 0.0, LEVEL - 0.5)
    floor.color = "#1c1c20"
    floor.collision = True

    body = carbine.new("Model", name="Cinema spectator")
    if CHARACTER.is_file():
        body.model = str(CHARACTER)
        body.scale = (0.52, 0.52, 0.52)
        # The GLB faces the other way; turn the model, not the controller.
        body.rotationEuler = (0.0, 0.0, 180.0)
        body.collision = True
        body.collisionType = "mesh"
        # One mesh collider on the root already cuts every child surface, legs
        # included. Separate limb colliders only double the solver's work.
        print(
            "body collider (one mesh cut covers every child):\n"
            + "\n".join(describe_parts(body)),
            flush=True,
        )

    player = carbine.player()
    player.enabled = True
    player.mode = "third"
    player.speed = 7.0
    player.eyeHeight = 1.7
    player.distance = 8.0
    player.position = (0.0, -9.0, LEVEL)
    # yaw 0 faces +X; the screen is along +Y from the seat.
    player.yaw = 90.0
    player.body = body
    return player


def main() -> None:
    if not CLIP.is_file():
        raise SystemExit(f"No clip at {CLIP}")

    carbine.fpsCap = 120
    adapter = carbine.init(1280, 720, title="Carbine — Witty Alien benchmark")
    carbine.destroy("all")
    player = make_cinema()
    # The pointer must be grabbed for mouse look. Escape releases it, click regrabs.
    carbine.grabMouse(True)

    screen = carbine.new("Video", name="Sequence 01")
    screen.source = str(CLIP)
    screen.position = (0.0, 0.0, LEVEL + 3.0)
    screen.looping = True
    screen.volume = 1.0
    screen.play()
    # `play()` first shapes the rectangle to the film's aspect; size it afterwards.
    screen.scale = (16.0, 9.0, 1.0)
    # Stand the rectangle up so the spectator sees a screen, not a floor tile.
    screen.rotationEuler = (90.0, 0.0, 0.0)

    plate = carbine.ui.new("square", name="HUD plate")
    plate.position = (350.0, 24.0, 0.0)
    plate.scale = (690, 44, 1)
    plate.color = "#101014"
    plate.transparent = 210.0
    hud = carbine.ui.new("Text", name="Benchmark")
    hud.position = (24.0, 22.0, 0.0)
    hud.content = "loading..."

    print(
        f"{adapter}\n{CLIP.name}: {screen.width}x{screen.height} at "
        f"{screen.fps:.1f} fps, {screen.duration:.2f}s\n"
        "WASD walk - mouse look - space jump - P pause - L loop - "
        "up/down volume - Q/E camera - Z/X seek - R restart - close",
        flush=True,
    )

    reported = time.monotonic()
    worst_ms = 0.0
    state = {"distance": 8.0}
    try:
        while carbine.running():
            began = time.perf_counter()
            carbine.render()
            worst_ms = max(worst_ms, (time.perf_counter() - began) * 1000.0)
            now = time.monotonic()
            if now - reported >= 1.0:
                pos = player.position
                line = (
                    f"{carbine.fps:5.1f} fps | {carbine.dt() * 1000:5.1f} ms | "
                    f"worst {worst_ms:5.1f} ms | "
                    f"xyz ({pos.x:6.1f}, {pos.y:6.1f}, {pos.z:5.1f}) | "
                    f"{'grounded' if player.grounded else 'airborne'} | "
                    f"playhead {screen.time:6.2f}s / {screen.duration:.2f}s | "
                    f"{'playing' if screen.playing else 'stopped'}"
                )
                hud.content = line
                print(line, flush=True)
                reported = now
            frame_controls(screen, player, state)
    finally:
        carbine.end()


if __name__ == "__main__":
    main()
