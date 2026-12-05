"""Enginebay's Qt look: dark Blender/VS Code surfaces, no retro chrome."""

from __future__ import annotations

import struct
import zlib

PALETTES = {
    "dark": {
        "OUTER": "#181A1F",
        "PANEL": "#1E2128",
        "SECTION": "#262A33",
        "INPUT": "#14161B",
        "BORDER": "#2C313C",
        "HOVER": "#3B4252",
        "CODE": "#121418",
        "TEXT": "#E6E9EF",
        "SECONDARY": "#9AA3B2",
        "MUTED": "#636C7B",
        "ACCENT": "#EB7A28",
        "ACCENT_HOVER": "#F58B3B",
        "CODE_ACCENT": "#38BDF8",
        "X": "#E05252",
        "Y": "#52B765",
        "Z": "#4A90E2",
        # Compatibility aliases used by the editor widgets.
        "ORANGE": "#EB7A28", "RED": "#E05252", "SUCCESS": "#52B765",
        "RAISED": "#262A33", "INK": "#121418",
    },
    "light": {
        "OUTER": "#ECECEF",
        "PANEL": "#F7F8FA",
        "SECTION": "#E4E7EC",
        "INPUT": "#FFFFFF",
        "BORDER": "#D0D5DD",
        "HOVER": "#B8C0CC",
        "CODE": "#121418",
        "TEXT": "#18181B",
        "SECONDARY": "#667085",
        "MUTED": "#98A2B3",
        "ACCENT": "#B45309",
        "ACCENT_HOVER": "#D97706",
        "CODE_ACCENT": "#0369A1",
        "X": "#C0392B",
        "Y": "#2E7D32",
        "Z": "#1F5FA8",
        "ORANGE": "#B45309", "RED": "#DC2626", "SUCCESS": "#2E7D32",
        "RAISED": "#E4E7EC", "INK": "#FFFFFF",
    },
}
MODE = "dark"


def palette(mode: str | None = None) -> dict[str, str]:
    return PALETTES[mode or MODE]


def rgba_to_png(pixels: bytes, width: int, height: int) -> bytes:
    """Small public PNG helper, kept for scripts and tests."""
    stride = width * 4
    scanlines = b"".join(
        b"\x00" + pixels[y * stride : (y + 1) * stride] for y in range(height)
    )

    def chunk(tag: bytes, body: bytes) -> bytes:
        return (
            struct.pack(">I", len(body)) + tag + body
            + struct.pack(">I", zlib.crc32(tag + body) & 0xFFFFFFFF)
        )

    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 6, 0, 0, 0))
        + chunk(b"IDAT", zlib.compress(scanlines, 1))
        + chunk(b"IEND", b"")
    )


