"""Enginebay — the Carbine desktop editor, on Qt for Python.

    python -m carbine.editor
    carbine-editor

Every content verb is a call a script makes: `carbine.new`, a handle's own
properties, `carbine.objects()`, `carbine.saveProject` / `loadProject`,
`carbine.player()`, `carbine.camera()`. The viewport is the engine's own
offscreen renderer; Qt only displays the pixels.

Layout: top menu + mode strip, big viewport with tool rail, right column with
Hierarchy above a context side window, bottom dock with Terminal, REPL, Output
and Usage. Style: Moo-inspired tokens, IBM Plex, light by default, no decorative
labels, no Play button (F5).
"""

from __future__ import annotations

import code
import contextlib
import fcntl
import io
import math
import os
import pty
from pathlib import Path
import re
import shutil
import struct
import subprocess
import sys
import termios

import carbine
from PySide6 import QtCore, QtGui, QtWidgets

from .fileview import SceneView, symbol_icon
from .konsole import KonsolePane
from .qt_theme import MODE, PALETTES, palette, rgba_to_png, stylesheet

KINDS = (
    "cube", "plane", "sphere", "rectangle", "light", "model",
    "vehicle", "terrain", "sound", "video", "world",
)
GLOBAL_MODE = "dark"
VIEW_W = 800
VIEW_H = 450
FRAME_MS = 16
ANSI = re.compile(r"\x1b\[[0-9;?]*[a-zA-Z]|\x1b\][^\x07]*\x07|\x1b[=>()]")

Qt = QtCore.Qt
Signal = QtCore.Signal
Property = QtCore.Property


def vec_tuple(value) -> tuple[float, float, float]:
    return (value.x, value.y, value.z)


def sub(a, b):
    return (a[0] - b[0], a[1] - b[1], a[2] - b[2])


def dot(a, b) -> float:
    return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]


def cross(a, b):
    return (
        a[1] * b[2] - a[2] * b[1],
        a[2] * b[0] - a[0] * b[2],
        a[0] * b[1] - a[1] * b[0],
    )


def normalize(value):
    length = math.sqrt(dot(value, value)) or 1.0
    return tuple(component / length for component in value)


def hex_of(value) -> str:
    try:
        r, g, b = value.x, value.y, value.z
    except AttributeError:
        r, g, b = value
    return "#{:02x}{:02x}{:02x}".format(
        *tuple(max(0, min(255, round(float(v) * 255))) for v in (r, g, b))
    )


class ReplWriter(io.TextIOBase):
    def __init__(self, append) -> None:
        self.append = append

    def write(self, value: str) -> int:
        self.append(value)
        return len(value)


# ---------------------------------------------------------------------------
# Viewport widgets
# ---------------------------------------------------------------------------

class AxisGizmo(QtWidgets.QWidget):
    def __init__(self) -> None:
        super().__init__()
        self.setFixedSize(76, 76)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)

    def dragEnterEvent(self, event) -> None:
        if event.mimeData().hasUrls():
            event.acceptProposedAction()

    def dropEvent(self, event) -> None:
        for url in event.mimeData().urls():
            path = url.toLocalFile()
            if not path:
                continue
            if path.lower().endswith(".blend"):
                self.app.import_blend_dialog(path)
            else:
                self.app.import_file(path)
        event.acceptProposedAction()

    def paintEvent(self, event) -> None:
        painter = QtGui.QPainter(self)
        painter.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing)
        p = palette(GLOBAL_MODE)
        painter.setPen(QtGui.QPen(QtGui.QColor(p["X"]), 2))
        painter.drawLine(38, 38, 68, 38)
        painter.setPen(QtGui.QPen(QtGui.QColor(p["Y"]), 2))
        painter.drawLine(38, 38, 38, 12)
        painter.setPen(QtGui.QPen(QtGui.QColor(p["Z"]), 2))
        painter.drawLine(38, 38, 17, 55)
        for label, x, y, colour in (
            ("X", 71, 42, palette(GLOBAL_MODE)["X"]),
            ("Y", 42, 10, palette(GLOBAL_MODE)["Y"]),
            ("Z", 10, 60, palette(GLOBAL_MODE)["Z"]),
        ):
            painter.setPen(QtGui.QPen(QtGui.QColor(colour)))
            font = painter.font()
            font.setBold(True)
            font.setPointSize(8)
            painter.setFont(font)
            painter.drawText(x, y, label)
        painter.end()


class Viewport(QtWidgets.QWidget):
    def __init__(self, app) -> None:
        super().__init__()
        self.app = app
        self.image = None
        self.drag = None
        self.mouse_locked = False
        self.last_pointer = None
        self.warping = False
        self.setMouseTracking(True)
        self.setAcceptDrops(True)
        self.axis = AxisGizmo()
        self.axis.setParent(self)
        self.axis.raise_()

    def set_frame(self, pixels: bytes) -> None:
        self.image = QtGui.QImage(
            bytes(pixels), VIEW_W, VIEW_H, VIEW_W * 4,
            QtGui.QImage.Format.Format_RGBA8888,
        ).copy()

    def resizeEvent(self, event) -> None:
        self.axis.move(max(0, self.width() - 80), 0)
        if hasattr(self.app, "position_viewport_overlays"):
            self.app.position_viewport_overlays()
        self.axis.raise_()
        super().resizeEvent(event)

    def paintEvent(self, event) -> None:
        painter = QtGui.QPainter(self)
        if self.image is not None:
            painter.setRenderHint(QtGui.QPainter.RenderHint.SmoothPixmapTransform)
            painter.drawImage(self.rect(), self.image)
        # A quiet scale cue: floor-like grid lines that fade toward the horizon.
        grid = QtGui.QColor(palette(GLOBAL_MODE)["MUTED"])
        grid.setAlpha(26)
        painter.setPen(QtGui.QPen(grid, 1))
        width, height = self.width(), self.height()
        start = int(height * 0.55)
        for y in range(start, height, 48):
            painter.drawLine(0, y, width, y)
        for x in range(0, width, 96):
            painter.drawLine(x, start, x, height)
        self.draw_selection_overlay(painter)
        painter.end()

    def draw_selection_overlay(self, painter: QtGui.QPainter) -> None:
        node = self.app.selected
        if node is None or not hasattr(node, "position") or not hasattr(node, "size"):
            return
        if node.name.startswith("__EB_"):
            return
        pos = vec_tuple(node.position)
        size = vec_tuple(node.size)
        points = []
        for sx in (-1, 1):
            for sy in (-1, 1):
                for sz in (-1, 1):
                    point = (
                        pos[0] + sx * size[0] * 0.5,
                        pos[1] + sy * size[1] * 0.5,
                        pos[2] + sz * size[2] * 0.5,
                    )
                    projected = self.app.project_point(point)
                    if projected is not None:
                        points.append(projected)
        if len(points) != 8:
            return
        accent = QtGui.QColor(palette(GLOBAL_MODE)["ACCENT"])
        glow = QtGui.QColor(accent)
        glow.setAlpha(70)
        painter.setPen(QtGui.QPen(glow, 5))
        for a, b in ((0, 1), (0, 2), (0, 4), (1, 3), (1, 5), (2, 3), (2, 6), (3, 7), (4, 5), (4, 6), (5, 7), (6, 7)):
            painter.drawLine(
                QtCore.QPointF(*points[a]), QtCore.QPointF(*points[b])
            )
        painter.setPen(QtGui.QPen(accent, 1.6))
        for a, b in ((0, 1), (0, 2), (0, 4), (1, 3), (1, 5), (2, 3), (2, 6), (3, 7), (4, 5), (4, 6), (5, 7), (6, 7)):
            painter.drawLine(
                QtCore.QPointF(*points[a]), QtCore.QPointF(*points[b])
            )
        painter.setBrush(accent)
        painter.setPen(QtCore.Qt.PenStyle.NoPen)
        for x, y in points:
            painter.drawRect(QtCore.QRectF(x - 3, y - 3, 6, 6))
        painter.setBrush(QtCore.Qt.BrushStyle.NoBrush)
        self.draw_transform_axes(painter)

    def draw_transform_axes(self, painter: QtGui.QPainter) -> None:
        transform = self.app.transform
        if transform is None:
            return
        p = palette(GLOBAL_MODE)
        painter.setPen(QtGui.QPen(QtGui.QColor(p["TEXT"]), 1))
        font = painter.font()
        font.setPointSize(9)
        font.setBold(True)
        painter.setFont(font)
        painter.drawText(12, 56, f"{transform['mode'].upper()}  ·  X / Y / Z")
        for index, axis in enumerate("XYZ"):
            colour = QtGui.QColor(p[axis])
            active = transform.get("axis") == axis.lower()
            fill = QtGui.QColor(colour)
            fill.setAlpha(170 if active else 35)
            box = QtCore.QRectF(12 + index * 26, 62, 22, 16)
            painter.setBrush(QtGui.QBrush(fill))
            painter.setPen(QtGui.QPen(colour, 1.2))
            painter.drawRoundedRect(box, 2, 2)
            painter.setPen(QtGui.QPen(QtGui.QColor(p["TEXT"]), 1))
            painter.drawText(box, QtCore.Qt.AlignmentFlag.AlignCenter, axis)
        painter.setBrush(QtCore.Qt.BrushStyle.NoBrush)

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.RightButton:
            self.drag = (event.position(), bool(event.modifiers() & Qt.KeyboardModifier.ShiftModifier))
            self.setCursor(Qt.CursorShape.ClosedHandCursor)
        elif event.button() == Qt.MouseButton.LeftButton:
            self.app.viewport_press(int(event.position().x()), int(event.position().y()))
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event) -> None:
        if self.app.fly_mode and self.mouse_locked:
            if self.warping:
                self.warping = False
                self.last_pointer = self.rect().center()
                return
            point = event.position()
            previous = self.last_pointer or self.rect().center()
            dx = point.x() - previous.x()
            dy = point.y() - previous.y()
            centre = self.rect().center()
            self.warping = True
            QtGui.QCursor.setPos(self.mapToGlobal(centre))
            self.last_pointer = centre
            self.app.fly_rotate(dx, dy)
            return
        if self.drag is not None:
            previous, shifted = self.drag
            dx = event.position().x() - previous.x()
            dy = event.position().y() - previous.y()
            self.drag = (event.position(), shifted)
            self.app.orbit_drag(dx, dy, shifted)
        else:
            self.app.viewport_move(int(event.position().x()), int(event.position().y()))
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.RightButton:
            self.drag = None
            self.unsetCursor()
        elif event.button() == Qt.MouseButton.LeftButton:
            self.app.viewport_release()
        super().mouseReleaseEvent(event)

    def wheelEvent(self, event) -> None:
        steps = 1 if event.angleDelta().y() > 0 else -1
        self.app.zoom_step(steps)
        event.accept()


