"""Enginebay'N3 widgets: viewport, scene, properties and dock panels."""

from __future__ import annotations

import code
import contextlib
import fcntl
import io
import os
import pty
import re
import struct
import subprocess
import sys
import termios
import time
from pathlib import Path

import carbine
from PySide6 import QtCore, QtGui, QtWidgets

from . import enginebay_style as style

Qt = QtCore.Qt

TEXT_SUFFIXES = {".py", ".md", ".txt", ".ron"}
ASSET_SUFFIXES = {
    ".glb", ".ktx2", ".png", ".jpg", ".jpeg", ".webp", ".mp4", ".wav",
    ".mp3", ".blend",
}


def vec(value) -> tuple[float, float, float]:
    return (value.x, value.y, value.z)


def hex_of(value) -> str:
    return style.hex_color(value)


def supports(node, attr: str) -> bool:
    """Role knobs raise on the wrong node kind; never let that escape a panel."""
    if node is None:
        return False
    try:
        getattr(node, attr)
        return True
    except Exception:
        return False


def object_meta(path: Path) -> tuple[str, str]:
    text = path.read_text(encoding="utf-8")
    name = re.search(r'name:\s*"([^"]+)"', text)
    kind = re.search(r'kind:\s*"([^"]+)"', text)
    return name.group(1) if name else path.parent.name, kind.group(1) if kind else "cube"


def symbol_for(path: Path) -> str:
    if path.is_dir():
        doc = path / "object.ron"
        if doc.is_file():
            kind = object_meta(doc)[1]
            if kind in ("video", "sound"):
                return kind
            if kind == "light":
                return "light"
            if kind == "terrain":
                return "terrain"
            return "cube"
        return "folder"
    return {
        ".glb": "cube", ".ktx2": "frame", ".png": "frame", ".jpg": "frame",
        ".jpeg": "frame", ".webp": "frame", ".mp4": "video",
        ".wav": "sound", ".mp3": "sound", ".py": "py", ".txt": "txt",
        ".md": "md", ".ron": "ron", ".blend": "import-blend",
        ".svg": "image",
    }.get(path.suffix.lower(), "file")


class NumberField(QtWidgets.QLineEdit):
    """Scrubbable, right-aligned monospace number field."""

    def __init__(self, value: float, setter) -> None:
        super().__init__(f"{value:.3f}")
        self.setObjectName("number")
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
        if self.drag_from and event.buttons() & Qt.MouseButton.LeftButton:
            x, start = self.drag_from
            step = 0.005 if event.modifiers() & Qt.KeyboardModifier.ShiftModifier else 0.05
            self.setText(f"{start + (event.position().x() - x) * step:.3f}")
            self.commit()
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event) -> None:
        self.drag_from = None
        super().mouseReleaseEvent(event)

    def mouseDoubleClickEvent(self, event) -> None:
        self.selectAll()
        super().mouseDoubleClickEvent(event)

    def wheelEvent(self, event) -> None:
        # Scrolling past a pane must never bump a value. Only honour the wheel
        # once the field already has focus (i.e. the user really is editing it).
        if not self.hasFocus():
            event.ignore()
            return
        try:
            value = float(self.text())
            step = 0.1 if event.modifiers() & Qt.KeyboardModifier.ShiftModifier else 1.0
            value += step if event.angleDelta().y() > 0 else -step
            self.setText(f"{value:.3f}")
            self.commit()
        except ValueError:
            pass
        event.accept()

    def commit(self) -> None:
        try:
            self.setter(float(self.text()))
        except ValueError:
            pass


