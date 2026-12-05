"""Blender import: one API, `object="name"` or `object="all"`.

Blender is only an authoring tool here. The test skips when it is not installed.
"""

import shutil
import subprocess
from pathlib import Path

import pytest

import carbine

pytestmark = pytest.mark.skipif(
    shutil.which("blender") is None, reason="Blender is not installed"
)


@pytest.fixture(scope="module")
def blend(tmp_path_factory):
    folder = tmp_path_factory.mktemp("blend")
    source = folder / "make.py"
    scene = folder / "scene.blend"
    source.write_text(
        "import bpy\n"
        "bpy.ops.object.select_all(action='SELECT')\n"
        "bpy.ops.object.delete()\n"
        "bpy.ops.mesh.primitive_cube_add(location=(1,2,3))\n"
        "bpy.context.object.name='Crate'\n"
        "bpy.ops.mesh.primitive_uv_sphere_add(location=(4,5,6))\n"
        "bpy.context.object.name='Ball'\n"
        f"bpy.ops.wm.save_as_mainfile(filepath={str(scene)!r})\n",
        encoding="utf-8",
    )
    result = subprocess.run(
        [shutil.which("blender"), "-b", "--python", str(source)],
        capture_output=True,
        text=True,
    )
    if result.returncode or not scene.is_file():
        pytest.skip(f"could not author a .blend fixture: {result.stderr[-200:]}")
    return scene


def test_blend_objects_lists_names(blend):
    assert carbine.blendObjects(str(blend)) == ["Ball", "Crate"]


def test_import_one_blender_object(headless, blend, tmp_path):
    node = carbine.importBlend(str(blend), object="Crate", into=str(tmp_path / "one"))
    assert node.name == "Crate"
    assert Path(node.model).is_file()
    assert node.collision is True
    assert node.collisionType == "mesh"


def test_import_all_blender_objects(headless, blend, tmp_path):
    nodes = carbine.importBlend(str(blend), object="all", into=str(tmp_path / "all"))
    assert {node.name for node in nodes} == {"Crate", "Ball"}


def test_unknown_blender_object_lists_available(headless, blend, tmp_path):
    with pytest.raises(ValueError, match="available: Ball, Crate"):
        carbine.importBlend(str(blend), object="Nope", into=str(tmp_path / "bad"))