# ---------------------------------------------------------------------------
# Docks
# ---------------------------------------------------------------------------

class Terminal(QtWidgets.QPlainTextEdit):
    def __init__(self, app) -> None:
        super().__init__()
        self.app = app
        self.setReadOnly(True)
        self.setObjectName("terminal")
        self.fd, slave = pty.openpty()
        self.shell = subprocess.Popen(
            ["/bin/bash", "-i"], stdin=slave, stdout=slave, stderr=slave,
            env={**os.environ, "TERM": "xterm"}, cwd=os.getcwd(),
        )
        os.close(slave)
        self.notifier = QtCore.QSocketNotifier(self.fd, QtCore.QSocketNotifier.Type.Read, self)
        self.notifier.activated.connect(self.drain)

    def resizeEvent(self, event) -> None:
        rows = max(4, self.height() // 18)
        cols = max(20, self.width() // 8)
        with contextlib.suppress(OSError, struct.error):
            fcntl.ioctl(self.fd, termios.TIOCSWINSZ, struct.pack("HHHH", rows, cols, 0, 0))
        super().resizeEvent(event)

    def drain(self, _fd=None) -> None:
        try:
            data = os.read(self.fd, 65536)
        except OSError:
            self.notifier.setEnabled(False)
            return
        if not data:
            self.notifier.setEnabled(False)
            return
        text = ANSI.sub("", data.decode("utf-8", "replace"))
        cursor = self.textCursor()
        cursor.movePosition(QtGui.QTextCursor.MoveOperation.End)
        cursor.insertText(text)
        self.setTextCursor(cursor)
        self.ensureCursorVisible()

    def keyPressEvent(self, event) -> None:
        key = event.key()
        modifiers = event.modifiers()
        ctrl = bool(modifiers & Qt.KeyboardModifier.ControlModifier)
        if ctrl and key == Qt.Key.Key_C:
            data = "\x03"
        elif ctrl and key == Qt.Key.Key_D:
            data = "\x04"
        elif key == Qt.Key.Key_Return:
            data = "\r"
        elif key == Qt.Key.Key_Backspace:
            data = "\x7f"
        elif key == Qt.Key.Key_Tab:
            data = "\t"
        elif key == Qt.Key.Key_Up:
            data = "\x1b[A"
        elif key == Qt.Key.Key_Down:
            data = "\x1b[B"
        elif key == Qt.Key.Key_Left:
            data = "\x1b[D"
        elif key == Qt.Key.Key_Right:
            data = "\x1b[C"
        elif event.text() and ord(event.text()[0]) >= 32:
            data = event.text()
        else:
            return
        with contextlib.suppress(OSError):
            os.write(self.fd, data.encode())
        event.accept()

    def shutdown(self) -> None:
        self.notifier.setEnabled(False)
        with contextlib.suppress(OSError):
            os.close(self.fd)
        with contextlib.suppress(OSError):
            self.shell.terminate()


class Repl(QtWidgets.QWidget):
    def __init__(self, app) -> None:
        super().__init__()
        self.output = QtWidgets.QPlainTextEdit()
        self.output.setReadOnly(True)
        self.output.setObjectName("terminal")
        self.entry = QtWidgets.QLineEdit()
        self.entry.setPlaceholderText(">>>")
        self.entry.returnPressed.connect(self.send)
        row = QtWidgets.QHBoxLayout()
        row.addWidget(QtWidgets.QLabel(">>>"))
        row.addWidget(self.entry)
        layout = QtWidgets.QVBoxLayout(self)
        layout.addWidget(self.output)
        layout.addLayout(row)
        self.console = code.InteractiveConsole(locals={"app": app, "carbine": carbine, "theme": sys.modules[__name__]})
        self.writer = ReplWriter(self.append)
        with contextlib.redirect_stdout(self.writer), contextlib.redirect_stderr(self.writer):
            self.console.push("")
            self.append("Enginebay Python REPL — `app` is the editor.\n")
        self.more = False

    def append(self, text: str) -> None:
        cursor = self.output.textCursor()
        cursor.movePosition(QtGui.QTextCursor.MoveOperation.End)
        cursor.insertText(text)
        self.output.setTextCursor(cursor)
        self.output.ensureCursorVisible()

    def send(self) -> None:
        line = self.entry.text()
        self.entry.clear()
        self.append(f"{'...' if self.more else '>>>'} {line}\n")
        with contextlib.redirect_stdout(self.writer), contextlib.redirect_stderr(self.writer):
            self.more = self.console.push(line)

    def focus_input(self) -> None:
        self.entry.setFocus()


class Output(QtWidgets.QPlainTextEdit):
    def __init__(self) -> None:
        super().__init__()
        self.setReadOnly(True)

    def write(self, message: str, kind: str = "normal") -> None:
        p = palette(GLOBAL_MODE)
        colour = {
            "warning": p["ORANGE"], "error": p["RED"], "success": p["SUCCESS"],
        }.get(kind, p["TEXT"])
        cursor = self.textCursor()
        cursor.movePosition(QtGui.QTextCursor.MoveOperation.End)
        cursor.insertText(f"{message}\n", QtGui.QTextCharFormat())
        cursor.movePosition(QtGui.QTextCursor.MoveOperation.End)
        cursor.movePosition(QtGui.QTextCursor.MoveOperation.StartOfBlock, QtGui.QTextCursor.MoveMode.KeepAnchor)
        fmt = QtGui.QTextCharFormat()
        fmt.setForeground(QtGui.QColor(colour))
        cursor.mergeCharFormat(fmt)
        self.setTextCursor(cursor)


class Usage(QtWidgets.QPlainTextEdit):
    def __init__(self) -> None:
        super().__init__()
        self.setReadOnly(True)
        self.last_cpu = None
        self.last_wall = None
        self.frames = 0

    def cpu_percent(self) -> float:
        try:
            with open("/proc/self/stat", encoding="utf-8") as handle:
                fields = handle.read().split()
            ticks = int(fields[13]) + int(fields[14])
            wall = os.times().user + os.times().system
        except (OSError, ValueError, IndexError):
            return 0.0
        if self.last_cpu is None:
            self.last_cpu, self.last_wall = ticks, wall
            return 0.0
        percent = (ticks - self.last_cpu) / 100.0 / max(wall - (self.last_wall or 0.0), 1e-6) * 100.0
        self.last_cpu, self.last_wall = ticks, wall
        return max(0.0, min(100.0, percent))

    def memory_mb(self) -> float:
        try:
            with open("/proc/self/statm", encoding="utf-8") as handle:
                pages = int(handle.read().split()[1])
            return pages * os.sysconf("SC_PAGE_SIZE") / (1024 * 1024)
        except (OSError, ValueError, IndexError):
            return 0.0

    def refresh(self) -> None:
        self.frames += 1
        if self.frames % 10:
            return
        rows = (
            ("CPU", f"{self.cpu_percent():5.1f}%"),
            ("Memory", f"{self.memory_mb():7.1f} MB"),
            ("FPS", f"{carbine.fps:5.1f}"),
            ("Frame", f"{carbine.dt() * 1000:6.2f} ms"),
            ("Clock", f"{carbine.clock.mode} @ {carbine.clock.elapsed:.1f}s"),
            ("Ticks", str(carbine.clock.tickCount)),
            ("Nodes", str(carbine.scene.nodeCount)),
        )
        self.setPlainText("\n".join(f"{label:<9} {value}" for label, value in rows))


# ---------------------------------------------------------------------------
# Side panels
# ---------------------------------------------------------------------------

class Outliner(QtWidgets.QWidget):
    def __init__(self, app) -> None:
        super().__init__()
        self.app = app
        self.filter = QtWidgets.QLineEdit()
        self.filter.setPlaceholderText("Filter")
        self.filter.textChanged.connect(self.refresh)
        add = QtWidgets.QPushButton("+ Add")
        add.clicked.connect(app.add_node)
        top = QtWidgets.QHBoxLayout()
        top.addWidget(self.filter)
        top.addWidget(add)
        self.tree = QtWidgets.QTreeWidget()
        self.tree.setHeaderHidden(True)
        self.tree.itemSelectionChanged.connect(self.on_select)
        layout = QtWidgets.QVBoxLayout(self)
        layout.setContentsMargins(6, 4, 6, 4)
        layout.addLayout(top)
        layout.addWidget(self.tree)

    def on_select(self) -> None:
        items = self.tree.selectedItems()
        self.app.select_node(items[0].data(0, Qt.ItemDataRole.UserRole) if items else None)

    def refresh(self) -> None:
        expanded = {
            self.tree.topLevelItem(i).text(0)
            for i in range(self.tree.topLevelItemCount())
            if self.tree.topLevelItem(i).isExpanded()
        }
        self.tree.clear()
        needle = self.filter.text().lower().strip()

        def insert(parent, node):
            children = list(getattr(node, "children", []))
            matches = not needle or needle in node.name.lower() or any(
                needle in child.name.lower() for child in children
            )
            if matches:
                item = QtWidgets.QTreeWidgetItem(parent)
                item.setText(0, f"{node.kind[0].upper()}  {node.name}")
                item.setData(0, Qt.ItemDataRole.UserRole, node)
                parent = item
            for child in children:
                insert(parent, child)

        for node in carbine.objects():
            insert(self.tree, node)
        for i in range(self.tree.topLevelItemCount()):
            item = self.tree.topLevelItem(i)
            if item.text(0) in expanded:
                item.setExpanded(True)


class Panel(QtWidgets.QFrame):
    def __init__(self, title: str) -> None:
        super().__init__()
        self.setObjectName("panel")
        self.body = QtWidgets.QWidget()
        self.body.setObjectName("propertiesRow")
        self.body_layout = QtWidgets.QVBoxLayout(self.body)
        self.body_layout.setContentsMargins(14, 0, 0, 4)
        self.header = QtWidgets.QPushButton(f"▼ {title.upper()}")
        self.header.setObjectName("panelHeader")
        self.header.clicked.connect(self.toggle)
        layout = QtWidgets.QVBoxLayout(self)
        layout.setContentsMargins(0, 2, 0, 2)
        layout.addWidget(self.header)
        layout.addWidget(self.body)
        self.title = title
        self.open = True

    def toggle(self) -> None:
        self.open = not self.open
        self.header.setText(("▼" if self.open else "►") + self.title.upper())
        self.body.setVisible(self.open)


class NumberField(QtWidgets.QLineEdit):
    def __init__(self, value: float, setter) -> None:
        super().__init__(f"{value:.3f}")
        self.setFixedHeight(24)
        self.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        self.setter = setter
        self.drag_from = None
        self.returnPressed.connect(self.commit)
        self.editingFinished.connect(self.commit)

    def mousePressEvent(self, event) -> None:
        try:
            self.drag_from = (event.position().x(), float(self.text()))
        except ValueError:
            self.drag_from = None
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event) -> None:
        if self.drag_from is not None and event.buttons() & Qt.MouseButton.LeftButton:
            x, start = self.drag_from
            self.setText(f"{start + (event.position().x() - x) * 0.05:.3f}")
            self.commit()
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event) -> None:
        self.drag_from = None
        super().mouseReleaseEvent(event)

    def commit(self) -> None:
        try:
            self.setter(float(self.text()))
        except ValueError:
            pass