def stylesheet(mode: str) -> str:
    p = PALETTES[mode]
    return f"""
    QWidget {{
        background: {p['PANEL']};
        color: {p['TEXT']};
        font-family: "IBM Plex Sans", "Segoe UI", sans-serif;
        font-size: 12px;
    }}
    QMainWindow, QDialog {{ background: {p['OUTER']}; }}
    QSplitter::handle {{ background: {p['BORDER']}; width: 1px; height: 1px; }}

    QMenuBar {{
        background: qlineargradient(x1:0, y1:0, x2:0, y2:1,
            stop:0 {p['SECTION']}, stop:1 {p['PANEL']});
        color: {p['TEXT']};
        border-bottom: 1px solid {p['BORDER']};
        padding: 0px 4px;
    }}
    QMenuBar::item {{ padding: 6px 12px; background: transparent; }}
    QMenuBar::item:selected {{ background: {p['SECTION']}; }}
    QMenu {{
        background: {p['PANEL']};
        color: {p['TEXT']};
        border: 1px solid {p['BORDER']};
    }}
    QMenu::item {{ padding: 6px 20px; }}
    QMenu::item:selected {{ background: {p['SECTION']}; }}

    QToolButton, QPushButton {{
        background: {p['PANEL']};
        color: {p['TEXT']};
        border: 1px solid {p['BORDER']};
        border-top-color: {p['HOVER']};
        border-bottom-color: {p['INPUT']};
        border-radius: 2px;
        padding: 4px 10px;
    }}
    QToolButton:hover, QPushButton:hover {{ background: {p['SECTION']}; }}
    QToolButton:checked, QPushButton:checked {{ background: {p['SECTION']}; }}

    QToolButton#modeTab {{
        border: none;
        border-bottom: 2px solid transparent;
        padding: 5px 16px;
        background: transparent;
        color: {p['SECONDARY']};
    }}
    QToolButton#modeTab:checked {{
        background: transparent;
        color: {p['TEXT']};
        border-bottom-color: {p['ACCENT']};
    }}
    QPushButton#themeToggle {{ border: none; background: transparent; }}

    QTreeWidget, QListWidget {{
        background: {p['INPUT']};
        color: {p['TEXT']};
        border: none;
        padding: 2px 0px;
    }}
    QTreeWidget::item {{ height: 24px; padding-left: 3px; }}
    QTreeWidget::item:hover {{ background: {p['SECTION']}; }}
    QTreeWidget::item:selected {{ background: {p['HOVER']}; color: {p['TEXT']}; }}

    QLineEdit, QComboBox {{
        background: {p['INPUT']};
        color: {p['TEXT']};
        border: 1px solid {p['BORDER']};
        border-top-color: {p['INPUT']};
        border-bottom-color: {p['HOVER']};
        border-radius: 2px;
        padding: 3px 6px;
        min-height: 24px;
    }}
    QLineEdit:hover, QComboBox:hover {{ border-color: {p['HOVER']}; }}
    QLineEdit:focus, QComboBox:focus {{ border-color: {p['HOVER']}; outline: none; }}
    QLineEdit#numericEntry {{ font-family: "IBM Plex Mono", "Cascadia Mono", monospace; }}

    QFrame#panel, QWidget#propertiesRow, QWidget#rightWindow {{
        background: {p['PANEL']};
        border-top: 1px solid {p['HOVER']};
        border-bottom: 1px solid {p['INPUT']};
    }}
    QPushButton#panelHeader {{
        background: {p['SECTION']};
        color: {p['TEXT']};
        border: none;
        padding: 5px 8px;
        font-size: 11px;
        font-weight: 700;
        letter-spacing: 1px;
        text-align: left;
    }}
    QLabel#sectionTitle {{
        color: {p['TEXT']};
        font-size: 11px;
        font-weight: 700;
        letter-spacing: 1px;
    }}
    QLabel#secondary {{ color: {p['SECONDARY']}; }}
    QLabel#axisX {{ color: {p['X']}; font-weight: 700; }}
    QLabel#axisY {{ color: {p['Y']}; font-weight: 700; }}
    QLabel#axisZ {{ color: {p['Z']}; font-weight: 700; }}
    QFrame#sectionLine {{ color: {p['BORDER']}; background: {p['BORDER']}; max-height: 1px; }}
    QLabel#muted {{ color: {p['MUTED']}; }}
    QLabel#unit {{ color: {p['MUTED']}; font-family: "IBM Plex Mono", "Cascadia Mono", monospace; }}
    QToolButton#propertiesTab {{
        border: none;
        border-left: 3px solid transparent;
        background: {p['PANEL']};
        color: {p['SECONDARY']};
        width: 30px;
    }}
    QToolButton#propertiesTab:checked {{
        background: {p['SECTION']};
        color: {p['TEXT']};
        border-left-color: {p['ACCENT']};
    }}

    QTabWidget::pane {{ background: {p['CODE']}; border: 1px solid {p['BORDER']}; }}
    QTabBar::tab {{
        background: {p['PANEL']};
        color: {p['SECONDARY']};
        border: none;
        border-bottom: 2px solid transparent;
        padding: 6px 16px;
        font-size: 12px;
    }}
    QTabBar::tab:selected {{
        background: {p['CODE']};
        color: {p['TEXT']};
        border-bottom-color: {p['CODE_ACCENT']};
    }}
    QTabWidget#dock QTabBar::tab:selected {{ border-bottom-color: {p['CODE_ACCENT']}; }}

    QPlainTextEdit, QTextEdit {{
        background: {p['CODE']};
        color: {p['TEXT']};
        border: none;
        font-family: "IBM Plex Mono", "Cascadia Mono", monospace;
        font-size: 12px;
        selection-background-color: {p['HOVER']};
    }}
    QPlainTextEdit#output {{ background: {p['INPUT']}; color: {p['TEXT']}; }}

    QWidget#viewport {{
        background: {p['CODE']};
        border: 1px solid {p['BORDER']};
        border-top-color: rgba(235, 122, 40, 90);
        border-left-color: rgba(235, 122, 40, 55);
    }}
    QWidget#viewport[kbFocus="true"] {{
        border: 1px solid {p['ACCENT']};
    }}
    QWidget#scenePanel[kbFocus="true"], QWidget#properties[kbFocus="true"] {{
        border: 1px solid {p['ACCENT']};
    }}
    QPlainTextEdit#terminal[kbFocus="true"], QWidget#codePanel[kbFocus="true"] {{
        border: 1px solid {p['CODE_ACCENT']};
    }}

    QLabel#viewPill {{
        background: rgba(20, 22, 27, 200);
        color: {p['TEXT']};
        border: 1px solid {p['BORDER']};
        padding: 3px 8px;
        font-size: 11px;
    }}
    QLabel#shortcutCaption {{
        color: {p['SECONDARY']};
        background: rgba(20, 22, 27, 170);
        padding: 2px 6px;
        font-size: 11px;
    }}
    QLabel#cameraReadout {{
        color: {p['SECONDARY']};
        background: rgba(20, 22, 27, 170);
        padding: 2px 6px;
        font-family: "IBM Plex Mono", "Cascadia Mono", monospace;
        font-size: 11px;
    }}
    QStatusBar {{ background: {p['PANEL']}; color: {p['SECONDARY']}; border-top: 1px solid {p['BORDER']}; }}
    """
