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
    """Folder browser rooted at the current project folder."""

    def __init__(self, root: str | os.PathLike[str], on_pick) -> None:
        super().__init__()
        self.on_pick = on_pick
        self.model = QtWidgets.QFileSystemModel(self)
        self.model.setRootPath(str(root))
        self.model.setNameFilters([
            "*.glb", "*.ktx2", "*.png", "*.jpg", "*.jpeg", "*.webp",
            "*.mp4", "*.wav", "*.mp3", "*.py", "*.txt", "*.md", "*.ron", "*",
        ])
        self.model.setNameFilterDisables(False)
        self.tree = QtWidgets.QTreeView(self)
        self.tree.setModel(self.model)
        self.tree.setRootIndex(self.model.index(str(root)))
        self.tree.setHeaderHidden(True)
        for column in (1, 2, 3):
            self.tree.setColumnHidden(column, True)
        for column in (1, 2, 3):
            self.tree.setColumnHidden(column, True)
        self.tree.setAlternatingRowColors(False)
        self.tree.setItemDelegate(SymbolDelegate(Path(root)))
        self.tree.clicked.connect(self.clicked)
        self.tree.doubleClicked.connect(self.double_clicked)
        self.filter = QtWidgets.QLineEdit()
        self.filter.setPlaceholderText("Filter")
        self.filter.textChanged.connect(self.filter_files)
        top = QtWidgets.QHBoxLayout()
        top.addWidget(self.filter)
        layout = QtWidgets.QVBoxLayout(self)
        layout.setContentsMargins(4, 4, 4, 4)
        layout.addLayout(top)
        layout.addWidget(self.tree)

    def set_root(self, root: str | os.PathLike[str]) -> None:
        self.model.setRootPath(str(root))
        self.tree.setRootIndex(self.model.index(str(root)))

    def filter_files(self, text: str) -> None:
        pattern = f"*{text}*" if text else "*"
        self.model.setNameFilters([pattern])
        self.tree.setRootIndex(self.model.index(self.model.rootPath()))

    def clicked(self, index) -> None:
        self.on_pick(self.model.filePath(index))

    def double_clicked(self, index) -> None:
        self.on_pick(self.model.filePath(index), open_=True)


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
