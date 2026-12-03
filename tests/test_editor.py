"""Enginebay's pieces that do not need a display.

The editor is a consumer of the public Python API. These checks keep that true:
the kinds it offers are real `carbine.new` kinds, and its pixel handoff to Tk is
a real PNG with the viewport's dimensions.
"""

import struct

import carbine
from carbine.editor import KINDS, rgba_to_png
from carbine.fileview import load_icon, symbol_for


def test_editor_kinds_are_engine_kinds():
    assert set(KINDS) <= set(carbine.kinds())


def test_rgba_becomes_a_png_tk_can_show():
    width, height = 4, 2
    pixels = bytes([255, 0, 0, 255] * width * height)
    png = rgba_to_png(pixels, width, height)

    assert png[:8] == b"\x89PNG\r\n\x1a\n"
    assert struct.unpack(">II", png[16:24]) == (width, height)
    assert png[24] == 8  # bit depth
    assert png[25] == 6  # RGBA
    assert png.endswith(b"IEND\xaeB`\x82")


def test_object_folders_look_like_objects_not_folders(tmp_path):
    video = tmp_path / "clip"
    video.mkdir()
    (video / "object.ron").write_text('(kind: "video",)')
    sound = tmp_path / "tone"
    sound.mkdir()
    (sound / "object.ron").write_text('(kind: "sound",)')
    cube = tmp_path / "Crate"
    cube.mkdir()
    (cube / "object.ron").write_text('(kind: "cube",)')
    plain = tmp_path / "assets"
    plain.mkdir()
    assert symbol_for(str(video)) == "video"
    assert symbol_for(str(sound)) == "sound"
    assert symbol_for(str(cube)) == "cube"
    assert symbol_for(str(plain)) == "folder"


def test_scene_symbols_follow_file_types():
    assert symbol_for("Body.glb") == "cube"
    assert symbol_for("clip.mp4") == "video"
    assert symbol_for("skin.ktx2") == "frame"
    assert symbol_for("main.py") == "py"
    assert symbol_for("notes.txt") == "txt"
    assert symbol_for("README.md") == "md"


def test_the_user_icon_pack_loads():
    from PySide6 import QtWidgets

    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    for kind in ("cube", "video", "sound", "frame", "folder", "py", "txt", "md", "ron", "file"):
        assert load_icon(kind) is not None, kind
