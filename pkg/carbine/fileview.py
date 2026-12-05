"""A real folder viewer for Enginebay's Scene.

Carbine projects are ordinary folders, so the Scene panel shows the filesystem,
not an invented tree. Symbols are drawn locally; no icon theme is required.
"""

from __future__ import annotations

import os
import re
from pathlib import Path

from PySide6 import QtCore, QtGui, QtSvg, QtWidgets

from .qt_theme import MODE, palette

Qt = QtCore.Qt
ICON_DIR = Path(__file__).resolve().parent / "icons"


def load_icon(name: str, size: int = 22) -> QtGui.QIcon | None:
    path = ICON_DIR / f"{name}.svg"
    if not path.is_file():
        return None
    svg = path.read_text(encoding="utf-8")
    # The pack was drawn for light surfaces: its charcoal outline disappears on
    # Enginebay's dark shell. Retint only that neutral stroke, keeping accents.
    stroke = palette(MODE)["TEXT"] if MODE == "dark" else "#34404B"
    svg = svg.replace("#34404B", stroke).replace("#34404b", stroke)
    renderer = QtSvg.QSvgRenderer(QtCore.QByteArray(svg.encode("utf-8")))
    if not renderer.isValid():
        return None
    pixmap = QtGui.QPixmap(size, size)
    pixmap.fill(QtCore.Qt.GlobalColor.transparent)
    painter = QtGui.QPainter(pixmap)
    renderer.render(painter)
    painter.end()
    return QtGui.QIcon(pixmap)


def object_kind(folder: Path) -> str | None:
    """The `kind` written in a saved object's `object.ron`, if it is one."""
    doc = folder / "object.ron"
    if not doc.is_file():
        return None
    try:
        text = doc.read_text(encoding="utf-8")
    except OSError:
        return None
    match = re.search(r'kind:\s*"([^"]+)"', text)
    return match.group(1) if match else None


def object_meta(path: Path) -> tuple[str, str]:
    """Name and kind from a saved object's `object.ron`."""
    try:
        text = path.read_text(encoding="utf-8")
    except OSError:
        return path.parent.name, "cube"
    name = re.search(r'name:\s*"([^"]+)"', text)
    kind = re.search(r'kind:\s*"([^"]+)"', text)
    return (
        name.group(1) if name else path.parent.name,
        kind.group(1) if kind else "cube",
    )


def symbol_for(path: str) -> str:
    item = Path(path)
    suffix = item.suffix.lower()
    if item.is_dir():
        kind = object_kind(item)
        if kind is not None:
            return {
                "video": "video", "sound": "sound",
                "image": "frame", "picture": "frame",
            }.get(kind, "cube")
        # A real container folder, not a saved object.
        return "folder"
    return {
        ".glb": "cube", ".ktx2": "frame", ".png": "frame", ".jpg": "frame",
        ".jpeg": "frame", ".webp": "frame", ".mp4": "video",
        ".wav": "sound", ".mp3": "sound", ".py": "py",
        ".txt": "txt", ".md": "md", ".ron": "ron",
    }.get(suffix, "file")


def symbol_colour(kind: str, base: QtGui.QColor) -> QtGui.QColor:
    if kind in ("py", "txt", "ron"):
        return QtGui.QColor("#E5C07B")
    if kind == "md":
        return QtGui.QColor("#61AFEF")
    if kind == "sound":
        return QtGui.QColor("#A78BFA")
    if kind == "video":
        return QtGui.QColor("#F472B6")
    return QtGui.QColor(base)