class Panel(QtWidgets.QFrame):
    """Collapsible inspector section."""

    def __init__(self, title: str) -> None:
        super().__init__()
        self.setObjectName("panel")
        self.title = title
        self.open = True
        self.body = QtWidgets.QWidget()
        self.body_layout = QtWidgets.QVBoxLayout(self.body)
        self.body_layout.setContentsMargins(12, 0, 0, 4)
        self.header = QtWidgets.QPushButton(f"▼ {title.upper()}")
        self.header.setObjectName("eyebrow")
        self.header.clicked.connect(self.toggle)
        layout = QtWidgets.QVBoxLayout(self)
        layout.setContentsMargins(0, 2, 0, 2)
        layout.addWidget(self.header)
        layout.addWidget(self.body)

    def toggle(self) -> None:
        self.open = not self.open
        self.header.setText(("▼" if self.open else "►") + " " + self.title.upper())
        self.body.setVisible(self.open)

    def rule(self) -> None:
        line = QtWidgets.QFrame()
        line.setObjectName("rule")
        line.setFrameShape(QtWidgets.QFrame.Shape.HLine)
        self.body_layout.addWidget(line)

    def number(self, label: str, value: float, setter, unit: str = "") -> None:
        row = QtWidgets.QHBoxLayout()
        axis = label.split(".")[-1].upper()
        tag = QtWidgets.QLabel(axis if axis in "XYZ" else "")
        tag.setObjectName({"X": "axisX", "Y": "axisY", "Z": "axisZ"}.get(axis, "muted"))
        tag.setFixedWidth(16)
        name = QtWidgets.QLabel(label)
        name.setObjectName("secondary")
        name.setFixedWidth(118)
        row.addWidget(tag)
        row.addWidget(name)
        row.addWidget(NumberField(float(value), setter))
        if not unit:
            unit = "°" if "rotation" in label else (
                "m" if label.startswith(("position", "size")) else "")
        if unit:
            suffix = QtWidgets.QLabel(unit)
            suffix.setObjectName("muted")
            row.addWidget(suffix)
        self.body_layout.addLayout(row)

    def text(self, label: str, value, setter) -> None:
        row = QtWidgets.QHBoxLayout()
        name = QtWidgets.QLabel(label)
        name.setObjectName("secondary")
        name.setFixedWidth(134)
        entry = QtWidgets.QLineEdit(str(value))
        entry.setObjectName("number")
        entry.editingFinished.connect(lambda: setter(entry.text()))
        row.addWidget(name)
        row.addWidget(entry)
        self.body_layout.addLayout(row)

    def boolean(self, label: str, value: bool, setter) -> None:
        check = QtWidgets.QCheckBox(label)
        check.setChecked(bool(value))
        check.stateChanged.connect(lambda _s: setter(check.isChecked()))
        self.body_layout.addWidget(check)

    def choice(self, label: str, value, options, setter) -> None:
        row = QtWidgets.QHBoxLayout()
        name = QtWidgets.QLabel(label)
        name.setObjectName("secondary")
        name.setFixedWidth(134)
        combo = QtWidgets.QComboBox()
        combo.addItems([str(option) for option in options])
        combo.setCurrentText(str(value))
        combo.currentTextChanged.connect(lambda v: setter(v))
        row.addWidget(name)
        row.addWidget(combo)
        self.body_layout.addLayout(row)

    def info(self, label: str, value) -> None:
        row = QtWidgets.QHBoxLayout()
        name = QtWidgets.QLabel(label)
        name.setObjectName("secondary")
        name.setFixedWidth(134)
        val = QtWidgets.QLabel(str(value))
        val.setObjectName("muted")
        row.addWidget(name)
        row.addWidget(val)
        self.body_layout.addLayout(row)


