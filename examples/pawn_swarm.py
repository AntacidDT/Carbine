"""Link-duplicate stress test: thousands of pawns, one mesh handle.

    python examples/pawn_swarm.py [count]

Default count is 50,000. The pawn GLB is loaded once; `carbine.linkDuplicate`
gives every copy the same mesh handle, so the GPU uploads one vertex buffer and
the frame cost is the scene walk and the draw calls. The HUD prints FPS.

    R     rebuild the swarm
    close quit
"""

import math
import random
import sys
import time
from pathlib import Path

import carbine

PAWN = Path.home() / "Documents" / "carbinepawn.glb"
COUNT = int(sys.argv[1]) if len(sys.argv) > 1 and sys.argv[1].isdigit() else 50_000
SPREAD = 900.0


def make_base():
    """One entity wearing the pawn GLB, left at the origin."""
    base = carbine.spawnEntity()
    base.name = "Pawn Prime"
    base.model = str(PAWN)
    return base


def build(count):
    base = make_base()
    rng = random.Random(1234)
    copies = carbine.linkDuplicate(base, count)
    for index, pawn in enumerate(copies):
        angle = index * 2.39996323
        radius = SPREAD * math.sqrt((index + 1) / max(count, 1))
        pawn.position = (
            math.cos(angle) * radius,
            math.sin(angle) * radius,
            rng.uniform(-1.0, 1.0),
        )
    return base, copies


def clear(base, copies):
    if base is not None:
        base.destroy()
    for pawn in copies:
        pawn.destroy()


def main() -> None:
    if not PAWN.exists():
        raise SystemExit(f"No pawn model at {PAWN}")

    adapter = carbine.init(1280, 720, title="Carbine Pawn Swarm")
    carbine.atmosphere.time("14:00")
    camera = carbine.camera()
    camera.mode = "orthographic"
    camera.position = (0.0, 0.0, 800.0)
    camera.target = (0.0, 0.0, 0.0)
    camera.viewHeight = SPREAD * 1.1

    hud = carbine.ui.new("Text", name="FPS")
    hud.position = (24.0, 22.0, 0.0)
    hud.content = f"building {COUNT} linked pawns..."

    print(f"{adapter}\nbuilding {COUNT} linked pawns...", flush=True)
    began = time.perf_counter()
    base, copies = build(COUNT)
    print(f"built in {time.perf_counter() - began:.2f}s", flush=True)

    frames = 0
    reported = time.monotonic()
    try:
        while carbine.running():
            carbine.render()
            frames += 1
            now = time.monotonic()
            if now - reported >= 1.0:
                line = (
                    f"{len(copies):,} linked pawns | {carbine.fps:.1f} FPS | "
                    f"{carbine.dt() * 1000:.1f} ms | {carbine.scene.nodeCount:,} nodes"
                )
                hud.content = line
                print(line, flush=True)
                frames = 0
                reported = now
            if carbine.pressed("r"):
                clear(base, copies)
                base, copies = build(COUNT)
    finally:
        carbine.end()


if __name__ == "__main__":
    main()
