"""Enginebay'N3 visual tokens, QSS and SVG icon loader.

One source of truth for the look: a dark KDE shell, Blender's panel rhythm and
a VS Code code surface.  Neutral SVG strokes are re-tinted to the theme
foreground; accent colours in the icon pack are preserved.
"""

from __future__ import annotations

import re
from functools import lru_cache
from pathlib import Path

from PySide6 import QtCore, QtGui, QtSvg

PALETTE = {
    # shell
    "outer": "#181A1F",
    "panel": "#1E2128",
    "section": "#262A33",
    "input": "#14161B",
    "border": "#2C313C",
    "hover": "#3B4252",
    "selection": "#354564",
    # code surface
    "code": "#121418",
    "gutter": "#1A1D23",
    # text
    "text": "#E6E9EF",
    "secondary": "#9AA3B2",
    "muted": "#636C7B",
    # accents
    "accent": "#EB7A28",
    "accent_hover": "#F58B3B",
    "code_accent": "#38BDF8",
    "warning": "#EB7A28",
    "success": "#52B765",
    "error": "#E05252",
    # axes
    "x": "#E05252",
    "y": "#52B765",
    "z": "#4A90E2",
    # syntax (VS Code Dark+ family, tuned to the shell)
    "keyword": "#C586C0",
    "string": "#CE9178",
    "number": "#B5CEA8",
    "comment": "#6A9955",
    "function": "#DCDCAA",
    "type": "#4EC9B0",
    "builtin": "#569CD6",
}

ICON_DIR = Path(__file__).resolve().parent / "icons"
SANS = '"IBM Plex Sans", "Inter", "Segoe UI", sans-serif'
MONO = '"IBM Plex Mono", "JetBrains Mono", "DejaVu Sans Mono", monospace'

# Both shipped icon generations: the original 64px pack and the N3 24px pack.
_NEUTRALS = ("#34404B", "#34404b", "#C9D0D8", "#c9d0d8")


