"""Enginebay's pieces that do not need a display.

The editor is a consumer of the public Python API. These checks keep that true:
the kinds it offers are real `carbine.new` kinds, and its pixel handoff to Tk is
a real PNG with the viewport's dimensions.
"""

import struct

import carbine
from carbine.editor import KINDS, rgba_to_png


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