class Properties(QtWidgets.QWidget):
    TABS = (
        ("layers", "Scene"), ("cube", "Object"), ("collision", "Physics"),
        ("atmosphere", "World"), ("material", "Render"),
    )

    def __init__(self, app) -> None:
        super().__init__()
        self.setObjectName("properties")
        self.app = app
        self.tab = "Scene"
        self.icons = {name: glyph for glyph, name in self.TABS}
        self.tabs = {}
        rail = QtWidgets.QVBoxLayout()
        rail.setContentsMargins(0, 0, 0, 0)
        for glyph, name in self.TABS:
            button = QtWidgets.QToolButton()
            button.setIcon(style.icon(glyph))
            button.setToolTip(name)
            button.setObjectName("panelTab")
            button.setCheckable(True)
            button.setFixedSize(34, 30)
            button.clicked.connect(lambda _c=False, n=name: self.select(n))
            rail.addWidget(button)
            self.tabs[name] = button
        rail.addStretch(1)
        self.stack = QtWidgets.QVBoxLayout()
        self.stack.setContentsMargins(8, 4, 4, 4)
        self.stack.setAlignment(Qt.AlignTop)
        holder = QtWidgets.QWidget()
        holder.setLayout(self.stack)
        self.scroll = QtWidgets.QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setWidget(holder)
        layout = QtWidgets.QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addLayout(rail)
        layout.addWidget(self.scroll)
        self.select("Scene")

    def select(self, name: str) -> None:
        self.tab = name
        for key, button in self.tabs.items():
            button.setChecked(key == name)
        title = getattr(self.app, "side_title", None)
        if title is not None:
            title.setText(name.upper())
        mark = getattr(self.app, "side_mark", None)
        if mark is not None:
            mark.setPixmap(style.icon(self.icons.get(name, "cube")).pixmap(18, 18))
        self.refresh()

    def clear(self) -> None:
        while self.stack.count():
            item = self.stack.takeAt(0)
            widget = item.widget()
            if widget:
                widget.setParent(None)
                widget.deleteLater()

    def panel(self, title: str) -> Panel:
        panel = Panel(title)
        self.stack.addWidget(panel)
        return panel

    def node(self):
        return getattr(self.app, "selected", None)

    def read(self, attr: str, default=None):
        node = self.node()
        if not supports(node, attr):
            return default
        try:
            return getattr(node, attr)
        except Exception:
            return default

    def write(self, attr: str, value, label: str | None = None) -> None:
        self.app.set_property(attr, value, label)

    def number(self, panel: Panel, attr: str, default: float = 0.0) -> None:
        panel.number(attr, float(self.read(attr, default) or 0),
                     lambda v, a=attr: self.write(a, v))

    def boolean(self, panel: Panel, attr: str) -> None:
        if supports(self.node(), attr):
            panel.boolean(attr, bool(self.read(attr, False)),
                          lambda v, a=attr: self.write(a, v))

    def text(self, panel: Panel, attr: str, default: str = "") -> None:
        panel.text(attr, self.read(attr, default) if self.read(attr, default) is not None else "",
                   lambda v, a=attr: self.write(a, v))

    def has(self, attr: str) -> bool:
        return supports(self.node(), attr)

    # ---- panels ----------------------------------------------------------
    def refresh(self) -> None:
        self.clear()
        node = self.node()
        count = len(getattr(self.app, "selection", []) or [])
        if count > 1:
            label = QtWidgets.QLabel(f"{count} objects selected")
            label.setObjectName("eyebrow")
            self.stack.addWidget(label)

        if self.tab == "Scene":
            self.scene_panel()
            self.clock_panel()
        elif self.tab == "Object":
            self.transform_panel()
            self.appearance_panel()
            self.role_panels()
        elif self.tab == "Physics":
            self.physics_panel()
        elif self.tab == "World":
            self.world_panel()
        elif self.tab == "Render":
            self.render_panel()
        if self.stack.count() == 0:
            self.panel(f"No {self.tab.lower()} selection")

    def scene_panel(self) -> None:
        panel = self.panel("Scene")
        panel.number("groundHeight", carbine.groundHeight,
                     lambda v: setattr(carbine, "groundHeight", v))
        panel.number("fpsCap", carbine.fpsCap or 0,
                     lambda v: setattr(carbine, "fpsCap", int(v) or None))
        panel.info("nodeCount", carbine.scene.nodeCount)
        panel.info("entityCount", carbine.scene.entityCount)

    def clock_panel(self) -> None:
        panel = self.panel("Clock")
        clock = carbine.clock
        panel.choice("mode", clock.mode, ("variable", "fixed", "manual"),
                     lambda v: setattr(clock, "mode", v))
        panel.number("tickRate", clock.tickRate,
                     lambda v: setattr(clock, "tickRate", int(v)))
        panel.number("maxStepsPerFrame", clock.maxStepsPerFrame,
                     lambda v: setattr(clock, "maxStepsPerFrame", int(v)))
        panel.info("elapsed", f"{clock.elapsed:.2f}s")
        panel.info("tickCount", clock.tickCount)

    def transform_panel(self) -> None:
        node = self.node()
        if node is None:
            return
        panel = self.panel("Transform")
        if self.has("name"):
            panel.text("Name", self.read("name", ""), lambda v: self.write("name", v))
        for index, field in enumerate(("position", "rotationEuler", "size", "scale")):
            if not self.has(field):
                continue
            if index:
                panel.rule()
            value = self.read(field, (0, 0, 0))
            if isinstance(value, (int, float)):
                panel.number(field, float(value),
                             lambda v, f=field: self.write(f, v))
                continue
            for axis, component in zip("xyz", vec(value)):
                panel.number(f"{field}.{axis}", component,
                             lambda v, f=field, a=axis: self.set_axis(f, a, v))

    def appearance_panel(self) -> None:
        if self.node() is None:
            return
        panel = self.panel("Appearance")
        if self.has("colorHex"):
            panel.text("Color", self.read("colorHex", ""),
                       lambda v: self.write("color", v))
        self.boolean(panel, "visible")
        self.number(panel, "transparent", 255)
        self.number(panel, "textureTiling", 1.0)
        if self.has("texture"):
            panel.text("Texture", str(self.read("texture") or ""),
                       lambda v: self.write("texture", v or None))
        if self.has("model"):
            panel.text("Model", str(self.read("model") or ""),
                       lambda v: self.write("model", v or None))
        if self.has("content"):
            panel.text("Content", str(self.read("content", "")),
                       lambda v: self.write("content", v))
        self.boolean(panel, "wordWrap")
        self.number(panel, "width", 256)
        self.number(panel, "outlineWidth", 0)
        if self.has("outlineColor"):
            panel.text("Outline color", hex_of(self.read("outlineColor", (0, 0, 0))),
                       lambda v: self.write("outlineColor", v))
        self.number(panel, "corner", 0)
        self.number(panel, "polygon", 4)

    def role_panels(self) -> None:
        node = self.node()
        if node is None:
            return
        if any(self.has(a) for a in ("health", "damage", "hitPause")):
            panel = self.panel("Actor")
            for attr, default in (("health", 1.0), ("damage", 0.0), ("hitPause", 0.5)):
                if self.has(attr):
                    self.number(panel, attr, default)
            self.boolean(panel, "stayAfterDeath")
        if any(self.has(a) for a in ("brightness", "reach")) and self.has("shape"):
            panel = self.panel("Light")
            self.number(panel, "brightness", 1.0)
            self.number(panel, "reach", 10.0)
            panel.choice("type", self.read("type", "straight"),
                         ("straight", "blocky"), lambda v: self.write("type", v))
        if any(self.has(a) for a in ("topSpeed", "turnRate", "grip")):
            panel = self.panel("Vehicle")
            if self.has("driveable"):
                self.boolean(panel, "driveable")
            for attr, default in (("topSpeed", 20.0), ("turnRate", 90.0), ("grip", 0.7)):
                if self.has(attr):
                    self.number(panel, attr, default)
            panel.choice("type", self.read("type", "arcade"),
                         ("arcade", "drift"), lambda v: self.write("type", v))
        if any(self.has(a) for a in ("count", "speed", "lifetime", "shape")) and \
                str(getattr(node, "kind", "")).lower() == "particles":
            panel = self.panel("Particles")
            panel.choice("shape", self.read("shape", "streak"),
                         ("streak", "square", "circle"), lambda v: self.write("shape", v))
            for attr, default in (("count", 100), ("size", 0.1), ("speed", 5.0),
                                  ("lifetime", 2.0), ("splash", 0), ("seed", 0)):
                if self.has(attr):
                    self.number(panel, attr, default)
            for attr in ("active", "collide", "recycle", "onSky"):
                self.boolean(panel, attr)
        if str(getattr(node, "kind", "")).lower() == "terrain":
            panel = self.panel("Terrain")
            for attr, default in (("relief", 6.0), ("treeCount", 0), ("textureFps", 0.0)):
                if self.has(attr):
                    self.number(panel, attr, default)
            panel.choice("quality", self.read("quality", "medium"),
                         ("low", "medium", "high"), lambda v: self.write("quality", v))
            panel.choice("biome", self.read("biome", "meadow"),
                         ("meadow", "forest", "desert", "alpine"),
                         lambda v: self.write("biome", v))
            panel.text("Seed", str(self.read("seed", "")),
                       lambda v: self.write("seed", v))
        if self.has("source"):
            panel = self.panel("Media")
            panel.text("Source", str(self.read("source") or ""),
                       lambda v: self.write("source", v or None))
            self.number(panel, "volume", 1.0)
            self.number(panel, "time", 0.0)
            self.boolean(panel, "looping")
            self.boolean(panel, "spatial")

    def physics_panel(self) -> None:
        node = self.node()
        if node is None:
            return
        kind = str(getattr(node, "kind", "")).lower()
        if kind in ("world", "sky", "skyceiling", "spawnpoint"):
            panel = self.panel("Scenery")
            panel.info("kind", kind)
            note = ("Sky colours live in the World tab" if kind == "sky"
                    else "Marker — no body, no physics")
            panel.info("note", note)
            return
        panel = self.panel("Collision")
        for attr in ("collision", "anchored", "gravity"):
            self.boolean(panel, attr)
        if self.has("collisionType"):
            panel.choice("collisionType", self.read("collisionType", "box"),
                         carbine.collisionTypes(), lambda v: self.write("collisionType", v))
        panel.rule()
        for attr, default in (("gravityPull", 10.0), ("mass", 100.0)):
            if self.has(attr):
                self.number(panel, attr, default)
        if self.has("touching"):
            try:
                touching = node.touching() or []
            except Exception:
                touching = []
            panel.info("touching", len(touching))

    def world_panel(self) -> None:
        atmo = carbine.atmosphere
        sky = atmo.sky()
        panel = self.panel("Atmosphere")
        panel.number("fog", atmo.fog, lambda v: setattr(atmo, "fog", v))
        panel.text("fogColor", hex_of(atmo.fogColor),
                   lambda v: setattr(atmo, "fogColor", v))
        panel.number("time", atmo.time(), lambda v: setattr(atmo, "time", v))
        panel.choice("lightQuality", atmo.lightQuality, atmo.lightQualities(),
                     lambda v: setattr(atmo, "lightQuality", v))
        panel = self.panel("Sky")
        panel.boolean("enabled", sky.enabled, lambda v: setattr(sky, "enabled", v))
        panel.text("zenith", hex_of(sky.zenith),
                   lambda v: sky.colors(v, hex_of(sky.horizon)))
        panel.text("horizon", hex_of(sky.horizon),
                   lambda v: sky.colors(hex_of(sky.zenith), v))
        panel.number("noise", sky.noise, lambda v: setattr(sky, "noise", v))

    def render_panel(self) -> None:
        panel = self.panel("Lighting")
        panel.choice("lightType", carbine.lightType, carbine.lightTypes(),
                     lambda v: setattr(carbine, "lightType", v))
        panel.info("shading", carbine.atmosphere.light().style)
        panel.info("shadowMap", carbine.atmosphere.light().shadowMap)
        panel.info("device", carbine.atmosphere.light().device)

    def set_axis(self, field: str, axis: str, value: float) -> None:
        values = list(vec(self.read(field, (0, 0, 0))))
        values["xyz".index(axis)] = value
        self.write(field, tuple(values))


