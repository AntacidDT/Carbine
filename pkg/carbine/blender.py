"""Blender import through Carbine's own API.

`bpy` is never imported into Carbine. Blender runs as a headless authoring tool,
exports GLB files, and every resulting object is created with `carbine.new` like
any other node.
"""

from __future__ import annotations

import hashlib
import json
import shutil
import subprocess
import tempfile
from pathlib import Path

EXPORTER = Path(__file__).resolve().parent / "blender_exporter.py"


def import_blend(
    path: str,
    object: str = "all",
    *,
    into: str | None = None,
):
    """Import a Blender object, or all of them, from a `.blend` file.

    `object="Cube"` imports one mesh; `object="all"` imports every mesh and
    returns a list. The call needs Blender on PATH, but the resulting project
    does not: only GLB files are kept.
    """
    import carbine  # imported late to avoid a package import cycle

    source = Path(path)
    if source.suffix.lower() != ".blend":
        raise ValueError(f"{source.name} is not a .blend file")
    if not source.is_file():
        raise ValueError(f"no file at {source}")

    blender = shutil.which("blender")
    if blender is None:
        raise RuntimeError("Blender is required to import .blend files")

    destination = _destination(source, into)
    destination.mkdir(parents=True, exist_ok=True)
    result = subprocess.run(
        [
            blender, "-b", str(source),
            "--python", str(EXPORTER),
            "--", "--out", str(destination), "--object", str(object),
        ],
        capture_output=True,
        text=True,
    )
    manifest_path = destination / "manifest.json"
    if not manifest_path.is_file():
        detail = (result.stderr or result.stdout).strip().splitlines()[-1:] or [""]
        raise RuntimeError(f"Blender export failed: {detail[0]}")

    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    if "error" in manifest:
        available = ", ".join(manifest.get("available", [])) or "none"
        raise ValueError(f"no Blender object named {object!r}; available: {available}")

    created = []
    for entry in manifest["objects"]:
        node = carbine.new("model", name=entry["name"])
        node.model = str(destination / entry["file"])
        node.position = tuple(entry["location"])
        node.rotationEuler = tuple(entry["rotation"])
        node.scale = tuple(entry["scale"])
        node.collision = True
        node.collisionType = "mesh"
        created.append(node)

    if object != "all":
        return created[0]
    return created


def _destination(source: Path, into: str | None) -> Path:
    if into is not None:
        return Path(into)
    digest = hashlib.sha1(str(source.resolve()).encode("utf-8")).hexdigest()[:8]
    base = Path.home() / "Documents" / "Carbine Projects" / "Imports"
    return base / f"{source.stem}_{digest}"


def blend_objects(path: str) -> list[str]:
    """List mesh object names in a `.blend` without creating any Carbine nodes."""
    source = Path(path)
    if source.suffix.lower() != ".blend" or not source.is_file():
        raise ValueError(f"no .blend file at {source}")
    blender = shutil.which("blender")
    if blender is None:
        raise RuntimeError("Blender is required to inspect .blend files")
    with tempfile.TemporaryDirectory(prefix="carbine-blend-list-") as folder:
        result = subprocess.run(
            [
                blender, "-b", str(source),
                "--python", str(EXPORTER),
                "--", "--out", folder, "--object", "all",
            ],
            capture_output=True,
            text=True,
        )
        manifest = Path(folder) / "manifest.json"
        if not manifest.is_file():
            detail = (result.stderr or result.stdout).strip().splitlines()[-1:] or [""]
            raise RuntimeError(f"Blender inspect failed: {detail[0]}")
        data = json.loads(manifest.read_text(encoding="utf-8"))
        return sorted(entry["name"] for entry in data.get("objects", []))