def draw_symbol(
    painter: QtGui.QPainter,
    rect: QtCore.QRectF,
    kind: str,
    colour: QtGui.QColor,
) -> None:
    """Small, crisp, modern glyphs for the Scene tree and Add menu."""
    painter.save()
    painter.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing)
    colour = symbol_colour(kind, colour)
    line = QtGui.QPen(colour, 1.15)
    line.setCapStyle(QtCore.Qt.PenCapStyle.RoundCap)
    line.setJoinStyle(QtCore.Qt.PenJoinStyle.RoundJoin)
    painter.setPen(line)
    solid = QtGui.QColor(colour)
    solid.setAlpha(58)
    pale = QtGui.QColor(colour)
    pale.setAlpha(28)
    box = rect.adjusted(2, 2, -2, -2)
    c = box.center()

    if kind == "cube":
        top = [
            QtCore.QPointF(c.x(), box.top() + 1),
            QtCore.QPointF(box.right(), box.top() + 4),
            QtCore.QPointF(c.x(), box.top() + 8),
            QtCore.QPointF(box.left(), box.top() + 4),
        ]
        left = [
            QtCore.QPointF(box.left(), box.top() + 4),
            QtCore.QPointF(c.x(), box.top() + 8),
            QtCore.QPointF(c.x(), box.bottom()),
            QtCore.QPointF(box.left(), box.bottom() - 4),
        ]
        right = [
            QtCore.QPointF(c.x(), box.top() + 8),
            QtCore.QPointF(box.right(), box.top() + 4),
            QtCore.QPointF(box.right(), box.bottom() - 4),
            QtCore.QPointF(c.x(), box.bottom()),
        ]
        painter.setBrush(pale)
        painter.drawPolygon(left)
        painter.setBrush(solid)
        painter.drawPolygon(right)
        painter.setBrush(QtCore.Qt.BrushStyle.NoBrush)
        painter.drawPolygon(top)
        painter.drawLine(c.x(), box.top() + 8, c.x(), box.bottom())
        painter.drawLine(box.left(), box.top() + 4, c.x(), box.top() + 8)
        painter.drawLine(c.x(), box.top() + 8, box.right(), box.top() + 4)

    elif kind == "video":
        painter.setBrush(pale)
        painter.drawRoundedRect(box, 3, 3)
        painter.setBrush(colour)
        painter.setPen(QtCore.Qt.PenStyle.NoPen)
        painter.drawPolygon([
            QtCore.QPointF(c.x() - 2, c.y() - 4),
            QtCore.QPointF(c.x() + 5, c.y()),
            QtCore.QPointF(c.x() - 2, c.y() + 4),
        ])

    elif kind == "frame":
        painter.setBrush(pale)
        painter.drawRect(box)
        painter.setPen(line)
        painter.drawEllipse(box.left() + 3, box.top() + 3, 3, 3)
        painter.setBrush(solid)
        painter.drawPolygon([
            QtCore.QPointF(box.left() + 1, box.bottom() - 1),
            QtCore.QPointF(c.x() + 1, c.y() + 1),
            QtCore.QPointF(box.right() - 1, box.bottom() - 1),
        ])
        painter.setBrush(QtCore.Qt.BrushStyle.NoBrush)

    elif kind == "sound":
        painter.setBrush(solid)
        painter.drawPolygon([
            QtCore.QPointF(box.left() + 1, c.y() - 3),
            QtCore.QPointF(box.left() + 5, c.y() - 3),
            QtCore.QPointF(c.x() + 1, box.top() + 3),
            QtCore.QPointF(c.x() + 1, box.bottom() - 3),
            QtCore.QPointF(box.left() + 5, c.y() + 3),
            QtCore.QPointF(box.left() + 1, c.y() + 3),
        ])
        painter.setBrush(QtCore.Qt.BrushStyle.NoBrush)
        painter.drawArc(
            QtCore.QRectF(c.x() + 1, c.y() - 5, 8, 10), -60 * 16, 120 * 16
        )
        painter.drawArc(
            QtCore.QRectF(c.x() + 1, c.y() - 8, 12, 16), -55 * 16, 110 * 16
        )

    elif kind in ("py", "txt", "md", "ron"):
        fold = 6
        page = QtCore.QRectF(box.left() + 1, box.top() + 1, box.width() - 2, box.height() - 2)
        painter.setBrush(pale)
        painter.drawPolygon([
            page.topLeft(),
            QtCore.QPointF(page.right() - fold, page.top()),
            page.topRight(),
            QtCore.QPointF(page.right(), page.top() + fold),
            page.bottomRight(),
            page.bottomLeft(),
        ])
        painter.setBrush(QtCore.Qt.BrushStyle.NoBrush)
        painter.drawLine(page.right() - fold, page.top(), page.right() - fold, page.top() + fold)
        painter.drawLine(page.right() - fold, page.top() + fold, page.right(), page.top() + fold)
        font = painter.font()
        font.setBold(True)
        font.setPointSize(7)
        painter.setFont(font)
        painter.drawText(
            QtCore.QRectF(page.left() + 2, page.top() + fold + 1, page.width() - 4, page.height() - fold - 2),
            QtCore.Qt.AlignmentFlag.AlignCenter,
            f".{kind}",
        )

    elif kind == "folder":
        painter.setBrush(solid)
        path = QtGui.QPainterPath()
        path.moveTo(box.left(), box.top() + 3)
        path.lineTo(box.left() + 7, box.top() + 3)
        path.lineTo(box.left() + 9, box.top() + 6)
        path.lineTo(box.right(), box.top() + 6)
        path.lineTo(box.right(), box.bottom())
        path.lineTo(box.left(), box.bottom())
        path.closeSubpath()
        painter.drawPath(path)
        painter.setBrush(QtCore.Qt.BrushStyle.NoBrush)

    else:
        painter.setBrush(pale)
        painter.drawRect(box)
        painter.setBrush(QtCore.Qt.BrushStyle.NoBrush)
        painter.drawLine(box.left() + 3, box.top() + 5, box.right() - 3, box.top() + 5)
        painter.drawLine(box.left() + 3, c.y(), box.right() - 6, c.y())
        painter.drawLine(box.left() + 3, box.bottom() - 5, box.right() - 4, box.bottom() - 5)

    painter.restore()