def css() -> str:
    p = PALETTE
    return f"""
    QWidget {{
        background: {p['panel']}; color: {p['text']};
        font-family: {SANS}; font-size: 12px;
    }}
    QMainWindow, QDialog {{ background: {p['outer']}; }}
    QSplitter::handle {{ background: {p['border']}; width: 1px; height: 1px; }}
    QSplitter::handle:hover {{ background: {p['accent']}; }}

    QMenuBar {{ background: {p['panel']}; color: {p['text']};
                border-bottom: 1px solid {p['border']}; }}
    QMenuBar::item {{ padding: 6px 12px; background: transparent; }}
    QMenuBar::item:selected {{ background: {p['section']}; }}
    QMenu {{ background: {p['panel']}; color: {p['text']};
             border: 1px solid {p['border']}; padding: 4px; }}
    QMenu::item {{ padding: 6px 24px 6px 12px; }}
    QMenu::item:selected {{ background: {p['selection']}; }}
    QMenu::separator {{ height: 1px; background: {p['border']}; margin: 4px 8px; }}

    QToolButton, QPushButton {{
        background: transparent; color: {p['text']};
        border: 1px solid transparent; border-radius: 2px; padding: 4px 9px;
    }}
    QToolButton:hover, QPushButton:hover {{
        background: {p['section']}; border-color: {p['border']};
    }}
    QToolButton:pressed, QPushButton:pressed {{ background: {p['border']}; }}
    QToolButton:checked, QPushButton:checked {{ background: {p['section']}; }}

    QToolButton#workspace {{
        border: none; border-bottom: 2px solid transparent;
        padding: 5px 16px; color: {p['secondary']}; background: transparent;
    }}
    QToolButton#workspace:checked {{
        color: {p['text']}; border-bottom-color: {p['accent']};
    }}
    QToolButton#panelTab {{
        border: none; border-left: 3px solid transparent;
        background: transparent; width: 34px;
    }}
    QToolButton#panelTab:checked {{
        background: {p['section']}; border-left-color: {p['accent']};
    }}
    QToolButton#iconButton {{ padding: 3px; border: none; }}
    QToolButton#iconButton:checked {{ background: {p['selection']}; }}

    QTreeWidget, QListWidget {{
        background: {p['input']}; color: {p['text']}; border: none;
        padding: 2px 0; outline: none;
    }}
    QTreeWidget::item {{ height: 24px; }}
    QTreeWidget::item:hover {{ background: {p['section']}; }}
    QTreeWidget::item:selected {{ background: {p['selection']}; }}
    QTreeWidget::branch {{ background: {p['input']}; }}
    QListWidget::item {{ padding: 3px 6px; }}
    QListWidget::item:selected {{ background: {p['selection']}; }}

    QLineEdit, QComboBox, QSpinBox, QDoubleSpinBox {{
        background: {p['input']}; color: {p['text']};
        border: 1px solid {p['border']};
        border-top-color: {p['input']}; border-bottom-color: {p['hover']};
        border-radius: 2px; padding: 3px 6px; min-height: 24px;
    }}
    QLineEdit:focus, QComboBox:focus {{ border-color: {p['code_accent']}; }}
    QLineEdit#number {{ font-family: {MONO}; }}

    QLabel#eyebrow {{ color: {p['text']}; font-size: 11px; font-weight: 700;
                      letter-spacing: 1px; }}
    QPushButton#eyebrow {{
        background: transparent; border: none; color: {p['text']};
        font-size: 11px; font-weight: 700; letter-spacing: 1px;
        text-align: left; padding: 2px 0 6px 0;
    }}
    QPushButton#eyebrow:hover {{ background: transparent; }}
    QLabel#secondary {{ color: {p['secondary']}; }}
    QLabel#muted {{ color: {p['muted']}; }}
    QLabel#axisX {{ color: {p['x']}; font-weight: 700; }}
    QLabel#axisY {{ color: {p['y']}; font-weight: 700; }}
    QLabel#axisZ {{ color: {p['z']}; font-weight: 700; }}
    QFrame#rule {{ color: {p['border']}; background: {p['border']};
                   max-height: 1px; }}
    QWidget#panel {{ background: {p['panel']}; }}

    QTabWidget::pane {{ background: {p['code']}; border: 1px solid {p['border']}; }}
    QTabBar::tab {{
        background: {p['panel']}; color: {p['secondary']};
        border: none; border-bottom: 2px solid transparent; padding: 6px 16px;
    }}
    QTabBar::tab:selected {{
        background: {p['code']}; color: {p['text']};
        border-bottom-color: {p['code_accent']};
    }}
    QDockWidget::title {{ background: {p['section']}; padding: 4px 8px; }}

    QPlainTextEdit, QTextEdit {{
        background: {p['code']}; color: {p['text']}; border: none;
        font-family: {MONO}; font-size: 12px;
        selection-background-color: {p['selection']};
    }}
    QPlainTextEdit#code {{ padding: 0; }}
    QWidget#codeTabs {{ background: {p['input']}; }}
    QWidget#codeStatus {{ background: {p['section']}; color: {p['secondary']};
                          border-top: 1px solid {p['border']}; font-family: {MONO};
                          font-size: 11px; }}
    QLineEdit#find {{ font-family: {MONO}; max-height: 24px; }}

    QWidget#viewport {{
        background: {p['code']}; border: 1px solid {p['border']};
        border-top-color: rgba(235,122,40,90);
        border-left-color: rgba(235,122,40,55);
    }}
    QWidget#viewport[kbFocus="true"] {{ border: 1px solid {p['accent']}; }}
    QWidget#scene[kbFocus="true"] {{ border: 1px solid {p['accent']}; }}
    QWidget#properties[kbFocus="true"] {{ border: 1px solid {p['accent']}; }}
    QWidget#terminal[kbFocus="true"] {{ border: 1px solid {p['code_accent']}; }}
    QWidget#codeArea[kbFocus="true"] {{ border: 1px solid {p['code_accent']}; }}

    QLabel#pill, QLabel#readout, QLabel#caption {{
        background: rgba(20,22,27,210); color: {p['secondary']};
        border: 1px solid {p['border']}; padding: 2px 6px; font-size: 11px;
    }}
    QScrollBar:vertical {{ background: {p['input']}; width: 10px; margin: 0; }}
    QScrollBar::handle:vertical {{ background: {p['hover']}; min-height: 24px; }}
    QScrollBar:horizontal {{ background: {p['input']}; height: 10px; }}
    QScrollBar::handle:horizontal {{ background: {p['hover']}; min-width: 24px; }}
    QScrollBar::add-line, QScrollBar::sub-line {{ height: 0; width: 0; }}

    QStatusBar {{ background: {p['panel']}; color: {p['secondary']};
                  border-top: 1px solid {p['border']}; }}
    QStatusBar QLabel {{ padding: 0 6px; }}
    QToolTip {{ background: {p['section']}; color: {p['text']};
                border: 1px solid {p['border']}; padding: 3px 6px; }}
    """


@lru_cache(maxsize=256)
def icon(name: str, size: int = 20) -> QtGui.QIcon:
    """Load an icon from the Carbine SVG pack, re-tinted for the dark shell."""
    path = ICON_DIR / f"{name}.svg"
    if not path.is_file():
        path = ICON_DIR / "file.svg"
    svg = path.read_text(encoding="utf-8")
    for old in _NEUTRALS:
        svg = svg.replace(old, PALETTE["text"])
    renderer = QtSvg.QSvgRenderer(QtCore.QByteArray(svg.encode("utf-8")))
    pixmap = QtGui.QPixmap(size, size)
    pixmap.fill(QtCore.Qt.GlobalColor.transparent)
    painter = QtGui.QPainter(pixmap)
    renderer.render(painter)
    painter.end()
    return QtGui.QIcon(pixmap)


def axis_color(axis: str) -> QtGui.QColor:
    return QtGui.QColor(PALETTE[axis.lower()])


def hex_color(value) -> str:
    try:
        r, g, b = value.x, value.y, value.z
    except AttributeError:
        r, g, b = value
    return "#{:02x}{:02x}{:02x}".format(
        *tuple(max(0, min(255, round(float(v) * 255))) for v in (r, g, b))
    )
