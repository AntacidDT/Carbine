"""Enginebay'N3 visual tokens, QSS and SVG icons.

A calmer dark shell: charcoal greys, one warm orange and its lighter tint,
wide breathing room and hairline separators. Blender supplies the panel
rhythm, VS Code the code surface, KDE the quiet shell.
"""

from __future__ import annotations

import re
from functools import lru_cache
from pathlib import Path

from PySide6 import QtCore, QtGui, QtSvg, QtWidgets

PALETTE = {
    # shell greys
    "outer": "#1C1E22",
    "panel": "#24272C",
    "section": "#2E3238",
    "input": "#1A1D21",
    "border": "#393E46",
    "hover": "#464C56",
    "selection": "#4A3A2E",
    # code
    "code": "#16181C",
    "gutter": "#1E2126",
    # text
    "text": "#EDEFF2",
    "secondary": "#AAB1BB",
    "muted": "#78808B",
    # warm accents
    "orange": "#E8823A",
    "orange_light": "#F6B27A",
    "accent": "#E8823A",
    "accent_hover": "#F6B27A",
    "code_accent": "#F6B27A",
    "warning": "#F6B27A",
    "success": "#8FBE94",
    "error": "#D97A72",
    # axes
    "x": "#D97A72",
    "y": "#8FBE94",
    "z": "#E8823A",
    # syntax (warm greys + soft orange, no neon)
    "keyword": "#F6B27A",
    "string": "#C9A38B",
    "number": "#A9C0A8",
    "comment": "#7E8A82",
    "function": "#DED6C4",
    "type": "#B9C7CE",
    "builtin": "#E2C0A5",
}