class SceneView(QtWidgets.QWidget):
    """Flat project view with an optional live scene tree."""

    def __init__(self, root: Path, on_pick, on_nodes=None, on_import=None) -> None:
        super().__init__()
        self.root = root
        self.on_pick = on_pick
        self.on_nodes = on_nodes
        self.on_import = on_import
        self.mode = "files"
        self.filter = QtWidgets.QLineEdit()
        self.filter.setPlaceholderText("Filter")
        self.filter.textChanged.connect(self.refresh)
        self.files = QtWidgets.QToolButton()
        self.files.setText("Files")
        self.files.setObjectName("iconButton")
        self.files.setCheckable(True)
        self.files.setChecked(True)
        self.files.clicked.connect(lambda: self.set_mode("files"))
        self.scene = QtWidgets.QToolButton()
        self.scene.setText("Scene")
        self.scene.setObjectName("iconButton")
        self.scene.setCheckable(True)
        self.scene.clicked.connect(lambda: self.set_mode("scene"))
        head = QtWidgets.QHBoxLayout()
        head.setContentsMargins(0, 0, 0, 0)
        head.addWidget(self.filter, 1)
        head.addWidget(self.files)
        head.addWidget(self.scene)
        self.tree = QtWidgets.QTreeWidget()
        self.tree.setHeaderHidden(True)
        self.tree.setSelectionMode(QtWidgets.QAbstractItemView.SelectionMode.ExtendedSelection)
        self.tree.setDragEnabled(True)
        self.tree.itemClicked.connect(self.clicked)
        self.tree.itemDoubleClicked.connect(self.double_clicked)
        self.tree.itemSelectionChanged.connect(self.selection_changed)
        self.tree.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.tree.customContextMenuRequested.connect(self.context_menu)
        layout = QtWidgets.QVBoxLayout(self)
        layout.setContentsMargins(4, 4, 4, 4)
        layout.addLayout(head)
        layout.addWidget(self.tree)
        self.refresh()

    def set_mode(self, mode: str) -> None:
        self.mode = mode
        self.files.setChecked(mode == "files")
        self.scene.setChecked(mode == "scene")
        self.refresh()

    def items(self):
        def walk(parent, count):
            for index in range(count):
                item = parent.child(index) if parent else self.tree.topLevelItem(index)
                yield item
                yield from walk(item, item.childCount())
        yield from walk(None, self.tree.topLevelItemCount())

    def refresh(self) -> None:
        selected = [item.data(0, Qt.ItemDataRole.UserRole)
                    for item in self.tree.selectedItems()]
        expanded = {item.text(0) for item in self.items() if item.isExpanded()}
        self.tree.clear()
        if self.mode == "scene":
            self.refresh_scene()
        else:
            self.refresh_files()
        for item in self.items():
            if item.data(0, Qt.ItemDataRole.UserRole) in selected:
                item.setSelected(True)
            if item.text(0) in expanded:
                item.setExpanded(True)

    def refresh_scene(self) -> None:
        needle = self.filter.text().lower().strip()

        def walk(node, parent=None):
            if not supports(node, "name"):
                return
            children = ([node] if parent is None else
                        (getattr(node, "children", []) or []
                         if supports(node, "children") else []))
            for child in children:
                if not supports(child, "name"):
                    continue
                name = str(getattr(child, "name", ""))
                if name.startswith("__EB_"):
                    continue
                if needle and needle not in name.lower():
                    continue
                item = QtWidgets.QTreeWidgetItem([name])
                item.setIcon(0, style.icon(symbol_name(getattr(child, "kind", "cube"))))
                item.setData(0, Qt.ItemDataRole.UserRole, ("node", child))
                if parent is None:
                    self.tree.addTopLevelItem(item)
                else:
                    parent.addChild(item)
                walk(child, item)
        for root in carbine.objects():
            if str(getattr(root, "name", "")).startswith("__EB_"):
                continue
            walk(root)

    def refresh_files(self) -> None:
        needle = self.filter.text().lower().strip()
        object_dirs = set()
        saved_names = set()
        for doc in sorted(self.root.rglob("object.ron")):
            object_dirs.add(doc.parent)
            name, kind = object_meta(doc)
            saved_names.add(name)
            if kind == "world":
                continue
            if needle and needle not in name.lower():
                continue
            item = QtWidgets.QTreeWidgetItem([name])
            item.setIcon(0, style.icon(symbol_name(kind)))
            item.setData(0, Qt.ItemDataRole.UserRole, ("path", str(doc), name))
            self.tree.addTopLevelItem(item)
        for path in sorted(self.root.rglob("*")):
            if not path.is_file() or path.name in ("object.ron", "project.ron"):
                continue
            if any(parent in object_dirs for parent in path.parents):
                continue
            if needle and needle not in path.name.lower():
                continue
            item = QtWidgets.QTreeWidgetItem([path.name])
            item.setIcon(0, style.icon(symbol_for(path)))
            item.setData(0, Qt.ItemDataRole.UserRole, ("path", str(path), path.stem))
            self.tree.addTopLevelItem(item)

        # The project folder lags the live scene until Save. Show authored nodes
        # that are not on disk yet, so the viewer always reflects the session.
        parent = getattr(self, "parent_widget", None)
        nodes = parent.all_nodes() if parent and hasattr(parent, "all_nodes") else carbine.objects()
        seen = set(saved_names)
        for node in nodes:
            if not supports(node, "name"):
                continue
            name = str(getattr(node, "name", ""))
            if name.startswith("__EB_") or name == "World" or name in seen:
                continue
            seen.add(name)
            if needle and needle not in name.lower():
                continue
            item = QtWidgets.QTreeWidgetItem([name])
            item.setIcon(0, style.icon(symbol_name(getattr(node, "kind", "cube"))))
            item.setData(0, Qt.ItemDataRole.UserRole, ("node", node))
            item.setToolTip(0, "In the live scene — save the project to write it to disk")
            self.tree.addTopLevelItem(item)

    def clicked(self, item, _column) -> None:
        data = item.data(0, Qt.ItemDataRole.UserRole)
        if data and data[0] == "node":
            if self.on_nodes:
                self.on_nodes([d.data(0, Qt.ItemDataRole.UserRole)[1]
                               for d in self.tree.selectedItems()
                               if d.data(0, Qt.ItemDataRole.UserRole) and
                               d.data(0, Qt.ItemDataRole.UserRole)[0] == "node"])
        elif data and self.on_pick:
            self.on_pick(data[1], data[2])

    def double_clicked(self, item, _column) -> None:
        data = item.data(0, Qt.ItemDataRole.UserRole)
        if not data:
            return
        if data[0] == "node":
            if self.on_nodes:
                self.on_nodes([data[1]])
            return
        if data[0] != "path":
            return
        path = Path(data[1])
        if path.suffix.lower() in TEXT_SUFFIXES and self.on_pick:
            self.on_pick(str(path), None, True)
        else:
            self.import_path(str(path))

    def import_path(self, path: str) -> None:
        if self.on_import:
            self.on_import(path)

    def startDrag(self, supportedActions) -> None:
        item = self.tree.currentItem()
        data = item.data(0, Qt.ItemDataRole.UserRole) if item else None
        if not data or data[0] != "path":
            super().startDrag(supportedActions)
            return
        mime = QtCore.QMimeData()
        mime.setUrls([QtCore.QUrl.fromLocalFile(data[1])])
        drag = QtGui.QDrag(self.tree)
        drag.setMimeData(mime)
        drag.exec(supportedActions, QtCore.Qt.DropAction.CopyAction)

    def selection_changed(self) -> None:
        if self.mode == "scene" and self.on_nodes:
            nodes = [item.data(0, Qt.ItemDataRole.UserRole)[1]
                     for item in self.tree.selectedItems()
                     if item.data(0, Qt.ItemDataRole.UserRole) and
                     item.data(0, Qt.ItemDataRole.UserRole)[0] == "node"]
            self.on_nodes(nodes)

    def context_menu(self, position) -> None:
        item = self.tree.itemAt(position)
        if item is None:
            return
        data = item.data(0, Qt.ItemDataRole.UserRole)
        menu = QtWidgets.QMenu(self)
        if data and data[0] == "path":
            path = Path(data[1])
            menu.addAction(style.icon("code"), "Open",
                           lambda: self.on_pick(data[1], None, True))
            if path.suffix.lower() in ASSET_SUFFIXES:
                menu.addAction(style.icon("import"), "Import to scene",
                               lambda: self.import_path(data[1]))
        elif data and data[0] == "node":
            parent = self.parent_widget
            if parent and hasattr(parent, "object_menu"):
                parent.object_menu(data[1], self.tree.viewport().mapToGlobal(position))
                return
            menu.addAction(style.icon("trash"), "Delete",
                           lambda: self.app_delete(data[1]))
        menu.exec(self.tree.viewport().mapToGlobal(position))

    def app_delete(self, node) -> None:
        parent = getattr(self, "parent_widget", None)
        if parent and hasattr(parent, "delete_nodes"):
            parent.delete_nodes([node])