class Properties(QtWidgets.QWidget):
    TABS = (
        ("layers", "Scene"), ("cube", "Object"), ("collision", "Physics"),
        ("atmosphere", "World"), ("material", "Render"),
    )

    def __init__(self, app) -> None:
        super().__init__()
        self.app = app
        self.tab = "Scene"
        self.icons = {name: glyph for glyph, name in self.TABS}
        self.tabs = {}
        side = QtWidgets.QVBoxLayout()
        for glyph, name in self.TABS:
            button = QtWidgets.QToolButton()
            button.setIcon(symbol_icon(glyph, size=20))
            button.setToolTip(name)
            button.setObjectName("propertiesTab")
            button.setCheckable(True)
            button.setFixedSize(34, 30)
            button.clicked.connect(lambda _c=False, n=name: self.select_tab(n))
            side.addWidget(button)
            self.tabs[name] = button
        side.addStretch(1)
        self.stack = QtWidgets.QVBoxLayout()
        self.stack.setAlignment(Qt.AlignTop)
        holder = QtWidgets.QWidget()
        holder.setLayout(self.stack)
        self.scroll = QtWidgets.QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setWidget(holder)
        layout = QtWidgets.QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addLayout(side)
        layout.addWidget(self.scroll)
        self.select_tab("Scene")

    def select_tab(self, name: str) -> None:
        self.tab = name
        for key, button in self.tabs.items():
            button.setChecked(key == name)
        holder = getattr(self.app, "side_tab_icon", None)
        if holder is not None:
            glyph = self.icons.get(name, "cube")
            holder.setPixmap(symbol_icon(glyph, size=18).pixmap(18, 18))
        label = getattr(self.app, "side_tab_label", None)
        if label is not None:
            label.setText(name)
        self.refresh()

    def number(self, panel, label, value, setter) -> None:
        row = QtWidgets.QHBoxLayout()
        tag = QtWidgets.QLabel(label.split(".")[-1].upper() if "." in label else "")
        axis = label.split(".")[-1].upper()
        tag.setObjectName({"X": "axisX", "Y": "axisY", "Z": "axisZ"}.get(axis, "muted"))
        tag.setFixedWidth(18)
        row.addWidget(tag)
        name = QtWidgets.QLabel(label)
        name.setObjectName("secondary")
        name.setFixedWidth(120)
        row.addWidget(name)
        row.addWidget(NumberField(value, setter))
        unit = "°" if "rotation" in label else ("m" if label in ("position.x", "position.y", "position.z", "size.x", "size.y", "size.z", "groundHeight") else "")
        if unit:
            label_unit = QtWidgets.QLabel(unit)
            label_unit.setObjectName("unit")
            row.addWidget(label_unit)
        panel.body_layout.addLayout(row)

    def text(self, panel, label, value, setter) -> None:
        row = QtWidgets.QHBoxLayout()
        row.addWidget(QtWidgets.QLabel(label))
        entry = QtWidgets.QLineEdit(str(value))
        entry.editingFinished.connect(lambda: setter(entry.text()))
        row.addWidget(entry)
        panel.body_layout.addLayout(row)

    def boolean(self, panel, label, value, setter) -> None:
        check = QtWidgets.QCheckBox(label)
        check.setChecked(bool(value))
        check.stateChanged.connect(lambda _s: setter(check.isChecked()))
        panel.body_layout.addWidget(check)

    def add_panel(self, title) -> Panel:
        panel = Panel(title)
        self.stack.addWidget(panel)
        return panel

    def clear(self) -> None:
        while self.stack.count():
            item = self.stack.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.setParent(None)
                widget.deleteLater()

    def refresh(self) -> None:
        self.clear()
        node = self.app.selected
        tab = self.tab
        if tab == "Scene":
            panel = self.add_panel("Scene")
            self.number(panel, "groundHeight", carbine.groundHeight,
                        lambda v: setattr(carbine, "groundHeight", v))
            self.number(panel, "fpsCap", carbine.fpsCap or 0,
                        lambda v: setattr(carbine, "fpsCap", int(v)))
            panel = self.add_panel("Clock")
            self.text(panel, "mode", carbine.clock.mode,
                      lambda v: setattr(carbine.clock, "mode", v))
            self.number(panel, "tickRate", carbine.clock.tickRate,
                        lambda v: setattr(carbine.clock, "tickRate", v))
        elif tab == "Object" and node is not None:
            panel = self.add_panel("Transform")
            self.text(panel, "Name", node.name, lambda v: setattr(node, "name", v))
            for index, field in enumerate(("position", "rotationEuler", "size")):
                if index:
                    line = QtWidgets.QFrame()
                    line.setFrameShape(QtWidgets.QFrame.Shape.HLine)
                    line.setObjectName("sectionLine")
                    panel.body_layout.addWidget(line)
                if not hasattr(node, field):
                    continue
                for axis, value in zip("xyz", vec_tuple(getattr(node, field))):
                    self.number(panel, f"{field}.{axis}", value,
                                lambda v, f=field, a=axis: self.set_axis(node, f, a, v))
            panel = self.add_panel("Appearance")
            if hasattr(node, "colorHex"):
                self.text(panel, "Color", node.colorHex, lambda v: setattr(node, "color", v))
            if hasattr(node, "visible"):
                self.boolean(panel, "visible", node.visible, lambda v: setattr(node, "visible", v))
            if hasattr(node, "texture"):
                self.text(panel, "Texture", str(node.texture or ""),
                          lambda v: setattr(node, "texture", v) if v else None)
            if hasattr(node, "model"):
                self.text(panel, "Model", str(node.model or ""),
                          lambda v: setattr(node, "model", v) if v else None)
        elif tab == "Physics" and node is not None:
            panel = self.add_panel("Collision")
            for flag in ("collision", "anchored", "gravity"):
                if hasattr(node, flag):
                    self.boolean(panel, flag, getattr(node, flag),
                                 lambda v, f=flag: setattr(node, f, v))
            if hasattr(node, "collisionType"):
                self.text(panel, "Type", node.collisionType,
                          lambda v: setattr(node, "collisionType", v))
        elif tab == "World":
            atmo = carbine.atmosphere
            sky = atmo.sky()
            panel = self.add_panel("Atmosphere")
            self.number(panel, "fog", atmo.fog, lambda v: setattr(atmo, "fog", v))
            self.text(panel, "fogColor", hex_of(atmo.fogColor),
                      lambda v: setattr(atmo, "fogColor", v))
            panel = self.add_panel("Sky")
            self.boolean(panel, "enabled", sky.enabled, lambda v: setattr(sky, "enabled", v))
            self.text(panel, "zenith", hex_of(sky.zenith), lambda v: self.set_sky(sky, v, None))
            self.text(panel, "horizon", hex_of(sky.horizon), lambda v: self.set_sky(sky, None, v))
        elif tab == "Render":
            atmo = carbine.atmosphere
            panel = self.add_panel("Lighting")
            self.text(panel, "lightType", carbine.lightType,
                      lambda v: setattr(carbine, "lightType", v))
            self.text(panel, "lightQuality", atmo.lightQuality,
                      lambda v: setattr(atmo, "lightQuality", v))
        else:
            self.add_panel(f"No {tab.lower()} selection")

    def set_axis(self, node, field, axis, value) -> None:
        values = list(vec_tuple(getattr(node, field)))
        values["xyz".index(axis)] = value
        setattr(node, field, tuple(values))

    def set_sky(self, sky, zenith, horizon) -> None:
        sky.colors(zenith or hex_of(sky.zenith), horizon or hex_of(sky.horizon))