class SymbolDelegate(QtWidgets.QStyledItemDelegate):
    def __init__(self, root: Path) -> None:
        super().__init__()
        self.root = root

    def paint(self, painter, option, index) -> None:
        path = Path(index.model().filePath(index)) if hasattr(index.model(), "filePath") else self.root
        kind = symbol_for(str(path))
        colour = QtGui.QColor(option.palette.color(QtGui.QPalette.ColorRole.Text))
        pixmap = symbol_icon(kind, colour=colour.name(), size=20).pixmap(20, 20)
        original = QtCore.QRect(option.rect)
        option.rect.adjust(26, 0, 0, 0)
        super().paint(painter, option, index)
        option.rect = original
        painter.drawPixmap(
            original.left() + 2,
            original.top() + (original.height() - 20) // 2,
            pixmap,
        )

    def sizeHint(self, option, index) -> QtCore.QSize:
        size = super().sizeHint(option, index)
        size.setWidth(max(size.width(), 180))
        size.setHeight(max(size.height(), 24))
        return size


class SceneView(QtWidgets.QWidget):
    """A flat, realistic view of a project: objects and files, no World folder."""

    def __init__(self, root: str | os.PathLike[str], on_pick) -> None:
        super().__init__()
        self.root = Path(root)
        self.on_pick = on_pick
        self.filter = QtWidgets.QLineEdit()
        self.filter.setPlaceholderText("Filter")
        self.filter.textChanged.connect(self.refresh)
        self.tree = QtWidgets.QTreeWidget()
        self.tree.setHeaderHidden(True)
        self.tree.setAlternatingRowColors(False)
        self.tree.itemClicked.connect(self.clicked)
        self.tree.itemDoubleClicked.connect(self.double_clicked)
        self.tree.setIndentation(8)
        top = QtWidgets.QHBoxLayout()
        top.addWidget(self.filter)
        layout = QtWidgets.QVBoxLayout(self)
        layout.setContentsMargins(4, 4, 4, 4)
        layout.addLayout(top)
        layout.addWidget(self.tree)
        self.refresh()

    def set_root(self, root: str | os.PathLike[str]) -> None:
        self.root = Path(root)
        self.refresh()

    def refresh(self) -> None:
        self.tree.clear()
        needle = self.filter.text().lower().strip()
        object_dirs = set()
        for doc in sorted(self.root.rglob("object.ron")):
            object_dirs.add(doc.parent)
            name, kind = object_meta(doc)
            if kind == "world":
                continue  # the world itself is the scene, not a folder to open
            if needle and needle not in name.lower() and needle not in kind.lower():
                continue
            icon = symbol_icon({
                "video": "video", "sound": "sound",
            }.get(kind, "cube"))
            item = QtWidgets.QTreeWidgetItem([name])
            item.setIcon(0, icon)
            item.setData(0, QtCore.Qt.ItemDataRole.UserRole, (str(doc), name, kind))
            item.setToolTip(0, f"{name} · {kind}")
            self.tree.addTopLevelItem(item)

        for path in sorted(self.root.rglob("*")):
            if not path.is_file() or path.name == "object.ron" or path.name == "project.ron":
                continue
            if any(parent in object_dirs for parent in path.parents):
                continue
            kind = symbol_for(str(path))
            if needle and needle not in path.name.lower():
                continue
            item = QtWidgets.QTreeWidgetItem([path.name])
            item.setIcon(0, symbol_icon(kind))
            item.setData(0, QtCore.Qt.ItemDataRole.UserRole, (str(path), path.stem, kind))
            item.setToolTip(0, str(path))
            self.tree.addTopLevelItem(item)

    def clicked(self, item, _column) -> None:
        path, name, kind = item.data(0, QtCore.Qt.ItemDataRole.UserRole)
        self.on_pick(path, name, kind)

    def double_clicked(self, item, _column) -> None:
        path, _name, _kind = item.data(0, QtCore.Qt.ItemDataRole.UserRole)
        self.on_pick(path, None, None, open_=True)


def symbol_icon(kind: str, colour: str = "#E6E9EF", size: int = 22) -> QtGui.QIcon:
    loaded = load_icon(kind, size)
    if loaded is not None:
        return loaded
    pixmap = QtGui.QPixmap(size, size)
    pixmap.fill(QtCore.Qt.GlobalColor.transparent)
    painter = QtGui.QPainter(pixmap)
    painter.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing)
    draw_symbol(painter, QtCore.QRectF(1, 1, size - 2, size - 2), kind, QtGui.QColor(colour))
    painter.end()
    return QtGui.QIcon(pixmap)
