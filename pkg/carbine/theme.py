"""Enginebay's look: dark graphite with warm orange light.

No image library and no third-party widget set. Gradients are PNG bytes made
here and handed to Tk; the rest is a `ttk.Style` registry so every panel speaks
the same language.
"""

from __future__ import annotations

import re
import struct
import tkinter as tk
import tkinter.font
import zlib
from tkinter import ttk

# Moo-style semantic tokens. Dark is zinc-derived; light follows Bootstrap's
# neutral steps. The module-level names below are rebound when the editor flips
# mode, so widgets made afterwards pick up the new surface straight away.
PALETTES = {
    "dark": {
        "INK": "#101215", "PANEL": "#191C20", "RAISED": "#23272D",
        "BORDER": "#343A42", "ORANGE": "#D9822B", "ORANGE_SOFT": "#F0A85A",
        "TEXT": "#E8EAED", "MUTED": "#9AA1AA", "GREEN": "#4FD1A5",
        "RED": "#FF6B6B", "BLUE": "#6FA8FF",
    },
    "light": {
        "INK": "#FFFFFF", "PANEL": "#F4F4F5", "RAISED": "#FFFFFF",
        "BORDER": "#E4E4E7", "ORANGE": "#B45309", "ORANGE_SOFT": "#D97706",
        "TEXT": "#18181B", "MUTED": "#71717A", "GREEN": "#047857",
        "RED": "#DC2626", "BLUE": "#0369A1",
    },
}
MODE = "light"

def _load(mode: str) -> None:
    global MODE, INK, PANEL, RAISED, BORDER, ORANGE, ORANGE_SOFT, TEXT, MUTED, GREEN, RED, BLUE
    palette = PALETTES[mode]
    MODE = mode
    for name, value in palette.items():
        globals()[name] = value

_load(MODE)

# Semantic text colours. Orange is a warning, never chrome.
WARNING = ORANGE
ERROR = RED
SUCCESS = "#00C853"


def rgba_to_png(pixels: bytes, width: int, height: int) -> bytes:
    stride = width * 4
    scanlines = b"".join(
        b"\x00" + pixels[y * stride : (y + 1) * stride] for y in range(height)
    )

    def chunk(tag: bytes, body: bytes) -> bytes:
        return (
            struct.pack(">I", len(body))
            + tag
            + body
            + struct.pack(">I", zlib.crc32(tag + body) & 0xFFFFFFFF)
        )

    header = struct.pack(">IIBBBBB", width, height, 8, 6, 0, 0, 0)
    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", header)
        + chunk(b"IDAT", zlib.compress(scanlines, 1))
        + chunk(b"IEND", b"")
    )


def _rgb(hex_color: str) -> tuple[int, int, int]:
    value = hex_color.lstrip("#")
    return tuple(int(value[i : i + 2], 16) for i in (0, 2, 4))


def gradient(master: tk.Misc, width: int, height: int, top: str, bottom: str) -> tk.PhotoImage:
    """A vertical wash between two colours, as a Tk image."""
    a, b = _rgb(top), _rgb(bottom)
    rows = []
    for y in range(height):
        t = y / max(height - 1, 1)
        colour = bytes(round(a[i] + (b[i] - a[i]) * t) for i in range(3)) + b"\xff"
        rows.append(colour * width)
    return tk.PhotoImage(master=master, data=rgba_to_png(b"".join(rows), width, height))


