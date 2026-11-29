# Carbine

Carbine **0.2** — a Rust engine with a thin Python scripting layer. See `fullspec.md` for the live API
contract and `mapAndaudioprocess.md` for the working log.

Quick starts:

```bash
python examples/maps.py
python examples/sound.py
python examples/video.py [clip.mp4]
python examples/pawn_walk.py
python examples/pawn_swarm.py [count]
python examples/jupiter.py [count]
python examples/witty_alien.py [clip.mp4]
```

Save a scene as a folder of objects:

```python
import carbine
carbine.saveProject("MyWorld")
carbine.loadProject("MyWorld")
```