def symbol_name(kind: str) -> str:
    return {
        "video": "video", "sound": "sound", "light": "light", "terrain": "terrain",
        "vehicle": "vehicle", "seat": "seat", "driverSeat": "driver_seat",
        "particles": "particle", "world": "world", "sky": "sky",
        "skyceiling": "skyceiling", "spawnpoint": "spawnpoint",
        "groundplane": "groundplane", "cube": "cube",
    }.get(str(kind).lower(), "cube")


class Viewport(QtWidgets.QWidget):
    """Engine frame plus gizmos; all engine work stays in the public API."""

    def __init__(self, app) -> None:
        super().__init__()
        self.app = app
        self.setObjectName("viewport")
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.image = None
        self.drag = None
        self.locked = False
        self.last_pointer = None
        self.warping = False
        self.setMouseTracking(True)
        self.setAcceptDrops(True)

    def set_frame(self, pixels: bytes, width: int, height: int) -> None:
        self.image = QtGui.QImage(
            bytes(pixels), width, height, width * 4,
            QtGui.QImage.Format.Format_RGBA8888,
        ).copy()

    def paintEvent(self, event) -> None:
        painter = QtGui.QPainter(self)
        try:
            if self.image is not None:
                painter.drawImage(self.rect(), self.image)
            self.app.draw_viewport_overlays(painter)
        except Exception as error:  # a bad overlay must not take down Qt
            print(f"Enginebay viewport overlay error: {error}", file=sys.stderr)
        finally:
            painter.end()

    def mousePressEvent(self, event) -> None:
        self.app.active_viewport = self
        self.setFocus()
        if event.button() == Qt.MouseButton.RightButton:
            self.drag = (event.position(), bool(event.modifiers() & Qt.KeyboardModifier.ShiftModifier))
            self.right_start = event.position()
            self.right_moved = False
            self.right_shift = bool(event.modifiers() & Qt.KeyboardModifier.ShiftModifier)
        elif event.button() == Qt.MouseButton.LeftButton:
            try:
                self.app.viewport_press(event.position())
            except Exception as error:
                self.app.report_error("viewport press", error)
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event) -> None:
        self.app.active_viewport = self
        if self.app.player.enabled:
            position = event.position()
            last = getattr(self, "_last_pointer", None)
            self._last_pointer = (position.x(), position.y())
            if last is not None:
                self.app.player_mouse(position.x() - last[0], position.y() - last[1])
            return
        self._last_pointer = None
        if self.app.fly_mode and self.locked:
            if self.warping:
                self.warping = False
                self.last_pointer = self.rect().center()
                return
            previous = self.last_pointer or self.rect().center()
            dx = event.position().x() - previous.x()
            dy = event.position().y() - previous.y()
            centre = self.rect().center()
            self.warping = True
            QtGui.QCursor.setPos(self.mapToGlobal(centre))
            self.last_pointer = centre
            self.app.fly_rotate(dx, dy)
            return
        if self.drag:
            if getattr(self, "right_start", None) is not None and \
                    (event.position() - self.right_start).manhattanLength() > 4:
                self.right_moved = True
            previous, shifted = self.drag
            self.app.orbit_drag(event.position().x() - previous.x(),
                                event.position().y() - previous.y(), shifted)
            self.drag = (event.position(), shifted)
        else:
            try:
                self.app.viewport_move(event.position())
            except Exception as error:
                self.app.report_error("viewport move", error)
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.RightButton:
            if not getattr(self, "right_moved", True) and getattr(self, "right_start", None):
                try:
                    self.app.viewport_context_menu(event.position())
                except Exception as error:
                    self.app.report_error("context menu", error)
            self.drag = None
            self.right_start = None
            self.right_moved = True
        elif event.button() == Qt.MouseButton.LeftButton:
            self.app.viewport_release()
        super().mouseReleaseEvent(event)

    def wheelEvent(self, event) -> None:
        self.app.active_viewport = self
        self.app.zoom_step(1 if event.angleDelta().y() > 0 else -1)
        event.accept()

    def dragEnterEvent(self, event) -> None:
        if event.mimeData().hasUrls():
            event.acceptProposedAction()

    def dropEvent(self, event) -> None:
        for url in event.mimeData().urls():
            path = url.toLocalFile()
            if path:
                self.app.drop_file(path)
        event.acceptProposedAction()


