"""Headless Blender exporter used by `carbine.importBlend`.

This file is not imported by Carbine. Blender runs it with `--python`, after a
`--` separator, with `--out` and `--object` arguments. It writes a manifest and
one GLB per requested object into the output folder.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path


def safe_name(name: str) -> str:
    return re.sub(r"[^A-Za-z0-9_-]+", "_", name).strip("_") or "Object"


def main() -> None:
    args = sys.argv[sys.argv.index("--") + 1 :] if "--" in sys.argv else []
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", required=True)
    parser.add_argument("--object", default="all")
    options = parser.parse_args(args)

    import bpy  # noqa: PLC0415  (only available inside Blender)

    out = Path(options.out)
    out.mkdir(parents=True, exist_ok=True)
    objects = [item for item in bpy.data.objects if item.type == "MESH"]
    available = [item.name for item in objects]

    if options.object == "all":
        wanted = objects
    else:
        wanted = [item for item in objects if item.name == options.object]
        if not wanted:
            (out / "manifest.json").write_text(
                json.dumps({"error": "object not found", "available": available}),
                encoding="utf-8",
            )
            raise SystemExit(2)

    manifest = {"objects": []}
    for item in wanted:
        bpy.ops.object.select_all(action="DESELECT")
        item.select_set(True)
        bpy.context.view_layer.objects.active = item
        target = out / f"{safe_name(item.name)}.glb"
        bpy.ops.export_scene.gltf(
            filepath=str(target),
            export_format="GLB",
            use_selection=True,
            export_apply=True,
        )
        manifest["objects"].append(
            {
                "name": item.name,
                "file": target.name,
                "location": list(item.location),
                "rotation": list(item.rotation_euler),
                "scale": list(item.scale),
            }
        )

    (out / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")


if __name__ == "__main__":
    main()