# ---------------------------------------------------------------------------
# Overlays
# ---------------------------------------------------------------------------

class Picker(QtWidgets.QDialog):
    def __init__(self, window, title: str, items: list[str], command) -> None:
        super().__init__(window)
        self.setWindowTitle(title)
        self.resize(340, 300)
        self.items = items
        self.command = command
        self.search = QtWidgets.QLineEdit()
        self.search.textChanged.connect(self.filter)
        self.list = QtWidgets.QListWidget()
        self.list.itemActivated.connect(self.choose)
        self.search.returnPressed.connect(self.choose)
        layout = QtWidgets.QVBoxLayout(self)
        layout.addWidget(self.search)
        layout.addWidget(self.list)
        self.filter()
        self.search.setFocus()

    def filter(self) -> None:
        needle = self.search.text().lower().strip()
        self.list.clear()
        for item in self.items:
            if not needle or needle in item.lower():
                self.list.addItem(item)
        if self.list.count():
            self.list.setCurrentRow(0)

    def keyPressEvent(self, event) -> None:
        if event.key() == Qt.Key.Key_Escape:
            self.reject()
        else:
            super().keyPressEvent(event)

    def choose(self) -> None:
        item = self.list.currentItem()
        if item is None:
            return
        value = item.text()
        self.accept()
        self.command(value)


class Reveal(QtWidgets.QWidget):
    def __init__(self, parent, cx: float, cy: float, reach: float, colour: str) -> None:
        super().__init__(parent)
        self.cx, self.cy, self.reach = cx, cy, reach
        self.colour = QtGui.QColor(colour)
        self._progress = 0.0
        self.setGeometry(parent.rect())
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)

    def get_progress(self) -> float:
        return self._progress

    def set_progress(self, value: float) -> None:
        self._progress = value
        self.update()

    progress = Property(float, get_progress, set_progress)

    def paintEvent(self, event) -> None:
        painter = QtGui.QPainter(self)
        painter.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing)
        radius = self.reach * self._progress
        path = QtGui.QPainterPath()
        path.addEllipse(QtCore.QRectF(
            self.cx - radius, self.cy - radius, radius * 2, radius * 2,
        ))
        painter.fillPath(path, self.colour)
        painter.end()


class ThemeButton(QtWidgets.QToolButton):
    def __init__(self, window) -> None:
        super().__init__()
        self.window = window
        self.setObjectName("themeToggle")
        self.setFixedSize(34, 26)
        self.progress = 1.0 if GLOBAL_MODE == "light" else 0.0
        self.clicked.connect(window.toggle_theme)

    def set_progress(self, value: float) -> None:
        self.progress = value
        self.update()

    def paintEvent(self, event) -> None:
        painter = QtGui.QPainter(self)
        painter.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing)
        p = palette(GLOBAL_MODE)
        painter.fillRect(self.rect(), QtGui.QColor(p["PANEL"]))
        painter.setPen(QtGui.QPen(QtGui.QColor(p["ORANGE"]), 1.6))
        painter.setBrush(QtCore.Qt.BrushStyle.NoBrush)
        centre = QtCore.QPointF(self.width() / 2, self.height() / 2)
        angle = math.radians(self.progress * 180)
        if self.progress < 0.5:
            reach = 7 + 3 * (0.5 - self.progress) * 2
            for i in range(8):
                a = angle + i * math.tau / 8
                painter.drawLine(
                    centre + QtCore.QPointF(math.cos(a) * 5.5, math.sin(a) * 5.5),
                    centre + QtCore.QPointF(math.cos(a) * reach, math.sin(a) * reach),
                )
            painter.setBrush(QtGui.QBrush(QtGui.QColor(p["ORANGE"])))
            painter.drawEllipse(centre, 4, 4)
        else:
            offset = 4 * min(1.0, (self.progress - 0.5) * 2)
            painter.setBrush(QtGui.QBrush(QtGui.QColor(p["ORANGE"])))
            painter.drawEllipse(centre, 8, 8)
            painter.setBrush(QtGui.QBrush(QtGui.QColor(p["PANEL"])))
            painter.setPen(QtCore.Qt.PenStyle.NoPen)
            painter.drawEllipse(
                centre + QtCore.QPointF(math.cos(angle) * offset, math.sin(angle) * offset),
                8, 8,
            )
        painter.end()


class CodeEditor(QtWidgets.QWidget):
    """A small VS Code-like text tab opened from the Scene folder viewer."""

    def __init__(self, path: str) -> None:
        super().__init__()
        self.path = Path(path)
        self.editable = self.path.suffix.lower() in (".py", ".txt", ".md", ".ron")
        header = QtWidgets.QLabel(str(self.path))
        header.setObjectName("secondary")
        self.text = QtWidgets.QPlainTextEdit()
        self.text.setObjectName("terminal")
        self.text.setReadOnly(not self.editable)
        if self.editable:
            try:
                self.text.setPlainText(self.path.read_text(encoding="utf-8"))
            except OSError:
                self.text.setPlainText("")
        else:
            self.text.setPlainText(
                f"{self.path.name}\n{binary_size(self.path):,} bytes\n"
                "Binary media — use Import to add it to the scene."
            )
        layout = QtWidgets.QVBoxLayout(self)
        layout.setContentsMargins(6, 6, 6, 6)
        layout.addWidget(header)
        layout.addWidget(self.text)

    def save(self) -> None:
        if not self.editable:
            return
        self.path.write_text(self.text.toPlainText(), encoding="utf-8")


def binary_size(path: Path) -> int:
    try:
        return path.stat().st_size
    except OSError:
        return 0


# ---------------------------------------------------------------------------
# Main window
# ---------------------------------------------------------------------------