def apply(root: tk.Tk, mode: str | None = None) -> None:
    """One call makes every standard widget match the editor."""
    if mode is not None:
        _load(mode)
    try:
        root.tk.call("set", "tk::theme::sun-valley::dark", 1)
    except tk.TclError:
        pass

    style = ttk.Style(root)
    style.theme_use("clam")
    style.configure(".", background=PANEL, foreground=TEXT, bordercolor=BORDER)
    style.configure("TFrame", background=PANEL)
    style.configure("Panel.TFrame", background=RAISED)
    style.configure("Header.TFrame", background=RAISED)
    style.configure("Area.TFrame", background=PANEL)
    style.configure("TLabel", background=PANEL, foreground=TEXT)
    style.configure(
        "Header.TLabel", background=PANEL, foreground=TEXT,
        font=("IBM Plex Sans", 10, "bold"),
    )
    style.configure("Muted.TLabel", background=PANEL, foreground=MUTED)
    style.configure("Small.TLabel", background=PANEL, foreground=MUTED,
                    font=("TkDefaultFont", 9))
    style.configure(
        "TButton", background=RAISED, foreground=TEXT, borderwidth=1,
        lightcolor=RAISED, darkcolor=RAISED, relief="flat",
    )
    style.map(
        "TButton",
        background=[("active", BORDER), ("pressed", BORDER), ("!disabled", RAISED)],
        foreground=[("active", TEXT), ("!disabled", TEXT)],
        lightcolor=[("active", BORDER), ("pressed", BORDER), ("!disabled", RAISED)],
        darkcolor=[("!disabled", RAISED)],
    )
    style.configure("Accent.TButton", background=RAISED, foreground=TEXT,
                    lightcolor=RAISED, darkcolor=RAISED, relief="flat")
    style.map("Accent.TButton", background=[("active", BORDER), ("pressed", BORDER)],
              lightcolor=[("!disabled", RAISED)])
    style.configure("Tab.TButton", background=RAISED, foreground=MUTED,
                    lightcolor=RAISED, darkcolor=RAISED, relief="flat")
    style.map("Tab.TButton", background=[("active", BORDER), ("!disabled", RAISED)])
    style.configure("TEntry", fieldbackground=INK, foreground=TEXT,
                    insertcolor=MUTED, padding=(6, 4))
    style.configure(
        "TCombobox", fieldbackground=INK, foreground=TEXT, arrowcolor=MUTED,
        lightcolor=INK, darkcolor=INK, relief="flat",
    )
    style.map(
        "TCombobox",
        fieldbackground=[("readonly", INK), ("!disabled", INK)],
        lightcolor=[("!disabled", INK)],
        darkcolor=[("!disabled", INK)],
    )
    style.configure(
        "Treeview", background=INK, fieldbackground=INK, foreground=TEXT,
        rowheight=26, borderwidth=0, bordercolor=PANEL,
        font=("TkDefaultFont", 11),
    )
    style.map("Treeview", background=[("selected", BORDER)], foreground=[("selected", TEXT)])
    style.configure("Treeview.Heading", background=RAISED, foreground=MUTED)
    style.configure("TNotebook", background=PANEL, borderwidth=0)
    style.configure(
        "TNotebook.Tab", background=RAISED, foreground=MUTED, padding=(18, 7),
        font=("IBM Plex Sans", 10)
    )
    style.map(
        "TNotebook.Tab",
        background=[("selected", PANEL)],
        foreground=[("selected", TEXT)],
    )
    style.configure("TPanedwindow", background=BORDER)
    style.configure("Vertical.TScrollbar", background=RAISED, troughcolor=INK)
    style.configure("Horizontal.TScrollbar", background=RAISED, troughcolor=INK)
    style.configure("TCheckbutton", background=PANEL, foreground=TEXT)
    style.map("TCheckbutton", foreground=[("active", TEXT)])

    for name in ("TkDefaultFont", "TkTextFont"):
        font = tk.font.nametofont(name)
        font.configure(family="IBM Plex Sans", size=10)
    tk.font.nametofont("TkFixedFont").configure(family="IBM Plex Mono", size=10)

VIEW_W = 800
VIEW_H = 450

GLYPHS = {
    "cube": "◆", "plane": "▱", "sphere": "●", "rectangle": "▭",
    "light": "☀", "model": "◇", "vehicle": "▣", "terrain": "▦",
    "sound": "♪", "video": "▶", "world": "◎", "groundplane": "▤",
    "skyceiling": "⌒", "sky": "◌", "spawnpoint": "✦",
}
ANSI = re.compile(r"\x1b\[[0-9;?]*[a-zA-Z]|\x1b\][^\x07]*\x07|\x1b[=>()]")


def glyph(kind: str) -> str:
    return GLYPHS.get(kind, "•")


def vec(node, field: str) -> tuple[float, float, float]:
    value = getattr(node, field)
    return (value.x, value.y, value.z)


def hex_of(value) -> str:
    try:
        r, g, b = value.x, value.y, value.z
    except AttributeError:
        r, g, b = value
    return "#{:02x}{:02x}{:02x}".format(
        *tuple(max(0, min(255, round(float(v) * 255))) for v in (r, g, b))
    )


def restyle(root: tk.Tk, mode: str) -> None:
    """Swap the palette and repaint every live widget that has a raw colour."""
    old = dict(PALETTES[MODE])
    apply(root, mode)
    new = PALETTES[mode]
    for widget in _walk(root):
        for option in ("background", "foreground", "insertbackground", "troughcolor"):
            try:
                current = widget.cget(option)
            except (tk.TclError, AttributeError):
                continue
            value = str(current)
            for name, previous in old.items():
                if value.lower() == previous.lower():
                    try:
                        widget.configure(**{option: new[name]})
                    except tk.TclError:
                        pass
                    break


def _walk(widget):
    yield widget
    for child in widget.winfo_children():
        yield from _walk(child)


def fit_photo(base: tk.PhotoImage, width: int, height: int) -> tk.PhotoImage:
    """Scale a rendered frame to fill a widget, using Tk's native image ops.

    Integer zoom/subsample is C-level, unlike resampling bytes in Python. A
    centre crop trims the few pixels left over by the rational scale.
    """
    width, height = max(width, 1), max(height, 1)
    zoom = 3
    scaled = base.zoom(zoom)
    sx = max(1, round(scaled.width() / width))
    sy = max(1, round(scaled.height() / height))
    if sx > 1 or sy > 1:
        scaled = scaled.subsample(sx, sy)
    if scaled.width() >= width and scaled.height() >= height:
        x = (scaled.width() - width) // 2
        y = (scaled.height() - height) // 2
        return scaled.copy(from_coords=(x, y, x + width, y + height))
    return scaled