ICON_DIR = Path(__file__).resolve().parent / "icons"
SANS = '"IBM Plex Sans", "Inter", "Segoe UI", sans-serif'
MONO = '"IBM Plex Mono", "JetBrains Mono", "DejaVu Sans Mono", monospace'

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

    QMenuBar {{
        background: {p['panel']}; color: {p['text']};
        border-bottom: 1px solid {p['border']};
    }}
    QMenuBar::item {{ padding: 7px 14px; background: transparent; }}
    QMenuBar::item:selected {{ background: {p['section']}; }}
    QMenu {{
        background: {p['panel']}; color: {p['text']};
        border: 1px solid {p['border']}; padding: 6px;
    }}
    QMenu::item {{ padding: 7px 26px 7px 14px; }}
    QMenu::item:selected {{ background: {p['section']}; }}
    QMenu::separator {{ height: 1px; background: {p['border']}; margin: 5px 10px; }}

    QToolButton, QPushButton {{
        background: transparent; color: {p['text']};
        border: 1px solid transparent; border-radius: 3px; padding: 5px 11px;
    }}
    QToolButton:hover, QPushButton:hover {{
        background: {p['section']}; border-color: {p['border']};
    }}
    QToolButton:pressed, QPushButton:pressed {{ background: {p['hover']}; }}
    QToolButton:checked, QPushButton:checked {{ background: {p['section']}; }}

    QToolButton#workspace {{
        border: none; border-bottom: 2px solid transparent;
        padding: 6px 18px; color: {p['muted']}; background: transparent;
    }}
    QToolButton#workspace:checked {{
        color: {p['text']}; border-bottom-color: {p['orange']};
    }}
    QToolButton#panelTab {{
        border: none; border-bottom: 2px solid transparent;
        background: transparent; min-width: 38px; height: 30px;
    }}
    QToolButton#panelTab:checked {{
        border-bottom-color: {p['orange_light']}; background: transparent;
    }}
    QToolButton#iconButton {{ padding: 4px; border: none; }}

    QTreeWidget, QListWidget {{
        background: {p['input']}; color: {p['text']}; border: none;
        padding: 3px 0;
    }}
    QTreeWidget::item {{ height: 26px; }}
    QTreeWidget::item:hover {{ background: {p['section']}; }}
    QTreeWidget::item:selected {{ background: {p['selection']}; }}

    QLineEdit, QComboBox, QSpinBox, QDoubleSpinBox {{
        background: {p['input']}; color: {p['text']};
        border: 1px solid {p['border']}; border-radius: 3px;
        padding: 4px 8px; min-height: 26px;
    }}
    QLineEdit:focus, QComboBox:focus {{ border-color: {p['orange']}; }}
    QLineEdit#number {{ font-family: {MONO}; }}

    QLabel#eyebrow {{
        color: {p['secondary']}; font-size: 11px; font-weight: 700;
        letter-spacing: 1px;
    }}
    QPushButton#eyebrow {{
        background: transparent; border: none; color: {p['secondary']};
        font-size: 11px; font-weight: 700; letter-spacing: 1px;
        text-align: left; padding: 6px 0 8px 0;
    }}
    QPushButton#eyebrow:hover {{ background: transparent; }}
    QLabel#secondary {{ color: {p['secondary']}; }}
    QLabel#muted {{ color: {p['muted']}; }}
    QFrame#rule {{ color: {p['border']}; background: {p['border']};
                   max-height: 1px; }}
    QWidget#panel {{ background: {p['panel']}; }}

    QTabWidget::pane {{ background: {p['code']}; border: 1px solid {p['border']}; }}
    QTabBar::tab {{
        background: {p['panel']}; color: {p['muted']};
        border: none; border-bottom: 2px solid transparent; padding: 7px 16px;
    }}
    QTabBar::tab:selected {{
        background: {p['code']}; color: {p['text']};
        border-bottom-color: {p['orange_light']};
    }}

    QPlainTextEdit, QTextEdit {{
        background: {p['code']}; color: {p['text']}; border: none;
        font-family: {MONO}; font-size: 12px;
        selection-background-color: {p['selection']};
    }}
    QWidget#codeTabs {{ background: {p['input']}; }}
    QWidget#codeStatus {{ background: {p['section']}; color: {p['secondary']};
                          border-top: 1px solid {p['border']}; font-family: {MONO};
                          font-size: 11px; }}

    QWidget#viewport {{ background: {p['code']}; border: none; }}
    QWidget[activePane="true"] {{
        border: 1px solid {p['orange']}; border-radius: 2px;
    }}

    QLabel#pill, QLabel#readout, QLabel#caption {{
        background: rgba(20,22,27,190); color: {p['secondary']};
        border: 1px solid {p['border']}; padding: 2px 6px; font-size: 11px;
    }}
    QScrollBar:vertical {{ background: {p['input']}; width: 9px; }}
    QScrollBar::handle:vertical {{ background: {p['hover']}; min-height: 24px; }}
    QScrollBar:horizontal {{ background: {p['input']}; height: 9px; }}
    QScrollBar::handle:horizontal {{ background: {p['hover']}; min-width: 24px; }}
    QScrollBar::add-line, QScrollBar::sub-line {{ height: 0; width: 0; }}

    QStatusBar {{ background: {p['panel']}; color: {p['secondary']};
                  border-top: 1px solid {p['border']}; }}
    QToolTip {{ background: {p['section']}; color: {p['text']};
                border: 1px solid {p['border']}; padding: 4px 7px; }}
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


def centre_on_parent(dialog: QtWidgets.QDialog) -> None:
    """Keep child windows inside the editor instead of the outer desktop."""
    parent = dialog.parentWidget()
    if parent is not None and parent.isVisible():
        centre = parent.frameGeometry().center()
        frame = dialog.frameGeometry()
        frame.moveCenter(centre)
        dialog.move(frame.topLeft())


def exec_menu(menu: QtWidgets.QMenu, point: QtCore.QPoint, parent) -> None:
    """Show a context menu from the context-menu slot, after the mouse event."""
    parent._enginebay_menu = menu
    menu.exec(point)