class Terminal(QtWidgets.QPlainTextEdit):
    """A real bash shell on a pty, rendered in-process with ANSI colours."""

    COLOURS = ["#1E2128", "#E05252", "#52B765", "#DCDCAA", "#569CD6",
               "#C586C0", "#4EC9B0", "#E6E9EF"]

    def __init__(self) -> None:
        super().__init__()
        self.setReadOnly(True)
        self.setObjectName("terminal")
        self.fmt = QtGui.QTextCharFormat()
        self.fmt.setForeground(QtGui.QColor(style.PALETTE["text"]))
        self.fd, slave = pty.openpty()
        self.shell = subprocess.Popen(
            ["/bin/bash", "-i"], stdin=slave, stdout=slave, stderr=slave,
            env={**os.environ, "TERM": "xterm"}, cwd=os.getcwd(),
        )
        os.close(slave)
        self.notifier = QtCore.QSocketNotifier(self.fd, QtCore.QSocketNotifier.Type.Read, self)
        self.notifier.activated.connect(self.drain)
        # The login shell prints its own banner; drop it once the prompt settles.
        QtCore.QTimer.singleShot(1200, self.clear)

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
        text = re.sub(r"\x1b\][^\x07]*\x07|\x1b[=>()]", "", data.decode("utf-8", "replace"))
        cursor = self.textCursor()
        cursor.movePosition(QtGui.QTextCursor.MoveOperation.End)
        for index, part in enumerate(re.split(r"\x1b\[([0-9;]*)m", text)):
            if index % 2:
                self._sgr(part)
            elif part:
                clean = re.sub(r"\x1b\[[0-9;?]*[a-zA-Z]", "", part)
                if clean:
                    cursor.insertText(clean, self.fmt)
        self.setTextCursor(cursor)
        self.ensureCursorVisible()

    def _sgr(self, code: str) -> None:
        parts = [int(part) if part.isdigit() else 0 for part in code.split(";")] or [0]
        for value in parts:
            if value == 0:
                self.fmt = QtGui.QTextCharFormat()
                self.fmt.setForeground(QtGui.QColor(style.PALETTE["text"]))
            elif value == 1:
                self.fmt.setFontWeight(QtGui.QFont.Weight.Bold)
            elif value == 3:
                self.fmt.setFontItalic(True)
            elif value == 4:
                self.fmt.setUnderline(True)
            elif 30 <= value <= 37:
                self.fmt.setForeground(QtGui.QColor(self.COLOURS[value - 30]))
            elif 90 <= value <= 97:
                self.fmt.setForeground(QtGui.QColor(self.COLOURS[value - 90]))

    def keyPressEvent(self, event) -> None:
        key = event.key()
        ctrl = bool(event.modifiers() & Qt.KeyboardModifier.ControlModifier)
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