class Enginebay(QtWidgets.QMainWindow):
    def __init__(self) -> None:
        super().__init__()
        global GLOBAL_MODE
        GLOBAL_MODE = "dark"
        self.setWindowTitle("Enginebay — Carbine Editor")
        self.resize(1440, 860)

        self.adapter = carbine.init(VIEW_W, VIEW_H, window=False, title="Enginebay")
        carbine.destroy("all")
        carbine.new("World")
        self.project_root = Path.home() / "Documents" / "Carbine Projects" / "Untitled"
        self.project_root.mkdir(parents=True, exist_ok=True)
        with contextlib.suppress(Exception):
            carbine.saveProject(str(self.project_root))
        self.project = str(self.project_root)
        carbine.camera().mode = "perspective"
        carbine.fpsCap = 120
        self.player = carbine.player()
        self.player.enabled = False

        self.selected = None
        self.orbit = {"yaw": 35.0, "pitch": 18.0, "distance": 18.0}
        self.focus = (0.0, 0.0, 0.0)
        self.transform = None
        self.drag_object = None
        self.drag_start = None
        self.dirty_tree = True
        self.dirty_props = True
        self.editor_nodes = []
        self.outline_nodes = []
        self.fly_mode = False
        self.held_keys = set()
        self.numeric = None

        QtWidgets.QApplication.instance().setStyleSheet(stylesheet(GLOBAL_MODE))
        self.build_chrome()
        self.build_editor_nodes()
        self.properties.refresh()
        self.aim_camera()

        QtWidgets.QApplication.instance().installEventFilter(self)
        self.timer = QtCore.QTimer(self)
        self.timer.timeout.connect(self.frame)
        self.timer.start(FRAME_MS)

    # ---- chrome ---------------------------------------------------------
    def build_chrome(self) -> None:
        bar = self.menuBar()
        for label in ("File", "Edit", "Configure", "Tools", "Help"):
            bar.addMenu(label)
        bar.actions()[0].menu().addAction("New", self.new_scene)
        bar.actions()[0].menu().addAction("Open project…", self.open_project)
        bar.actions()[0].menu().addAction("Save project…", self.save_project)
        bar.actions()[0].menu().addSeparator()
        bar.actions()[0].menu().addAction("Quit", self.close)
        bar.actions()[1].menu().addAction("Duplicate", self.copy_node)
        bar.actions()[1].menu().addAction("Delete", self.delete_node)
        bar.actions()[1].menu().addAction("Clear selection", self.clear_selection)
        bar.actions()[2].menu().addAction("Theme", self.toggle_theme)
        bar.actions()[3].menu().addAction("Command palette…", self.command_palette)
        bar.actions()[4].menu().addAction("About", self.about)

        strip = QtWidgets.QWidget()
        row = QtWidgets.QHBoxLayout(strip)
        row.setContentsMargins(6, 2, 6, 2)
        row.setSpacing(2)
        self.mode_tabs = {}
        for name in ("Build", "Code"):
            button = QtWidgets.QToolButton()
            button.setText(name)
            button.setObjectName("modeTab")
            button.setCheckable(True)
            button.setChecked(name == "Build")
            button.clicked.connect(lambda _c=False, n=name: self.select_mode(n))
            row.addWidget(button)
            self.mode_tabs[name] = button
        row.addStretch(1)
        self.stats = QtWidgets.QLabel("")
        self.stats.setObjectName("secondary")
        row.addWidget(self.stats)
        row.addSpacing(12)
        self.theme_button = ThemeButton(self)
        row.addWidget(QtWidgets.QLabel("Theme"))
        row.addWidget(self.theme_button)

        self.pages = QtWidgets.QStackedWidget()
        self.pages.addWidget(self.build_viewport_page())
        self.pages.addWidget(self.build_code_page())

        central = QtWidgets.QWidget()
        layout = QtWidgets.QVBoxLayout(central)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(strip)
        layout.addWidget(self.pages)
        self.setCentralWidget(central)

        self.status = QtWidgets.QLabel(self.adapter)
        self.mark = QtWidgets.QLabel("")
        self.statusBar().addWidget(self.status, 1)
        self.statusBar().addPermanentWidget(self.mark)

    def build_viewport_overlays(self) -> None:
        self.pill = QtWidgets.QLabel("OBJECT", self.viewport)
        self.pill.setObjectName("viewPill")
        self.pill.move(10, 8)
        self.readout = QtWidgets.QLabel("Z-UP", self.viewport)
        self.readout.setObjectName("cameraReadout")
        self.caption = QtWidgets.QLabel(
            "RMB orbit  ·  Shift+RMB pan  ·  Wheel zoom  ·  Shift+` fly",
            self.viewport,
        )
        self.caption.setObjectName("shortcutCaption")

    def position_viewport_overlays(self) -> None:
        self.readout.move(max(0, self.viewport.width() - 150), 8)
        self.caption.move(10, max(0, self.viewport.height() - 28))

    def build_viewport_page(self) -> QtWidgets.QWidget:
        page = QtWidgets.QWidget()
        layout = QtWidgets.QHBoxLayout(page)
        layout.setContentsMargins(0, 0, 0, 0)

        left = QtWidgets.QSplitter(Qt.Orientation.Vertical)
        self.viewport = Viewport(self)
        self.viewport.setObjectName("viewport")
        self.viewport.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.viewport.setMinimumWidth(520)
        self.build_viewport_overlays()
        left.addWidget(self.viewport)
        dock = QtWidgets.QTabWidget()
        dock.setObjectName("dock")
        self.output = Output()
        self.output.setObjectName("output")
        self.usage = Usage()
        dock.addTab(self.output, "Output")
        dock.addTab(self.usage, "Usage")
        dock.setFixedHeight(170)
        left.addWidget(dock)
        left.setStretchFactor(0, 72)
        left.setStretchFactor(1, 28)
        layout.addWidget(left, 72)

        right = QtWidgets.QSplitter(Qt.Orientation.Vertical)
        right.setFixedWidth(380)
        scene_view = SceneView(self.project_root, self.pick_path)
        self.scene_view = scene_view
        scene_view.setObjectName("scenePanel")
        right.addWidget(scene_view)
        props = QtWidgets.QWidget()
        props.setObjectName("properties")
        prop_layout = QtWidgets.QVBoxLayout(props)
        prop_layout.setContentsMargins(0, 0, 0, 0)
        selector_row = QtWidgets.QHBoxLayout()
        self.side_tab_icon = QtWidgets.QLabel()
        self.side_tab_label = QtWidgets.QLabel("Scene")
        self.side_tab_label.setObjectName("sectionTitle")
        selector_row.addWidget(self.side_tab_icon)
        selector_row.addWidget(self.side_tab_label)
        selector_row.addStretch(1)
        prop_layout.addLayout(selector_row)
        self.properties = Properties(self)
        prop_layout.addWidget(self.properties)
        right.addWidget(props)
        right.setStretchFactor(0, 42)
        right.setStretchFactor(1, 58)
        layout.addWidget(right, 28)
        return page

    def build_file_info(self) -> QtWidgets.QWidget:
        widget = QtWidgets.QWidget()
        widget.setObjectName("rightWindow")
        form = QtWidgets.QFormLayout(widget)
        form.setContentsMargins(12, 10, 12, 10)
        form.setSpacing(6)
        entries = (
            ("Project", self.project_root.name),
            ("Root", str(self.project_root)),
            ("Engine", carbine.__version__),
            ("Adapter", self.adapter),
            ("Nodes", str(carbine.scene.nodeCount)),
        )
        for label, value in entries:
            name = QtWidgets.QLabel(label)
            name.setObjectName("secondary")
            text = QtWidgets.QLabel(value)
            text.setObjectName("unit")
            text.setWordWrap(True)
            form.addRow(name, text)
        return widget

    def build_code_page(self) -> QtWidgets.QWidget:
        page = QtWidgets.QWidget()
        layout = QtWidgets.QVBoxLayout(page)
        layout.setContentsMargins(0, 0, 0, 0)
        top = QtWidgets.QSplitter(Qt.Orientation.Horizontal)
        left = QtWidgets.QSplitter(Qt.Orientation.Vertical)
        self.code_scene = SceneView(self.project_root, self.pick_path)
        self.code_scene.setObjectName("scenePanel")
        self.code_scene.setMinimumWidth(260)
        left.addWidget(self.code_scene)
        left.addWidget(self.build_file_info())
        left.setStretchFactor(0, 68)
        left.setStretchFactor(1, 32)
        top.addWidget(left)
        self.konsole = KonsolePane(str(self.project_root))
        self.konsole.setObjectName("codePanel")
        if not self.konsole.embedded:
            self.konsole.host.hide()
            fallback = Terminal(self)
            fallback.setObjectName("codePanel")
            self.konsole.layout().addWidget(fallback)
            self.konsole.fallback = fallback
        top.addWidget(self.konsole)
        top.setStretchFactor(0, 22)
        top.setStretchFactor(1, 78)
        layout.addWidget(top, 68)
        dock = QtWidgets.QTabWidget()
        dock.setObjectName("dock")
        self.code_dock = dock
        self.code_repl = Repl(self)
        self.code_repl.setObjectName("codePanel")
        self.code_output = Output()
        self.code_output.setObjectName("output")
        dock.addTab(self.code_repl, "REPL")
        dock.addTab(self.code_output, "Output")
        dock.setFixedHeight(190)
        layout.addWidget(dock, 32)
        return page

    def pick_path(self, path: str, name: str | None = None,
                  kind: str | None = None, open_: bool = False) -> None:
        if open_:
            self.open_in_code(path)
            return
        name = name or Path(path).stem
        for node in self.all_nodes():
            if node.name == name:
                self.select_node(node)
                return
        self.clear_selection()

    def all_nodes(self):
        def walk(node):
            yield node
            for child in getattr(node, "children", []):
                yield from walk(child)
        for root in carbine.objects():
            yield from walk(root)

    def update_focus_borders(self) -> None:
        focused = self.focusWidget()
        panes = [
            getattr(self, "viewport", None),
            getattr(self, "properties", None),
            getattr(self, "code_scene", None),
            getattr(self, "konsole", None),
        ]
        for pane in panes:
            if pane is None:
                continue
            active = pane is focused or pane.isAncestorOf(focused)
            if pane.property("kbFocus") != active:
                pane.setProperty("kbFocus", active)
                pane.style().polish(pane)

    def current_code_editor(self) -> CodeEditor | None:
        dock = getattr(self, "code_dock", None)
        if dock is None:
            return None
        widget = dock.currentWidget()
        return widget if isinstance(widget, CodeEditor) else None

    def open_in_code(self, path: str) -> None:
        """Open a clicked file in Enginebay's Code workspace."""
        self.select_mode("Code")
        dock = self.code_dock
        for index in range(dock.count()):
            if dock.widget(index).property("filePath") == path:
                dock.setCurrentIndex(index)
                return
        editor = CodeEditor(path)
        editor.setProperty("filePath", path)
        dock.addTab(editor, Path(path).name)
        dock.setCurrentWidget(editor)

    def import_blend_dialog(self, path: str | None = None) -> None:
        if path is None:
            path, _ = QtWidgets.QFileDialog.getOpenFileName(
                self, "Import Blender scene", str(Path.home()), "Blender (*.blend)"
            )
        if not path:
            return
        try:
            names = carbine.blendObjects(path)
        except (ValueError, RuntimeError) as error:
            QtWidgets.QMessageBox.warning(self, "Enginebay", str(error))
            return
        choices = ["all"] + names
        choice, accepted = QtWidgets.QInputDialog.getItem(
            self, "Import Blender", "Object:", choices, 0, False
        )
        if not accepted or not choice:
            return
        try:
            result = carbine.importBlend(path, object=choice)
        except (ValueError, RuntimeError) as error:
            QtWidgets.QMessageBox.warning(self, "Enginebay", str(error))
            return
        created = result if isinstance(result, list) else [result]
        if created:
            self.select_node(created[0])
        for view in (getattr(self, "scene_view", None), getattr(self, "code_scene", None)):
            if view is not None:
                view.refresh()
        self.log(f"Imported {len(created)} Blender object(s)", "success")

    def import_file(self, path: str | None = None) -> None:
        if path is None:
            path, _ = QtWidgets.QFileDialog.getOpenFileName(
                self, "Import file", str(Path.home())
            )
        if not path:
            return
        source = Path(path)
        destination = self.project_root / source.name
        try:
            shutil.copy2(source, destination)
        except OSError as error:
            QtWidgets.QMessageBox.warning(self, "Enginebay", str(error))
            return
        suffix = source.suffix.lower()
        node = None
        if suffix == ".glb":
            node = carbine.new("model", name=source.stem)
            node.model = str(destination)
        elif suffix == ".mp4":
            node = carbine.new("Video", name=source.stem)
            node.source = str(destination)
        elif suffix in (".wav", ".mp3"):
            node = carbine.new("Sound", name=source.stem)
            node.source = str(destination)
        elif suffix in (".ktx2", ".png", ".jpg", ".jpeg", ".webp", ".tga", ".bmp"):
            node = carbine.new("cube", name=source.stem)
            node.texture = str(destination)
        if node is not None:
            self.select_node(node)
        for view in (getattr(self, "scene_view", None), getattr(self, "code_scene", None)):
            if view is not None:
                view.refresh()
        self.log(f"Imported {destination.name}", "success")

    def about(self) -> None:
        QtWidgets.QMessageBox.information(
            self, "Enginebay", "Carbine Enginebay — built with Carbine's own Python API."
        )

    # ---- loop -----------------------------------------------------------
    def frame(self) -> None:
        if self.dirty_props:
            self.properties.refresh()
        self.dirty_props = False
        self.fly_step()
        carbine.render()
        self.viewport.set_frame(carbine.readPixels())
        self.viewport.update()
        self.usage.refresh()
        self.mark.setText(f"{carbine.fps:.0f} fps | {carbine.clock.elapsed:.1f}s")
        self.stats.setText(f"{carbine.scene.nodeCount} nodes  ·  {carbine.fps:.0f} fps")
        label = "FLY  ·  WASD + MOUSE" if self.fly_mode else (
            f"{self.selected.name.upper()}  ·  G R S"
            if self.selected is not None and hasattr(self.selected, "name")
            else "OBJECT  ·  G R S"
        )
        self.pill.setText(label)
        self.readout.setText(
            f"Z-UP  ·  {carbine.camera().mode.upper()}  ·  {self.orbit['distance']:.0f}m"
        )
        self.update_focus_borders()

    # ---- verbs ----------------------------------------------------------
    def log(self, message: str, kind: str = "normal") -> None:
        self.output.write(message, kind)
        if hasattr(self, "code_output"):
            self.code_output.write(message, kind)

    def select_node(self, node) -> None:
        self.selected = node
        self.dirty_tree = self.dirty_props = True

    def clear_selection(self) -> None:
        self.select_node(None)

    def select_all(self) -> None:
        roots = carbine.objects()
        self.select_node(roots[0] if roots else None)

    def add_kind(self, kind: str) -> None:
        node = carbine.new(kind)
        self.log(f"Added {kind}: {node.name}", "success")
        self.select_node(node)

    def add_node(self) -> None:
        self.add_kind("cube")

    def copy_node(self) -> None:
        if self.selected is not None:
            copy = carbine.duplicate(self.selected)[0]
            self.log(f"Duplicated {self.selected.name} -> {copy.name}", "success")
            self.select_node(copy)

    def delete_node(self) -> None:
        if self.selected is not None:
            name = self.selected.name
            self.selected.destroy()
            self.log(f"Deleted {name}")
            self.clear_selection()

    def new_scene(self) -> None:
        carbine.destroy("all")
        carbine.new("World")
        self.build_editor_nodes()
        self.project = None
        self.status.setText(f"{self.adapter} | no project")
        self.log("New scene")
        self.clear_selection()

    def save_project(self) -> None:
        folder, _ = QtWidgets.QFileDialog.getSaveFileName(self, "Save project folder")
        if not folder:
            return
        self.destroy_editor_nodes()
        try:
            self.project = carbine.saveProject(folder)
        except Exception as error:
            self.build_editor_nodes()
            QtWidgets.QMessageBox.warning(self, "Enginebay", str(error))
            return
        self.build_editor_nodes()
        self.log(f"Saved {self.project}", "success")
        self.status.setText(f"{self.adapter} | {self.project}")

    def open_project(self) -> None:
        folder = QtWidgets.QFileDialog.getExistingDirectory(self, "Open project folder")
        if not folder:
            return
        try:
            carbine.loadProject(folder)
            self.build_editor_nodes()
        except Exception as error:
            QtWidgets.QMessageBox.warning(self, "Enginebay", str(error))
            return
        self.project = folder
        self.log(f"Opened {folder}", "success")
        self.status.setText(f"{self.adapter} | {folder}")
        self.clear_selection()

    def select_mode(self, name: str) -> None:
        for key, button in self.mode_tabs.items():
            button.setChecked(key == name)
        self.pages.setCurrentIndex(0 if name == "Build" else 1)
        self.log(f"Workspace: {name}")

    def select_side_panel(self, name: str) -> None:
        tab = {"Properties": "Scene", "Procedural": "World",
               "Modifiers": "Physics", "etc.": "Render"}.get(name, "Scene")
        self.properties.select_tab(tab)

    def toggle_play(self) -> None:
        self.player.enabled = not self.player.enabled
        self.log("Play" if self.player.enabled else "Stop",
                 "success" if self.player.enabled else "normal")
        self.mark.setText("playing" if self.player.enabled else "")

    # ---- editor-only scene furniture ------------------------------------
    def destroy_editor_nodes(self) -> None:
        for node in carbine.objects():
            if node.name.startswith("__EB_"):
                node.destroy()

    def build_editor_nodes(self) -> None:
        self.destroy_editor_nodes()
        z = carbine.groundHeight + 0.02
        for i in range(-20, 21, 2):
            for axis in ("x", "y"):
                line = carbine.new("cube", name=f"__EB_Grid_{axis}_{i}")
                line.position = (i, 0, z) if axis == "x" else (0, i, z)
                line.scale = (0.025, 40, 0.01) if axis == "x" else (40, 0.025, 0.01)
                line.color = "#667085"
                line.transparent = 90
                line.anchored = True
                line.collision = False
        self.outline_nodes = []

    def toggle_fly(self) -> None:
        self.fly_mode = not self.fly_mode
        self.held_keys.clear()
        if self.fly_mode:
            self.viewport.setFocus()
            self.log("Fly mode: click viewport to lock, WASD + mouse to fly, Esc to exit", "warning")
        else:
            self.viewport.mouse_locked = False
            self.viewport.unsetCursor()
            self.log("Fly mode off", "warning")

    def fly_step(self) -> None:
        if not self.fly_mode or not self.held_keys:
            return
        position, forward, right, _up = self.camera_basis()
        speed = 3.5 * max(carbine.dt(), 0.001)
        forward_part = 0.0
        right_part = 0.0
        if Qt.Key.Key_W in self.held_keys:
            forward_part += speed
        if Qt.Key.Key_S in self.held_keys:
            forward_part -= speed
        if Qt.Key.Key_D in self.held_keys:
            right_part += speed
        if Qt.Key.Key_A in self.held_keys:
            right_part -= speed
        self.focus = tuple(
            self.focus[i] + forward[i] * forward_part + right[i] * right_part
            for i in range(3)
        )
        self.aim_camera()

    def show_numeric(self, first: str) -> None:
        if self.numeric is None:
            self.numeric = QtWidgets.QLineEdit(self.viewport)
            self.numeric.setObjectName("numericEntry")
            self.numeric.returnPressed.connect(self.commit_numeric)
        self.numeric.setGeometry(12, self.viewport.height() - 44, 160, 28)
        self.numeric.setText(first)
        self.numeric.show()
        self.numeric.setFocus()

    def commit_numeric(self) -> None:
        if self.numeric is None or self.transform is None:
            return
        try:
            value = float(self.numeric.text())
        except ValueError:
            self.numeric.hide()
            return
        node = self.transform["node"]
        axis = self.transform.get("axis") or "x"
        index = "xyz".index(axis)
        mode = self.transform["mode"]
        if mode == "move":
            current = list(vec_tuple(node.position))
            current[index] = value
            node.position = tuple(current)
        elif mode == "rotate":
            current = list(vec_tuple(node.rotationEuler))
            current[index] = value
            node.rotationEuler = tuple(current)
        elif mode == "scale":
            current = list(vec_tuple(node.size))
            current[index] = value
            node.size = tuple(current)
        carbine.step(0)
        self.numeric.hide()
        self.confirm_transform()
        self.log(f"{mode.title()} {axis} = {value}", "success")

    # ---- camera ---------------------------------------------------------
    def reset_view(self) -> None:
        self.orbit = {"yaw": 35.0, "pitch": 18.0, "distance": 18.0}
        self.focus = (0.0, 0.0, 0.0)
        self.aim_camera()

    def aim_camera(self) -> None:
        yaw = math.radians(self.orbit["yaw"])
        pitch = math.radians(self.orbit["pitch"])
        distance = self.orbit["distance"]
        carbine.camera().position = (
            self.focus[0] + distance * math.cos(pitch) * math.cos(yaw),
            self.focus[1] + distance * math.cos(pitch) * math.sin(yaw),
            self.focus[2] + distance * math.sin(pitch),
        )
        carbine.camera().lookAt(self.focus)

    def orbit_drag(self, dx, dy, shifted) -> None:
        if shifted:
            scale = self.orbit["distance"] * 0.004
            yaw = math.radians(self.orbit["yaw"])
            self.focus = (
                self.focus[0] - math.sin(yaw) * dx * scale,
                self.focus[1] + math.cos(yaw) * dx * scale,
                self.focus[2] + dy * scale,
            )
        else:
            self.orbit["yaw"] = (self.orbit["yaw"] - dx * 0.5) % 360.0
            self.orbit["pitch"] = max(-85.0, min(85.0, self.orbit["pitch"] + dy * 0.5))
        self.aim_camera()

    def fly_rotate(self, dx: float, dy: float) -> None:
        """Gentler mouse rotation while flying, separate from orbit dragging."""
        self.orbit["yaw"] = (self.orbit["yaw"] - dx * 0.12) % 360.0
        self.orbit["pitch"] = max(-85.0, min(85.0, self.orbit["pitch"] + dy * 0.12))
        self.aim_camera()

    def zoom_step(self, steps: int) -> None:
        self.orbit["distance"] = max(1.5, min(200.0, self.orbit["distance"] + steps))
        self.aim_camera()

    # ---- picking and transforms ----------------------------------------
    def project_point(self, point) -> tuple[float, float] | None:
        position, forward, right, up = self.camera_basis()
        relative = sub(point, position)
        depth = dot(relative, forward)
        if depth <= 0.0:
            return None
        width = max(self.viewport.width(), 1)
        height = max(self.viewport.height(), 1)
        half_fov = math.tan(math.radians(carbine.camera().fov) * 0.5)
        x = width * 0.5 + dot(relative, right) / (depth * half_fov) * height * 0.5
        y = height * 0.5 - dot(relative, up) / (depth * half_fov) * height * 0.5
        return x, y

    def camera_basis(self):
        camera = carbine.camera()
        position = vec_tuple(camera.position)
        target = vec_tuple(camera.target)
        forward = normalize(sub(target, position))
        right = normalize(cross(forward, (0.0, 0.0, 1.0)))
        up = normalize(cross(right, forward))
        return position, forward, right, up

    def depth_of(self, point) -> float:
        position, forward, _right, _up = self.camera_basis()
        return max(1.0, dot(sub(point, position), forward))

    def screen_scale(self, depth: float) -> float:
        height = max(self.viewport.height(), 1)
        return 2.0 * math.tan(math.radians(carbine.camera().fov) * 0.5) * depth / height

    def pick_at(self, x: int, y: int):
        position, forward, right, up = self.camera_basis()
        width, height = max(self.viewport.width(), 1), max(self.viewport.height(), 1)
        half_fov = math.tan(math.radians(carbine.camera().fov) * 0.5)
        best, best_depth = None, float("inf")

        def walk(node):
            nonlocal best, best_depth
            if not hasattr(node, "position") or node.name.startswith("__EB_"):
                return
            point = vec_tuple(node.position)
            depth = dot(sub(point, position), forward)
            if depth <= 0.0 or depth >= best_depth:
                return
            sx = width * 0.5 + dot(sub(point, position), right) / (depth * half_fov) * height * 0.5
            sy = height * 0.5 - dot(sub(point, position), up) / (depth * half_fov) * height * 0.5
            reach = 14.0
            if hasattr(node, "size"):
                reach = max(14.0, max(vec_tuple(node.size)) * 0.5 / (depth * half_fov) * height * 0.5)
            if math.hypot(x - sx, y - sy) <= reach:
                best, best_depth = node, depth
            for child in getattr(node, "children", []):
                walk(child)

        for root in carbine.objects():
            walk(root)
        return best

    def viewport_press(self, x: int, y: int) -> None:
        self.viewport.setFocus()
        if self.fly_mode:
            if not self.viewport.mouse_locked:
                self.viewport.mouse_locked = True
                self.viewport.setCursor(Qt.CursorShape.BlankCursor)
                centre = self.viewport.rect().center()
                self.viewport.last_pointer = centre
                QtGui.QCursor.setPos(self.viewport.mapToGlobal(centre))
            return
        if self.transform:
            self.confirm_transform()
            return
        node = self.pick_at(x, y)
        self.select_node(node)

    def viewport_move(self, x: int, y: int) -> None:
        if self.transform:
            self.apply_transform(x, y)
            return
    def snap_position(self, node, threshold: float = 0.35) -> bool:
        """Snap a dragged body's faces onto nearby bodies' faces."""
        if not hasattr(node, "position") or not hasattr(node, "size"):
            return False
        position = list(vec_tuple(node.position))
        size = vec_tuple(node.size)
        own = {id(c) for c in self._descendants(node)}
        best = None

        for other in self.all_nodes():
            if other is node or id(other) in own:
                continue
            if other.name.startswith("__EB_") or not hasattr(other, "position") or not hasattr(other, "size"):
                continue
            other_position = vec_tuple(other.position)
            other_size = vec_tuple(other.size)
            for axis in range(3):
                others = [i for i in range(3) if i != axis]
                if any(
                    abs(position[i] - other_position[i])
                    > (size[i] + other_size[i]) * 0.5 + threshold
                    for i in others
                ):
                    continue
                my_low, my_high = position[axis] - size[axis] * 0.5, position[axis] + size[axis] * 0.5
                their_low = other_position[axis] - other_size[axis] * 0.5
                their_high = other_position[axis] + other_size[axis] * 0.5
                for delta in (their_low - my_high, their_high - my_low):
                    if abs(delta) <= threshold and (best is None or abs(delta) < abs(best[0])):
                        best = (delta, axis, other.name)

        if best is None:
            return False
        delta, axis, name = best
        position[axis] += delta
        node.position = tuple(position)
        carbine.step(0)
        self.log(f"Snapped {node.name} to {name}", "success")
        return True

    def _descendants(self, node):
        for child in getattr(node, "children", []):
            yield child
            yield from self._descendants(child)

    def start_transform(self, mode: str) -> None:
        if self.selected is None:
            self.log("Nothing selected", "warning")
            return
        node = self.selected
        value = vec_tuple(node.position)
        self.transform = {
            "mode": mode, "node": node, "position": value,
            "rotation": vec_tuple(getattr(node, "rotationEuler", (0, 0, 0))),
            "size": vec_tuple(getattr(node, "size", (1, 1, 1))),
            "mouse": (QtGui.QCursor.pos().x(), QtGui.QCursor.pos().y()),
            "basis": self.camera_basis(), "depth": self.depth_of(value),
            "axis": None,
        }
        self.log(f"{mode.title()}: X/Y/Z axis lock, type a number, click to confirm, Esc to cancel", "warning")

    def apply_transform(self, x: int, y: int) -> None:
        transform = self.transform
        node = transform["node"]
        dx = x - transform["mouse"][0]
        dy = y - transform["mouse"][1]
        axis = transform.get("axis")
        if transform["mode"] == "move":
            _position, _forward, right, up = transform["basis"]
            scale = self.screen_scale(transform["depth"])
            start = list(transform["position"])
            if axis:
                index = "xyz".index(axis)
                start[index] += (dx - dy) * scale
            else:
                for i in range(3):
                    start[i] += right[i] * dx * scale - up[i] * dy * scale
            node.position = tuple(start)
        elif transform["mode"] == "rotate":
            base = list(transform["rotation"])
            if axis:
                index = "xyz".index(axis)
                base[index] += (dx - dy) * 0.5
            else:
                base[2] += dx * 0.5
            node.rotationEuler = tuple(base)
        elif transform["mode"] == "scale":
            base = list(transform["size"])
            factor = max(0.05, 1.0 + (dx - dy) * 0.01)
            if axis:
                index = "xyz".index(axis)
                base[index] = max(0.01, base[index] * factor)
            else:
                base = [max(0.01, value * factor) for value in base]
            node.size = tuple(base)
        carbine.step(0)
        if transform["mode"] == "move":
            self.snap_position(node)

    def cancel_transform(self) -> None:
        transform = self.transform
        self.transform = None
        self.drag_object = None
        if not transform:
            self.viewport.update()
            return
        self.viewport.update()
        node = transform["node"]
        node.position = transform["position"]
        if hasattr(node, "rotationEuler"):
            node.rotationEuler = transform["rotation"]
        if hasattr(node, "size"):
            node.size = transform["size"]
        self.log("Cancelled", "warning")

    def confirm_transform(self) -> None:
        if self.transform:
            self.log("Transform applied", "success")
        self.viewport.update()
        self.transform = None
        self.drag_object = None

    def focus_selection(self) -> None:
        if self.selected is not None and hasattr(self.selected, "position"):
            self.focus = vec_tuple(self.selected.position)
            self.aim_camera()

    # ---- theme ----------------------------------------------------------
    def toggle_theme(self) -> None:
        global GLOBAL_MODE
        target = "dark" if GLOBAL_MODE == "light" else "light"
        start = 1.0 if target == "dark" else 0.0
        end = 1.0 - start
        button = self.theme_button
        centre = button.mapTo(self, QtCore.QPoint(button.width() // 2, button.height() // 2))
        reach = max(
            math.hypot(centre.x(), centre.y()),
            math.hypot(self.width() - centre.x(), centre.y()),
            math.hypot(centre.x(), self.height() - centre.y()),
            math.hypot(self.width() - centre.x(), self.height() - centre.y()),
        ) + 4
        reveal = Reveal(self.centralWidget(), centre.x(), centre.y(), reach,
                        PALETTES[target]["PANEL"])
        reveal.show()
        reveal.raise_()
        animation = QtCore.QPropertyAnimation(reveal, b"progress", self)
        animation.setDuration(330)
        animation.setStartValue(0.0)
        animation.setEndValue(1.0)
        animation.setEasingCurve(QtCore.QEasingCurve.Type.InOutCubic)
        animation.valueChanged.connect(
            lambda value: self.theme_button.set_progress(start + (end - start) * value)
        )

        def finish():
            global GLOBAL_MODE
            GLOBAL_MODE = target
            QtWidgets.QApplication.instance().setStyleSheet(stylesheet(target))
            self.log(f"Theme: {target}")
            self.theme_button.set_progress(1.0 if target == "light" else 0.0)
            reveal.deleteLater()

        animation.finished.connect(finish)
        animation.start()

    # ---- keyboard -------------------------------------------------------
    def eventFilter(self, obj, event) -> bool:
        if event.type() == QtCore.QEvent.Type.KeyRelease:
            self.held_keys.discard(event.key())
            return False
        if event.type() != QtCore.QEvent.Type.KeyPress:
            return False
        # A popup menu or dialog owns the keyboard. Global editor shortcuts must
        # not delete objects or start transforms while the user is choosing.
        if any(
            isinstance(top, (QtWidgets.QMenu, QtWidgets.QDialog)) and top.isVisible()
            for top in QtWidgets.QApplication.topLevelWidgets()
        ):
            return False
        focus = self.focusWidget()
        typing = isinstance(focus, (QtWidgets.QLineEdit, QtWidgets.QPlainTextEdit, QtWidgets.QTextEdit))
        key = event.key()
        if typing and key not in (Qt.Key.Key_Escape, Qt.Key.Key_F3, Qt.Key.Key_F5):
            return False
        modifiers = event.modifiers()
        control = bool(modifiers & Qt.KeyboardModifier.ControlModifier)
        shift = bool(modifiers & Qt.KeyboardModifier.ShiftModifier)

        # Shift + ` toggles free-flight; the backtick arrives as either key.
        if shift and (
            key in (Qt.Key.Key_QuoteLeft, Qt.Key.Key_AsciiTilde)
            or event.text() in ("~", "`")
        ):
            self.toggle_fly()
            return True
        if self.fly_mode and key in (Qt.Key.Key_W, Qt.Key.Key_A,
                                      Qt.Key.Key_S, Qt.Key.Key_D):
            self.held_keys.add(key)
            return True

        if key == Qt.Key.Key_F3:
            self.command_palette(); return True
        if key == Qt.Key.Key_F5:
            self.toggle_play(); return True
        if key == Qt.Key.Key_Escape:
            if self.numeric is not None:
                self.numeric.hide()
            if self.fly_mode:
                self.toggle_fly()
            self.cancel_transform(); self.clear_selection(); return True
        if control and key == Qt.Key.Key_S:
            editor = self.current_code_editor()
            if editor is not None:
                editor.save()
                self.log(f"Saved {editor.path.name}", "success")
            else:
                self.save_project()
            return True
        if control and key == Qt.Key.Key_O:
            self.open_project(); return True
        if control and key == Qt.Key.Key_N:
            self.new_scene(); return True
        if shift and key == Qt.Key.Key_A:
            self.add_menu()
            return True

        # With the viewport focused, 1..5 switch the Right Window panel.
        focus = self.focusWidget()
        if (
            not self.player.enabled and self.transform is None and not self.fly_mode
            and (focus is self.viewport or self.viewport.isAncestorOf(focus))
        ):
            tab = {
                Qt.Key.Key_1: "Scene", Qt.Key.Key_2: "Object",
                Qt.Key.Key_3: "Physics", Qt.Key.Key_4: "World",
                Qt.Key.Key_5: "Render",
            }.get(key)
            if tab:
                self.properties.select_tab(tab)
                self.log(f"Panel: {tab}")
                return True

        # Modal transforms own X/Y/Z and numeric typing while active.
        if self.transform is not None:
            if key in (Qt.Key.Key_X, Qt.Key.Key_Y, Qt.Key.Key_Z):
                axis = chr(key)
                self.transform["axis"] = axis.lower()
                self.viewport.update()
                self.log(f"Axis locked: {axis}", "warning")
                return True
            if key in (Qt.Key.Key_Period, Qt.Key.Key_Minus) or Qt.Key.Key_0 <= key <= Qt.Key.Key_9:
                text = event.text()
                if text:
                    self.show_numeric(text)
                    return True
            if key == Qt.Key.Key_Return:
                self.confirm_transform()
                return True

        if self.player.enabled and key in (Qt.Key.Key_1, Qt.Key.Key_3):
            self.player.mode = "first" if key == Qt.Key.Key_1 else "third"
            return True
        if key == Qt.Key.Key_G:
            self.start_transform("move"); return True
        if key == Qt.Key.Key_R:
            self.start_transform("rotate"); return True
        if key == Qt.Key.Key_S and not control:
            self.start_transform("scale"); return True
        if key in (Qt.Key.Key_X, Qt.Key.Key_Delete):
            self.delete_node(); return True
        if key == Qt.Key.Key_A and not control:
            self.select_all(); return True
        if key == Qt.Key.Key_F:
            self.focus_selection(); return True
        if key == Qt.Key.Key_Home:
            self.reset_view(); return True
        return False

    def add_text_file(self, suffix: str, content: str) -> None:
        index = 1
        while True:
            name = f"Untitled{index}{suffix}"
            path = self.project_root / name
            if not path.exists():
                break
            index += 1
        path.write_text(content, encoding="utf-8")
        self.log(f"Created {path.name}", "success")

    def build_add_menu(self) -> QtWidgets.QMenu:
        """The Blender-style Add menu; kept separate so it can be inspected."""
        menu = QtWidgets.QMenu(self)
        menu.setObjectName("addMenu")
        ink = palette(GLOBAL_MODE)["TEXT"]

        icon_for = {
            "cube": "cube", "plane": "frame", "sphere": "cube",
            "rectangle": "frame", "light": "frame", "model": "cube",
            "vehicle": "cube", "terrain": "cube", "sound": "sound",
            "video": "video", "world": "folder",
        }
        objects = menu.addMenu(symbol_icon("cube", ink), "Object")
        for kind in KINDS:
            objects.addAction(
                symbol_icon(icon_for.get(kind, "cube"), ink),
                kind[0].upper() + kind[1:],
                lambda k=kind: self.add_kind(k),
            )

        text = menu.addMenu(symbol_icon("txt", ink), "Text File")
        for suffix, label, content in (
            (".py", "Python", "# New Carbine script\nimport carbine\n"),
            (".md", "Markdown", "# Untitled\n"),
            (".txt", "Text", ""),
        ):
            colour = palette(GLOBAL_MODE)["CODE_ACCENT"] if suffix == ".md" else "#E5C07B"
            text.addAction(
                symbol_icon(suffix.lstrip("."), colour),
                label,
                lambda s=suffix, c=content: self.add_text_file(s, c),
            )

        return menu

    def add_menu(self) -> None:
        """Pop the Add menu at the pointer, no separate dialog window."""
        self.build_add_menu().exec(QtGui.QCursor.pos())

    def command_palette(self) -> None:
        commands = {
            "Add Cube": lambda: self.add_kind("cube"),
            "Add Sphere": lambda: self.add_kind("sphere"),
            "Add Light": lambda: self.add_kind("light"),
            "Delete Selected": self.delete_node,
            "Duplicate Selected": self.copy_node,
            "Frame Selected": self.focus_selection,
            "Reset View": self.reset_view,
            "Play / Stop": self.toggle_play,
            "Toggle Theme": self.toggle_theme,
            "New Scene": self.new_scene,
            "Save Project": self.save_project,
            "Open Project": self.open_project,
            "Nick Eh 30": lambda: self.log(carbine.nick(), "success"),
        }
        Picker(self, "Commands", list(commands), lambda name: commands[name]()).exec()

    def refresh_props(self) -> None:
        self.properties.refresh()

    def closeEvent(self, event) -> None:
        self.timer.stop()
        fallback = getattr(self.konsole, "fallback", None) if hasattr(self, "konsole") else None
        if fallback is not None:
            fallback.shutdown()
        carbine.end()
        super().closeEvent(event)


def main() -> None:
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication(sys.argv)
    window = Enginebay()
    window.show()
    app.exec()


if __name__ == "__main__":
    main()