class ReplWriter(io.TextIOBase):
    def __init__(self, append) -> None:
        self.append = append

    def write(self, value: str) -> int:
        self.append(value)
        return len(value)


class Repl(QtWidgets.QWidget):
    def __init__(self, app) -> None:
        super().__init__()
        self.output = QtWidgets.QPlainTextEdit()
        self.output.setReadOnly(True)
        self.output.setObjectName("terminal")
        self.entry = QtWidgets.QLineEdit()
        self.entry.returnPressed.connect(self.send)
        row = QtWidgets.QHBoxLayout()
        row.addWidget(QtWidgets.QLabel(">>>"))
        row.addWidget(self.entry)
        layout = QtWidgets.QVBoxLayout(self)
        layout.addWidget(self.output)
        layout.addLayout(row)
        self.console = code.InteractiveConsole(
            locals={"app": app, "carbine": carbine, "theme": style})
        self.writer = ReplWriter(self.append)
        self.more = False
        with contextlib.redirect_stdout(self.writer), contextlib.redirect_stderr(self.writer):
            self.append("Enginebay'N3 Python console — app, carbine, theme in scope\n")

    def append(self, value: str) -> None:
        cursor = self.output.textCursor()
        cursor.movePosition(QtGui.QTextCursor.MoveOperation.End)
        cursor.insertText(value)
        self.output.setTextCursor(cursor)
        self.output.ensureCursorVisible()

    def send(self) -> None:
        line = self.entry.text()
        self.entry.clear()
        self.append(f"{'...' if self.more else '>>>'} {line}\n")
        with contextlib.redirect_stdout(self.writer), contextlib.redirect_stderr(self.writer):
            self.more = self.console.push(line)


class Output(QtWidgets.QPlainTextEdit):
    def __init__(self) -> None:
        super().__init__()
        self.setReadOnly(True)

    def write(self, message: str, kind: str = "normal") -> None:
        colour = {
            "normal": style.PALETTE["text"],
            "warning": style.PALETTE["warning"],
            "error": style.PALETTE["error"],
            "success": style.PALETTE["success"],
        }.get(kind, style.PALETTE["text"])
        cursor = self.textCursor()
        cursor.movePosition(QtGui.QTextCursor.MoveOperation.End)
        fmt = QtGui.QTextCharFormat()
        fmt.setForeground(QtGui.QColor(colour))
        cursor.insertText(f"{message}\n", fmt)
        self.setTextCursor(cursor)
        self.ensureCursorVisible()


class Usage(QtWidgets.QPlainTextEdit):
    def __init__(self) -> None:
        super().__init__()
        self.setReadOnly(True)
        self.frames = 0
        self.last_cpu = None

    def refresh(self) -> None:
        self.frames += 1
        if self.frames % 10:
            return
        cpu = 0.0
        try:
            fields = open("/proc/self/stat", encoding="utf-8").read().split()
            ticks = int(fields[13]) + int(fields[14])
            now = time.monotonic()
            if self.last_cpu:
                dt = now - self.last_cpu[0]
                if dt > 0:
                    cpu = (ticks - self.last_cpu[1]) / os.sysconf("SC_CLK_TCK") / dt * 100
            self.last_cpu = (now, ticks)
        except (OSError, ValueError, IndexError):
            pass
        try:
            with open("/proc/self/statm", encoding="utf-8") as handle:
                rss = int(handle.read().split()[1]) * os.sysconf("SC_PAGE_SIZE") / (1024 * 1024)
        except (OSError, ValueError, IndexError):
            rss = 0.0
        rows = (
            ("CPU", f"{cpu:.1f}%"),
            ("Memory", f"{rss:.1f} MB"),
            ("FPS", f"{carbine.fps:.1f}"),
            ("Frame", f"{carbine.dt() * 1000:.2f} ms"),
            ("Clock", carbine.clock.mode),
            ("Ticks", str(carbine.clock.tickCount)),
            ("Nodes", str(carbine.scene.nodeCount)),
        )
        self.setPlainText("\n".join(f"{label:<8} {value}" for label, value in rows))


class Picker(QtWidgets.QDialog):
    def __init__(self, parent, title: str, items: list[str], command) -> None:
        super().__init__(parent)
        self.setWindowTitle(title)
        self.resize(360, 300)
        self.search = QtWidgets.QLineEdit()
        self.search.setPlaceholderText("Type a command…")
        self.list = QtWidgets.QListWidget()
        self.search.textChanged.connect(self.filter)
        self.list.itemActivated.connect(self.choose)
        self.search.returnPressed.connect(self.choose)
        self.items, self.command = items, command
        layout = QtWidgets.QVBoxLayout(self)
        layout.addWidget(self.search)
        layout.addWidget(self.list)
        self.filter()
        self.search.setFocus()

    def filter(self) -> None:
        needle = self.search.text().lower()
        self.list.clear()
        for item in self.items:
            if not needle or needle in item.lower():
                self.list.addItem(item)
        if self.list.count():
            self.list.setCurrentRow(0)

    def choose(self) -> None:
        item = self.list.currentItem()
        if item is None:
            return
        value = item.text()
        self.accept()
        self.command(value)

    def keyPressEvent(self, event) -> None:
        if event.key() == Qt.Key.Key_Escape:
            self.reject()
        else:
            super().keyPressEvent(event)
