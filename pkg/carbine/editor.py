"""Enginebay'N3 — a KDE-styled Qt shell over Carbine's public API."""

from __future__ import annotations

import contextlib
import math
import shutil
import sys
import time
from pathlib import Path

import carbine
from PySide6 import QtCore, QtGui, QtWidgets

from . import enginebay_style as style
from .enginebay_code import CodeTabs
from .enginebay_gizmo import Gizmo, GizmoView
from .enginebay_outline import outline_edges, ray_hit_mesh
from .enginebay_undo import (
    Batch, NodeRecord, SetAttr, Structural, UndoStack, safe_set,
)
from .enginebay_widgets import (
    MaterialDialog, Output, Picker, Properties, Repl, SceneView,
    Terminal, Usage, Viewport, supports, vec,
)

Qt = QtCore.Qt

KINDS = (
    "cube", "plane", "sphere", "cylinder", "cone", "light", "model",
    "vehicle", "terrain", "sound", "video", "world",
)
KIND_ICONS = {
    "cube": "cube", "plane": "plane", "sphere": "sphere",
    "cylinder": "cylinder", "cone": "cone", "light": "light", "model": "model",
    "vehicle": "vehicle", "terrain": "terrain", "sound": "sound",
    "video": "video", "world": "world",
}
UI_KINDS = ("square", "rectangle", "triangle", "hexagon", "circle", "text",
            "image", "video")
WORKSPACES = ("Layout", "Build", "Script")
VIEW_W, VIEW_H = 800, 450
FRAME_MS = 16

PLAYER_KEYS = {
    Qt.Key.Key_W: "w", Qt.Key.Key_A: "a", Qt.Key.Key_S: "s", Qt.Key.Key_D: "d",
    Qt.Key.Key_Space: "space", Qt.Key.Key_Up: "w", Qt.Key.Key_Down: "s",
    Qt.Key.Key_Left: "a", Qt.Key.Key_Right: "d",
}

STARTER_MAIN = '''"""Carbine game script. Enginebay runs this on Play (F5).

Write the same calls a shipped build would: carbine.new, handles' properties,
carbine.step runs inside the editor's frame loop.
"""
import carbine

player = carbine.player()
player.enabled = True
player.speed = 6.0
'''


class Enginebay(QtWidgets.QMainWindow):
    def __init__(self) -> None:
        super().__init__()
        self.setWindowTitle("Enginebay'N3")
        self.resize(1440, 860)
        QtWidgets.QApplication.instance().setStyleSheet(style.css())

        self.adapter = carbine.init(VIEW_W, VIEW_H, window=False, title="Enginebay'N3")
        carbine.destroy("all")
        carbine.new("World")
        carbine.fpsCap = 120
        self.project_root = Path.home() / "Documents" / "Carbine Projects" / "Untitled"
        self.project_root.mkdir(parents=True, exist_ok=True)
        with contextlib.suppress(Exception):
            carbine.saveProject(str(self.project_root))
        starter = self.project_root / "main.py"
        if not starter.is_file():
            with contextlib.suppress(OSError):
                starter.write_text(STARTER_MAIN, encoding="utf-8")
        self.project = str(self.project_root)
        self.player = carbine.player()
        self.player.enabled = False
        carbine.camera().mode = "perspective"

        self.selection: list = []
        self.cursor3d = None
        self.orbit = {"yaw": 35.0, "pitch": 18.0, "distance": 18.0}
        self.focus = (0.0, 0.0, 0.0)
        self.transform = None
        self.gizmo_mode = "move"
        self.gizmo = None
        self.side_visible = True
        self.fly_mode = False
        self.held_keys = set()
        self.numeric = None
        self.grid_nodes = []
        self.frame_count = 0
        self.time_frozen = False
        self.autoscale_textures = True
        self.ui_layer_hidden = False
        self.ui_nodes = []
        self.disasters = []
        self.workspace = "Layout"
        self.undo_stack = UndoStack()
        self.undo_stack.listeners.append(self.undo_changed)

        self.build_chrome()
        self.build_grid()
        self.collect_ui_nodes()
        self.refresh_all()
        self.aim_camera()
        QtWidgets.QApplication.instance().installEventFilter(self)
        self.timer = QtCore.QTimer(self)
        self.timer.timeout.connect(self.frame)
        self.timer.start(FRAME_MS)

    # ---- selection -------------------------------------------------------
    @property
    def selected(self):
        return self.selection[0] if self.selection else None

    def vw(self):
        """The viewport the user is actually driving (Layout by default)."""
        return getattr(self, "active_viewport", None) or self.viewport

    def report_error(self, where: str, error) -> None:
        now = time.monotonic()
        if now - getattr(self, "_last_error", 0.0) > 2.0:
            self._last_error = now
            self.log(f"{where}: {error}", "error")

    def centre_modal(self) -> None:
        dialog = QtWidgets.QApplication.activeModalWidget()
        if isinstance(dialog, QtWidgets.QDialog):
            style.centre_on_parent(dialog)

    def select_nodes(self, nodes, additive: bool = False) -> None:
        nodes = [node for node in nodes if node is not None]
        if additive:
            combined = list(self.selection)
            for node in nodes:
                if node in combined:
                    combined.remove(node)
                else:
                    combined.append(node)
            self.selection = combined
        else:
            self.selection = nodes
        if len(self.selection) == 1:
            kind = str(getattr(self.selection[0], "kind", "")).lower()
            if kind in ("sky", "skyceiling"):
                for view in getattr(self, "property_views", []):
                    view.select("Atmosphere")
                self.update_status()
                return
        self.refresh_properties()
        self.update_status()

    def select_node(self, node, additive: bool = False) -> None:
        self.select_nodes([node] if node is not None else [], additive)

    def clear_selection(self) -> None:
        self.select_nodes([])

    def select_all(self) -> None:
        self.select_nodes(list(carbine.objects()))

    def refresh_properties(self) -> None:
        for widget in getattr(self, "property_views", []):
            widget.refresh()

    def set_property(self, attr: str, value, label: str | None = None) -> None:
        commands = []
        for node in list(self.selection):
            before = getattr(node, attr, None)
            if safe_set(node, attr, value):
                commands.append(SetAttr(node, attr, before, value, label))
        if commands:
            self.undo_stack.push(Batch(label or f"Set {attr}", commands))
        if attr in ("size", "scale"):
            for node in list(self.selection):
                self.autoscale_node_textures(node)
        self.refresh_properties()

    def autoscale_node_textures(self, node) -> None:
        """Keep skins at a fixed world tile size instead of stretching on resize."""
        if not self.autoscale_textures or not supports(node, "children"):
            return
        stack = [node]
        seen = set()
        while stack:
            item = stack.pop()
            if id(item) in seen or not supports(item, "name"):
                continue
            seen.add(id(item))
            if supports(item, "texture") and supports(item, "textureTiling") \
                    and item.texture and not item.textureTiling:
                with contextlib.suppress(Exception):
                    item.textureTiling = 1.0
            if supports(item, "children"):
                stack.extend(list(item.children) or [])

    def set_world_tiling(self, node, meters: float) -> None:
        if not supports(node, "textureTiling"):
            return
        before = node.textureTiling
        node.textureTiling = meters
        self.undo_stack.changed_attr(node, "textureTiling", before, meters, "Texture scale")
        self.refresh_properties()

    # ---- undo ------------------------------------------------------------
    def undo_changed(self) -> None:
        if hasattr(self, "undo_action"):
            self.undo_action.setEnabled(self.undo_stack.can_undo)
            self.undo_action.setText(f"Undo · {self.undo_stack.undo_stack[-1].label}"
                                     if self.undo_stack.can_undo else "Undo")
        if hasattr(self, "redo_action"):
            self.redo_action.setEnabled(self.undo_stack.can_redo)
            self.redo_action.setText(f"Redo · {self.undo_stack.redo_stack[-1].label}"
                                     if self.undo_stack.can_redo else "Redo")
        self.update_status()

    def do_undo(self) -> None:
        label = self.undo_stack.undo()
        if label:
            self.selection = [n for n in self.selection if supports(n, "name")]
            self.refresh_all()
            self.log(f"Undo: {label}", "warning")

    def do_redo(self) -> None:
        label = self.undo_stack.redo()
        if label:
            self.selection = [n for n in self.selection if supports(n, "name")]
            self.refresh_all()
            self.log(f"Redo: {label}", "success")

    # ---- chrome ----------------------------------------------------------
    def build_chrome(self) -> None:
        bar = self.menuBar()
        file_menu = bar.addMenu("File")
        file_menu.addAction(style.icon("plus"), "New scene", self.new_scene)
        file_menu.addAction(style.icon("folder"), "Open project…", self.open_project)
        file_menu.addAction(style.icon("save"), "Save project…", self.save_project)
        file_menu.addSeparator()
        file_menu.addAction(style.icon("import"), "Import file…", lambda: self.import_file())
        file_menu.addAction(style.icon("import-blend"), "Import Blender…",
                            lambda: self.import_blend_dialog())
        file_menu.addSeparator()
        file_menu.addAction(style.icon("close"), "Quit", self.close)

        edit = bar.addMenu("Edit")
        self.undo_action = edit.addAction(style.icon("refresh"), "Undo", self.do_undo)
        self.redo_action = edit.addAction(style.icon("refresh"), "Redo", self.do_redo)
        edit.addSeparator()
        edit.addAction(style.icon("duplicate"), "Duplicate", self.copy_node)
        edit.addAction(style.icon("link"), "Union", self.union_selection)
        edit.addAction(style.icon("trash"), "Delete", self.delete_node)
        edit.addAction(style.icon("clear"), "Clear selection", self.clear_selection)

        view = bar.addMenu("View")
        view.addAction(style.icon("frame"), "Frame selection", self.focus_selection)
        view.addAction(style.icon("refresh"), "Reset view", self.reset_view)
        view.addAction(style.icon("viewport"), "Toggle side panel", self.toggle_side)
        view.addAction(style.icon("fly"), "Toggle fly", self.toggle_fly)
        view.addAction(style.icon("pause"), "Freeze time  F6", self.toggle_time)
        view.addAction(style.icon("viewport"), "Show / hide UI  F4", self.toggle_ui_layer)

        select = bar.addMenu("Select")
        select.addAction("All", self.select_all)
        select.addAction("None", self.clear_selection)
        select.addAction("Invert", self.invert_selection)

        bar.addMenu("Add").addActions(self.build_add_menu().actions())
        obj = bar.addMenu("Object")
        obj.addAction(style.icon("move"), "Move  G", lambda: self.start_transform("move"))
        obj.addAction(style.icon("rotate"), "Rotate  R", lambda: self.start_transform("rotate"))
        obj.addAction(style.icon("scale"), "Scale  S", lambda: self.start_transform("scale"))
        obj.addSeparator()
        obj.addAction(style.icon("duplicate"), "Duplicate  Shift+D", self.copy_node)
        obj.addAction(style.icon("trash"), "Delete  X", self.delete_node)

        bar.addMenu("Overlays").addAction(style.icon("grid"), "Toggle grid", self.toggle_grid)
        shading = bar.addMenu("Shading")
        for name in carbine.lightTypes():
            shading.addAction(name.title(), lambda n=name: self.set_shading(n))

        help_menu = bar.addMenu("Help")
        help_menu.addAction(style.icon("bulb"), "Alien", lambda: self.log(carbine.alien(), "success"))
        help_menu.addAction(style.icon("bug"), "Nick Eh 30",
                            lambda: self.log(carbine.nick(), "success"))
        help_menu.addAction(style.icon("help"), "About", self.about)

        strip = QtWidgets.QWidget()
        row = QtWidgets.QHBoxLayout(strip)
        row.setContentsMargins(6, 2, 6, 2)
        self.workspaces = {}
        for name in WORKSPACES:
            button = QtWidgets.QToolButton()
            button.setText(name)
            button.setObjectName("workspace")
            button.setCheckable(True)
            button.setChecked(name == self.workspace)
            button.clicked.connect(lambda _c=False, n=name: self.select_mode(n))
            row.addWidget(button)
            self.workspaces[name] = button
        placeholder = QtWidgets.QToolButton()
        placeholder.setText("+")
        placeholder.setObjectName("workspace")
        placeholder.setToolTip("Workspace placeholder")
        row.addWidget(placeholder)
        row.addStretch(1)
        self.stats = QtWidgets.QLabel("")
        self.stats.setObjectName("secondary")
        row.addWidget(self.stats)

        self.pages = QtWidgets.QStackedWidget()
        self.viewports: list[Viewport] = []
        self.scene_views: list[SceneView] = []
        self.property_views: list[Properties] = []
        self.pages.addWidget(self.layout_page())
        self.pages.addWidget(self.build_page())
        self.pages.addWidget(self.code_page())

        central = QtWidgets.QWidget()
        layout = QtWidgets.QVBoxLayout(central)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(strip)
        layout.addWidget(self.pages)
        self.setCentralWidget(central)

        self.status_project = QtWidgets.QLabel(self.adapter)
        self.status_selection = QtWidgets.QLabel("")
        self.status_fps = QtWidgets.QLabel("")
        self.statusBar().addWidget(self.status_project, 1)
        self.statusBar().addWidget(self.status_selection)
        self.statusBar().addPermanentWidget(self.status_fps)
        self.output = self.layout_output
        self.code_output = self.code_dock_output
        self.usage = self.layout_usage
        self.terminal = self.script_terminal
        self.scene_view = self.layout_scene
        self.code_scene = self.script_scene
        self.properties = self.layout_properties
        self.viewport = self.viewports[0]
        self.active_viewport = self.viewport
        self.undo_changed()
        self.update_status()

    def make_viewport(self) -> Viewport:
        widget = Viewport(self)
        self.viewports.append(widget)
        return widget

    def make_scene(self) -> SceneView:
        widget = SceneView(self.project_root, self.pick_path, self.select_nodes,
                           self.drop_file)
        widget.parent_widget = self
        self.scene_views.append(widget)
        return widget

    def make_properties(self) -> Properties:
        widget = Properties(self)
        self.property_views.append(widget)
        return widget

    def dock(self, tabs) -> QtWidgets.QTabWidget:
        widget = QtWidgets.QTabWidget()
        for icon, title, pane in tabs:
            widget.addTab(pane, style.icon(icon), title)
        widget.setFixedHeight(170)
        return widget

    def layout_page(self) -> QtWidgets.QWidget:
        page = QtWidgets.QWidget()
        layout = QtWidgets.QHBoxLayout(page)
        layout.setContentsMargins(0, 0, 0, 0)
        left = QtWidgets.QSplitter(Qt.Orientation.Vertical)
        left.addWidget(self.make_viewport())
        self.layout_output = Output()
        self.layout_usage = Usage()
        left.addWidget(self.dock([("terminal", "Output", self.layout_output),
                                  ("usage", "Usage", self.layout_usage)]))
        left.setStretchFactor(0, 78)
        left.setStretchFactor(1, 22)
        layout.addWidget(left, 72)
        layout.addWidget(self.right_column("layout"), 28)
        return page

    def build_page(self) -> QtWidgets.QWidget:
        page = QtWidgets.QWidget()
        layout = QtWidgets.QHBoxLayout(page)
        layout.setContentsMargins(0, 0, 0, 0)
        left = QtWidgets.QSplitter(Qt.Orientation.Vertical)
        viewport = self.make_viewport()
        header = QtWidgets.QWidget()
        tools = QtWidgets.QHBoxLayout(header)
        tools.setContentsMargins(4, 2, 4, 2)
        for glyph, mode, label in (("move", "move", "Move  G"),
                                   ("rotate", "rotate", "Rotate  R"),
                                   ("scale", "scale", "Scale  S")):
            button = QtWidgets.QToolButton()
            button.setIcon(style.icon(glyph))
            button.setText(label)
            button.setObjectName("iconButton")
            button.setCheckable(True)
            button.setToolTip(label)
            button.clicked.connect(lambda _c=False, m=mode: self.set_gizmo_mode(m))
            button.setProperty("gizmoMode", mode)
            tools.addWidget(button)
        tools.addStretch(1)
        left.addWidget(header)
        left.addWidget(viewport)
        self.build_output = Output()
        left.addWidget(self.dock([("terminal", "Output", self.build_output),
                                  ("usage", "Usage", Usage())]))
        left.setStretchFactor(1, 78)
        left.setStretchFactor(2, 22)
        layout.addWidget(left, 72)
        layout.addWidget(self.right_column("build"), 28)
        return page

    def code_page(self) -> QtWidgets.QWidget:
        page = QtWidgets.QWidget()
        layout = QtWidgets.QVBoxLayout(page)
        layout.setContentsMargins(0, 0, 0, 0)
        top = QtWidgets.QSplitter(Qt.Orientation.Horizontal)
        left = QtWidgets.QSplitter(Qt.Orientation.Vertical)
        self.script_scene = self.make_scene()
        left.addWidget(self.script_scene)
        left.addWidget(self.file_info())
        left.setStretchFactor(0, 72)
        left.setStretchFactor(1, 28)
        top.addWidget(left)
        self.script_terminal = Terminal()
        top.addWidget(self.script_terminal)
        top.setStretchFactor(0, 22)
        top.setStretchFactor(1, 22)
        self.code_tabs = CodeTabs(on_log=self.log)
        top.addWidget(self.code_tabs)
        top.setStretchFactor(2, 56)
        layout.addWidget(top, 72)
        self.code_dock = QtWidgets.QTabWidget()
        self.script_repl = Repl(self)
        self.code_dock_output = Output()
        self.code_dock.addTab(self.script_repl, style.icon("code"), "REPL")
        self.code_dock.addTab(self.code_dock_output, style.icon("terminal"), "Output")
        self.code_dock.setFixedHeight(190)
        layout.addWidget(self.code_dock, 28)
        return page

    def right_column(self, prefix: str) -> QtWidgets.QWidget:
        widget = QtWidgets.QWidget()
        layout = QtWidgets.QVBoxLayout(widget)
        layout.setContentsMargins(0, 0, 0, 0)
        scene = self.make_scene()
        setattr(self, f"{prefix}_scene", scene)
        properties = QtWidgets.QWidget()
        head, mark, title = self.side_head("Properties")
        body = QtWidgets.QVBoxLayout(properties)
        body.setContentsMargins(0, 0, 0, 0)
        body.addLayout(head)
        inspector = self.make_properties()
        setattr(self, f"{prefix}_properties", inspector)
        inspector.side_mark, inspector.side_title = mark, title
        body.addWidget(inspector)
        column = QtWidgets.QSplitter(Qt.Orientation.Vertical)
        column.addWidget(scene)
        column.addWidget(properties)
        column.setStretchFactor(0, 42)
        column.setStretchFactor(1, 58)
        layout.addWidget(column)
        return widget

    def side_head(self, title: str):
        mark = QtWidgets.QLabel()
        label = QtWidgets.QLabel(title.upper())
        label.setObjectName("eyebrow")
        head = QtWidgets.QHBoxLayout()
        head.addWidget(mark)
        head.addWidget(label)
        head.addStretch(1)
        return head, mark, label

    def file_info(self) -> QtWidgets.QWidget:
        widget = QtWidgets.QWidget()
        form = QtWidgets.QFormLayout(widget)
        for label, value in (
            ("Project", self.project_root.name), ("Root", str(self.project_root)),
            ("Engine", carbine.__version__), ("Adapter", self.adapter),
        ):
            key = QtWidgets.QLabel(label)
            key.setObjectName("secondary")
            val = QtWidgets.QLabel(value)
            val.setWordWrap(True)
            form.addRow(key, val)
        return widget

    def about(self) -> None:
        QtWidgets.QMessageBox.information(
            self, "Enginebay'N3",
            "A KDE-styled Qt editor over Carbine's public API.\n"
            "G / R / S transform · Shift+A add · F3 commands · F5 play",
        )

    # ---- scene furniture -------------------------------------------------
    GRID_STEPS = (1, 2, 5, 10, 20, 50, 100, 200)

    def build_grid(self) -> None:
        for node in carbine.objects():
            if node.name.startswith("__EB_"):
                node.destroy()
        self.grid_nodes = []
        self.grid_state = None
        for index in range(-10, 11):
            for axis in ("x", "y"):
                line = carbine.new("cube", name=f"__EB_Grid_{axis}_{index}")
                line.color = style.PALETTE["muted"]
                line.transparent = 90
                line.anchored = True
                line.collision = False
                line.scale = (0.025, 1, 0.01) if axis == "x" else (1, 0.025, 0.01)
                self.grid_nodes.append((line, axis, index))
        self.update_grid()

    def update_grid(self) -> None:
        """Re-centre a fixed set of lines on the focus, adapting spacing to zoom."""
        distance = self.orbit["distance"]
        spacing = min(self.GRID_STEPS,
                      key=lambda step: abs(step - max(1.0, distance / 6.0)))
        centre_x = round(self.focus[0] / spacing) * spacing
        centre_y = round(self.focus[1] / spacing) * spacing
        z = carbine.groundHeight + 0.02
        state = (centre_x, centre_y, spacing, z)
        if state == getattr(self, "grid_state", None):
            return
        self.grid_state = state
        length = spacing * 20
        for node, axis, index in self.grid_nodes:
            if not supports(node, "position"):
                continue
            if axis == "x":
                node.position = (centre_x + index * spacing, centre_y, z)
                node.scale = (0.025, length, 0.01)
            else:
                node.position = (centre_x, centre_y + index * spacing, z)
                node.scale = (length, 0.025, 0.01)

    def toggle_grid(self) -> None:
        visible = not all(node.visible for node, _, _ in self.grid_nodes)
        for node, _, _ in self.grid_nodes:
            node.visible = visible
        self.log(f"Grid {'on' if visible else 'off'}")

    def collect_ui_nodes(self) -> None:
        self.ui_nodes = [node for node in self.all_nodes()
                         if supports(node, "kind") and
                         str(node.kind).lower() in UI_KINDS and
                         (supports(node, "corner") or supports(node, "content"))]

    def toggle_ui_layer(self) -> None:
        self.ui_layer_hidden = not self.ui_layer_hidden
        for node in self.ui_nodes:
            with contextlib.suppress(Exception):
                node.visible = not self.ui_layer_hidden
        self.log("UI layer hidden" if self.ui_layer_hidden else "UI layer shown")

    def union_selection(self) -> None:
        nodes = [node for node in self.selection
                 if supports(node, "name") and not str(getattr(node, "name", "")).startswith("__EB_")]
        if len(nodes) < 2:
            self.log("Select two or more objects to join", "warning")
            return
        group = carbine.new("cube", name="Union")
        with contextlib.suppress(Exception):
            group.visible = False
            group.anchored = True
            group.collision = False
        record = NodeRecord.capture(group)
        record.handle = group
        self.undo_stack.push(Structural([record], "Union", False))
        commands = []
        for node in nodes:
            before = getattr(node, "parent", None)
            with contextlib.suppress(Exception):
                node.parent = group
                commands.append(SetAttr(node, "parent", before, group, "Union"))
        if commands:
            self.undo_stack.push(Batch("Union", commands))
        self.select_node(group)
        self.refresh_all()
        self.log(f"Joined {len(nodes)} objects into Union", "success")

    def all_nodes(self):
        def walk(node):
            if not supports(node, "name"):
                return
            yield node
            for child in (getattr(node, "children", []) or []
                          if supports(node, "children") else []):
                yield from walk(child)
        for root in carbine.objects():
            yield from walk(root)

    def refresh_all(self) -> None:
        for view in self.scene_views:
            view.refresh()
        self.refresh_properties()
        self.update_status()

    def update_status(self) -> None:
        if not hasattr(self, "status_project"):
            return
        live = [node for node in self.selection if supports(node, "name")]
        if len(live) != len(self.selection):
            self.selection = live
        count = len(self.selection)
        label = "nothing selected" if not count else (
            self.selected.name if count == 1 else f"{count} objects")
        self.status_selection.setText(label)
        self.status_fps.setText(
            f"{carbine.fps:.0f} fps · {carbine.clock.elapsed:.1f}s · "
            f"u{len(self.undo_stack.undo_stack)}/r{len(self.undo_stack.redo_stack)}")

    # ---- loop ------------------------------------------------------------
    def frame(self) -> None:
        self.fly_step()
        self.update_grid()
        if not self.time_frozen:
            carbine.render()
            pixels = carbine.readPixels()
            for viewport in self.viewports:
                viewport.set_frame(pixels, VIEW_W, VIEW_H)
        for viewport in self.viewports:
            viewport.update()
        self.layout_usage.refresh()
        self.stats.setText(f"{carbine.scene.nodeCount} nodes · {carbine.fps:.0f} fps")
        self.status_fps.setText(
            f"{'FROZEN · ' if self.time_frozen else ''}{carbine.fps:.0f} fps · "
            f"{carbine.clock.elapsed:.1f}s · "
            f"u{len(self.undo_stack.undo_stack)}/r{len(self.undo_stack.redo_stack)}")
        self.frame_count += 1
        if self.frame_count % 30 == 0:
            for view in self.scene_views:
                if view.isVisible():
                    view.refresh()
        self.update_focus()

    def update_focus(self) -> None:
        focused = self.focusWidget()
        panes = list(self.viewports) + self.scene_views + self.property_views + [self.script_terminal]
        for pane in panes:
            active = pane is focused or pane.isAncestorOf(focused)
            if pane.property("activePane") != active:
                pane.setProperty("activePane", active)
                pane.style().polish(pane)

    # ---- viewport maths --------------------------------------------------
    def camera_basis(self):
        cam = carbine.camera()
        position = vec(cam.position)
        forward = self.normal(self.sub(vec(cam.target), position))
        right = self.normal(self.cross(forward, (0.0, 0.0, 1.0)))
        up = self.normal(self.cross(right, forward))
        return position, forward, right, up

    def sub(self, a, b):
        return (a[0] - b[0], a[1] - b[1], a[2] - b[2])

    def dot(self, a, b) -> float:
        return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]

    def cross(self, a, b):
        return (a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2],
                a[0] * b[1] - a[1] * b[0])

    def normal(self, value):
        length = math.sqrt(self.dot(value, value)) or 1.0
        return tuple(v / length for v in value)

    def project_point(self, point):
        position, forward, right, up = self.camera_basis()
        relative = self.sub(point, position)
        depth = self.dot(relative, forward)
        if depth <= 0:
            return None
        h = max(self.vw().height(), 1)
        w = max(self.vw().width(), 1)
        half = math.tan(math.radians(carbine.camera().fov) * 0.5)
        x = w * 0.5 + self.dot(relative, right) / (depth * half) * h * 0.5
        y = h * 0.5 - self.dot(relative, up) / (depth * half) * h * 0.5
        return x, y

    def pixels_per_meter(self, point) -> float:
        position, forward, _right, _up = self.camera_basis()
        depth = max(0.1, self.dot(self.sub(point, position), forward))
        half = math.tan(math.radians(carbine.camera().fov) * 0.5)
        return max(self.vw().height(), 1) * 0.5 / (depth * half)

    def gizmo_view(self) -> GizmoView:
        return GizmoView(self.project_point, self.pixels_per_meter)

    def screen_ray(self, point):
        position, forward, right, up = self.camera_basis()
        w = max(self.vw().width(), 1)
        h = max(self.vw().height(), 1)
        half = math.tan(math.radians(carbine.camera().fov) * 0.5)
        sx = (point.x() - w * 0.5) / (h * 0.5) * half
        sy = (h * 0.5 - point.y()) / (h * 0.5) * half
        direction = self.normal(tuple(forward[i] + right[i] * sx + up[i] * sy
                                      for i in range(3)))
        return position, direction

    def place_cursor(self, point) -> None:
        """Drop the 3D cursor on the floor where the pointer aims."""
        position, direction = self.screen_ray(point)
        if abs(direction[2]) < 1e-5:
            return
        plane_z = carbine.groundHeight
        t = (plane_z - position[2]) / direction[2]
        if t <= 0:
            return
        hit = (position[0] + direction[0] * t, position[1] + direction[1] * t, plane_z)
        self.cursor3d = hit
        self.vw().update()
        self.log(f"3D cursor → {hit[0]:.2f}, {hit[1]:.2f}, {hit[2]:.2f}", "success")

    def draw_cursor3d(self, painter: QtGui.QPainter) -> None:
        if self.cursor3d is None or self.player.enabled:
            return
        centre = self.project_point(self.cursor3d)
        if centre is None:
            return
        x, y = centre
        colour = QtGui.QColor(style.PALETTE["accent"])
        painter.setBrush(QtCore.Qt.BrushStyle.NoBrush)
        painter.setPen(QtGui.QPen(colour, 1.6))
        painter.drawEllipse(QtCore.QPointF(x, y), 7, 7)
        painter.drawLine(QtCore.QPointF(x - 10, y), QtCore.QPointF(x + 10, y))
        painter.drawLine(QtCore.QPointF(x, y - 10), QtCore.QPointF(x, y + 10))
        painter.setBrush(QtGui.QBrush(colour))
        painter.setPen(QtCore.Qt.PenStyle.NoPen)
        painter.drawEllipse(QtCore.QPointF(x, y), 2, 2)

    def selection_origin(self):
        node = self.selected
        if not supports(node, "position"):
            return None
        return vec(node.position)

    def viewport_projector(self):
        """A cheap projector reused for every vertex of a mesh outline."""
        position, forward, right, up = self.camera_basis()
        h = max(self.vw().height(), 1)
        w = max(self.vw().width(), 1)
        half = math.tan(math.radians(carbine.camera().fov) * 0.5)

        def project(point):
            relative = self.sub(point, position)
            depth = self.dot(relative, forward)
            if depth <= 0:
                return None
            x = w * 0.5 + self.dot(relative, right) / (depth * half) * h * 0.5
            y = h * 0.5 - self.dot(relative, up) / (depth * half) * h * 0.5
            return x, y
        return project

    def draw_viewport_overlays(self, painter: QtGui.QPainter) -> None:
        if self.fly_mode:
            return
        projector = self.viewport_projector()
        painter.setPen(QtGui.QPen(QtGui.QColor(style.PALETTE["accent"]), 1.4))
        for node in list(self.selection):
            if not supports(node, "name") or not supports(node, "position") \
                    or node.name.startswith("__EB_"):
                continue
            try:
                segments = outline_edges(node, projector, vec(carbine.camera().position))
            except Exception as error:
                self.report_error("outline", error)
                segments = []
            for a, b in segments:
                painter.drawLine(QtCore.QPointF(*a), QtCore.QPointF(*b))
        origin = self.selection_origin()
        if origin is not None:
            mode = self.transform["mode"] if self.transform else self.gizmo_mode
            gizmo = Gizmo(self.gizmo_view(), mode)
            gizmo.active = (self.transform or {}).get("axis")
            gizmo.hover = self.gizmo.hover if self.gizmo and not self.transform else None
            self.gizmo = gizmo
            gizmo.draw(painter, origin)
        self.draw_cursor3d(painter)

    def camera_position(self) -> None:
        yaw = math.radians(self.orbit["yaw"])
        pitch = math.radians(self.orbit["pitch"])
        distance = self.orbit["distance"]
        carbine.camera().position = (
            self.focus[0] + distance * math.cos(pitch) * math.cos(yaw),
            self.focus[1] + distance * math.cos(pitch) * math.sin(yaw),
            self.focus[2] + distance * math.sin(pitch),
        )
        carbine.camera().lookAt(self.focus)

    def aim_camera(self) -> None:
        self.camera_position()

    def reset_view(self) -> None:
        self.orbit = {"yaw": 35.0, "pitch": 18.0, "distance": 18.0}
        self.focus = (0.0, 0.0, 0.0)
        self.camera_position()
        self.log("View reset")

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
            self.orbit["yaw"] = (self.orbit["yaw"] - dx * 0.5) % 360
            self.orbit["pitch"] = max(-85, min(85, self.orbit["pitch"] + dy * 0.5))
        self.camera_position()

    def fly_rotate(self, dx, dy) -> None:
        self.orbit["yaw"] = (self.orbit["yaw"] - dx * 0.12) % 360
        self.orbit["pitch"] = max(-85, min(85, self.orbit["pitch"] + dy * 0.12))
        self.camera_position()

    def zoom_step(self, steps: int) -> None:
        self.orbit["distance"] = max(1.5, min(200, self.orbit["distance"] + steps))
        self.camera_position()

    def pick_at(self, point):
        origin, direction = self.screen_ray(point)
        nearest, best = None, None
        for node in self.all_nodes():
            if not supports(node, "position") or not supports(node, "name") \
                    or node.name.startswith("__EB_"):
                continue
            kind = str(getattr(node, "kind", "")).lower()
            if kind in ("world", "sky", "skyceiling", "spawnpoint"):
                continue
            distance = None
            try:
                distance = ray_hit_mesh(origin, direction, node)
            except Exception:
                distance = None
            if distance is not None and (nearest is None or distance < nearest):
                nearest, best = distance, node
        if best is not None:
            return best
        # Meshes without triangles (markers, empty groups) still get a centre hit.
        position, forward, right, up = self.camera_basis()
        w, h = max(self.vw().width(), 1), max(self.vw().height(), 1)
        half = math.tan(math.radians(carbine.camera().fov) * 0.5)
        for node in self.all_nodes():
            if not supports(node, "position") or not supports(node, "name") \
                    or node.name.startswith("__EB_"):
                continue
            relative = self.sub(vec(node.position), position)
            depth = self.dot(relative, forward)
            if depth <= 0:
                continue
            sx = w * 0.5 + self.dot(relative, right) / (depth * half) * h * 0.5
            sy = h * 0.5 - self.dot(relative, up) / (depth * half) * h * 0.5
            if math.hypot(point.x() - sx, point.y() - sy) <= 12:
                return node
        return None

    def viewport_press(self, point) -> None:
        if self.fly_mode:
            viewport = self.vw()
            if not viewport.locked:
                viewport.locked = True
                viewport.setCursor(Qt.CursorShape.BlankCursor)
                centre = viewport.rect().center()
                viewport.last_pointer = centre
                QtGui.QCursor.setPos(viewport.mapToGlobal(centre))
            return
        if self.transform:
            self.confirm_transform()
            return
        origin = self.selection_origin()
        if origin is not None and self.gizmo:
            axis = self.gizmo.hit_test((point.x(), point.y()), origin)
            if axis:
                self.start_transform(self.gizmo_mode, axis)
                return
        modifiers = QtWidgets.QApplication.keyboardModifiers()
        additive = bool(modifiers & (Qt.KeyboardModifier.ControlModifier |
                                     Qt.KeyboardModifier.ShiftModifier))
        self.select_node(self.pick_at(point), additive)

    def viewport_move(self, point) -> None:
        if self.fly_mode and self.vw().locked:
            return
        if self.transform:
            self.apply_transform(point.x() - self.transform["mouse"][0],
                                 point.y() - self.transform["mouse"][1])
            self.vw().update()
            return
        origin = self.selection_origin()
        if origin is not None:
            mode = self.transform["mode"] if self.transform else self.gizmo_mode
            gizmo = Gizmo(self.gizmo_view(), mode)
            hit = gizmo.hit_test((point.x(), point.y()), origin)
            if hit != getattr(self.gizmo, "hover", None):
                self.gizmo = gizmo
                self.gizmo.hover = hit
                self.vw().setCursor(Qt.CursorShape.CrossCursor if hit
                                    else Qt.CursorShape.ArrowCursor)
                self.vw().update()

    def viewport_release(self) -> None:
        pass

    def build_object_menu(self, node):
        """One context menu for the scene tree and the viewport."""
        if not supports(node, "name"):
            return None
        if node not in self.selection:
            self.select_node(node)
        menu = QtWidgets.QMenu()
        menu.addAction(style.icon("edit"), "Rename…", lambda: self.rename_node(node))
        menu.addAction(style.icon("duplicate"), "Duplicate", self.copy_node)
        menu.addSeparator()
        menu.addAction(style.icon("move"), "Move  G", lambda: self.start_transform("move"))
        menu.addAction(style.icon("rotate"), "Rotate  R", lambda: self.start_transform("rotate"))
        menu.addAction(style.icon("scale"), "Scale  S", lambda: self.start_transform("scale"))
        menu.addSeparator()
        menu.addAction(style.icon("frame"), "Frame", self.focus_selection)
        menu.addAction(style.icon("link"), "Union", self.union_selection)
        add = menu.addMenu(style.icon("plus"), "Add property")
        add.addAction(style.icon("material"), "Procedural material…",
                      lambda n=node: self.open_material_dialog(n))
        add.addAction(style.icon("collision"), "Enable collision",
                      lambda n=node: self.enable_flag(n, "collision"))
        add.addAction(style.icon("physics"), "Enable gravity",
                      lambda n=node: self.enable_flag(n, "gravity"))
        add.addAction(style.icon("vehicle"), "Make driveable",
                      lambda n=node: self.enable_flag(n, "driveable"))
        menu.addAction(style.icon("trash"), "Delete", self.delete_node)
        return menu

    def object_menu(self, node, position=None) -> None:
        menu = self.build_object_menu(node)
        if menu is not None:
            style.exec_menu(menu, position or QtGui.QCursor.pos(), self)

    def viewport_context_menu(self, point) -> None:
        node = self.pick_at(point)
        if node is None:
            menu = QtWidgets.QMenu()
            menu.addAction(style.icon("plus"), "Add…", self.add_menu)
            menu.addAction(style.icon("refresh"), "Reset view", self.reset_view)
            style.exec_menu(menu, QtGui.QCursor.pos(), self)
        else:
            self.object_menu(node)

    def rename_node(self, node) -> None:
        if not supports(node, "name"):
            return
        before = node.name
        self.centre_modal()
        name, accepted = QtWidgets.QInputDialog.getText(
            self, "Rename", "Name:", text=before)
        if not accepted or not name.strip() or name.strip() == before:
            return
        node.name = name.strip()
        self.undo_stack.changed_attr(node, "name", before, node.name)
        self.refresh_all()
        self.log(f"Renamed {before} → {node.name}", "success")

    def open_material_dialog(self, node) -> None:
        if not supports(node, "texture"):
            self.log(f"{node.name} cannot be skinned", "warning")
            return
        dialog = MaterialDialog(self, self.project_root)
        if dialog.exec() != QtWidgets.QDialog.DialogCode.Accepted:
            return
        values = dialog.values()
        out = self.project_root / "Materials"
        try:
            out.mkdir(parents=True, exist_ok=True)
            path = carbine.procedural.texture(
                values["surface"], variation=values["variation"] or None,
                quality=values["quality"], seed=values["seed"], out=str(out))
        except Exception as error:
            self.log(f"Material failed: {error}", "error")
            return
        before = {attr: getattr(node, attr, None)
                  for attr in ("texture", "color", "transparent")}
        node.texture = path
        with contextlib.suppress(Exception):
            node.color = values["color"]
            node.transparent = values["transparent"]
        commands = [SetAttr(node, attr, before[attr], getattr(node, attr, None),
                            "Material")
                    for attr in before]
        self.undo_stack.push(Batch("Material", commands))
        self.refresh_all()
        self.log(f"Material baked to {path}", "success")

    def apply_procedural_texture(self, node, surface: str) -> None:
        if not supports(node, "texture"):
            self.log(f"{node.name} cannot be skinned", "warning")
            return
        try:
            path = carbine.procedural.texture(surface, seed=node.name)
        except Exception as error:
            self.log(f"Texture failed: {error}", "error")
            return
        before = getattr(node, "texture", None)
        node.texture = path
        self.undo_stack.changed_attr(node, "texture", before, path, "Texture")
        self.refresh_all()
        self.log(f"Skinned {node.name} with {surface}", "success")

    def enable_flag(self, node, attr: str) -> None:
        if not supports(node, attr):
            self.log(f"{node.name} has no {attr}", "warning")
            return
        before = getattr(node, attr)
        setattr(node, attr, True)
        self.undo_stack.changed_attr(node, attr, before, True, attr.title())
        self.refresh_all()
        self.log(f"{node.name}: {attr} on", "success")

    def set_gizmo_mode(self, mode: str) -> None:
        self.gizmo_mode = mode
        for button in self.findChildren(QtWidgets.QToolButton, "iconButton"):
            if button.property("gizmoMode"):
                button.setChecked(button.property("gizmoMode") == mode)
        self.log(f"Gizmo: {mode}")
        self.vw().update()

    def apply_transform(self, dx: float, dy: float) -> None:
        transform = self.transform
        if not transform:
            return
        live = [(node, before) for node, before in transform["nodes"]
                if supports(node, "name")]
        if len(live) != len(transform["nodes"]):
            transform["nodes"] = live
            if not live:
                self.transform = None
                self.log("Selection was removed — transform cancelled", "warning")
                return
        spec = transform.get("axis")
        axes = locked_axes(spec)
        mode = transform["mode"]
        origin = transform["nodes"][0][1][0]
        gizmo = Gizmo(self.gizmo_view(), mode)
        amounts = {axis: gizmo.amount(axis, dx, dy, origin) for axis in axes}
        for node, before in transform["nodes"]:
            if mode == "move":
                if spec:
                    values = list(vec(node.position))
                    for axis in axes:
                        index = "xyz".index(axis)
                        values[index] = before[0][index] + amounts[axis]
                    node.position = tuple(values)
                else:
                    _p, _f, right, up = transform["basis"]
                    scale = transform["scale"]
                    values = list(before[0])
                    for i in range(3):
                        values[i] += right[i] * dx * scale - up[i] * dy * scale
                    node.position = tuple(values)
            elif mode == "rotate" and supports(node, "rotationEuler"):
                values = list(before[1])
                if spec:
                    for axis in axes:
                        index = "xyz".index(axis)
                        values[index] += amounts[axis]
                else:
                    values[2] += (dx - dy) * 0.5
                node.rotationEuler = tuple(values)
            elif mode == "scale" and supports(node, "size"):
                values = list(before[2])
                if spec:
                    for axis in axes:
                        index = "xyz".index(axis)
                        values[index] = max(0.01, before[2][index] *
                                            max(0.05, 1 + amounts[axis]))
                else:
                    factor = max(0.05, 1 + (dx - dy) * 0.01)
                    values = [max(0.01, v * factor) for v in values]
                node.size = tuple(values)
        carbine.step(0)
        if mode == "scale":
            for node, _before in transform["nodes"]:
                self.autoscale_node_textures(node)
        if mode == "move":
            for node, _before in transform["nodes"]:
                self.snap_position(node)

    def snap_position(self, node, threshold: float = 0.35) -> None:
        if not hasattr(node, "size"):
            return
        position = list(vec(node.position))
        size = vec(node.size)
        best = None
        for other in self.all_nodes():
            if other is node or other.name.startswith("__EB_") \
                    or not hasattr(other, "position") or not hasattr(other, "size"):
                continue
            op, os = vec(other.position), vec(other.size)
            for axis in range(3):
                others = [i for i in range(3) if i != axis]
                if any(abs(position[i] - op[i]) > (size[i] + os[i]) * 0.5 + threshold
                       for i in others):
                    continue
                mine = (position[axis] - size[axis] * 0.5, position[axis] + size[axis] * 0.5)
                theirs = (op[axis] - os[axis] * 0.5, op[axis] + os[axis] * 0.5)
                for delta in (theirs[0] - mine[1], theirs[1] - mine[0]):
                    if abs(delta) <= threshold and (best is None or abs(delta) < abs(best[0])):
                        best = (delta, axis, other.name)
        if best:
            delta, axis, _name = best
            position[axis] += delta
            node.position = tuple(position)
            carbine.step(0)

    def start_transform(self, mode: str, axis: str | None = None) -> None:
        if not self.selection:
            self.log("Nothing selected", "warning")
            return
        self.gizmo_mode = mode
        nodes = []
        for node in self.selection:
            if not supports(node, "name") or not supports(node, "position"):
                continue
            nodes.append((node, (
                vec(node.position),
                vec(getattr(node, "rotationEuler", (0, 0, 0))),
                vec(getattr(node, "size", (1, 1, 1))),
            )))
        if not nodes:
            self.log("Selection cannot be transformed", "warning")
            return
        origin = nodes[0][1][0]
        depth = max(1.0, self.dot(self.sub(origin, vec(carbine.camera().position)),
                                  self.camera_basis()[1]))
        pointer = self.vw().mapFromGlobal(QtGui.QCursor.pos())
        self.transform = {
            "mode": mode, "nodes": nodes,
            "mouse": (pointer.x(), pointer.y()),
            "basis": self.camera_basis(),
            "scale": 2 * math.tan(math.radians(carbine.camera().fov) * 0.5) * depth
                     / max(self.vw().height(), 1),
            "axis": axis,
        }
        self.vw().update()
        self.log(f"{mode.title()} · X/Y/Z lock · type a number · click confirm · Esc cancel",
                 "warning")

    def cancel_transform(self) -> None:
        transform = self.transform
        self.transform = None
        self.vw().update()
        if not transform:
            return
        for node, before in transform["nodes"]:
            if not supports(node, "name"):
                continue
            node.position = before[0]
            if supports(node, "rotationEuler"):
                node.rotationEuler = before[1]
            if supports(node, "size"):
                node.size = before[2]
        self.log("Cancelled", "warning")

    def confirm_transform(self) -> None:
        transform = self.transform
        if transform and not transform.get("skip_undo"):
            commands = []
            for node, before in transform["nodes"]:
                if not supports(node, "name"):
                    continue
                for index, attr in enumerate(("position", "rotationEuler", "size")):
                    if not supports(node, attr):
                        continue
                    current = plain_value(getattr(node, attr))
                    if plain_value(before[index]) != current:
                        commands.append(SetAttr(node, attr, before[index], current,
                                                "Transform"))
            if commands:
                self.undo_stack.push(Batch("Transform", commands))
        if transform:
            self.log("Transform applied", "success")
        self.transform = None
        self.vw().update()

    def show_numeric(self, first: str) -> None:
        if self.numeric is None:
            self.numeric = QtWidgets.QLineEdit(self.vw())
            self.numeric.setObjectName("number")
            self.numeric.returnPressed.connect(self.commit_numeric)
        self.numeric.setParent(self.vw())
        self.numeric.setGeometry(12, self.vw().height() - 44, 150, 26)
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
        transform = self.transform
        spec = transform.get("axis")
        axes = locked_axes(spec)
        indices = ["xyz".index(axis) for axis in axes]
        mode = transform["mode"]
        field = mode_to_field(mode)
        field_index = ("position", "rotationEuler", "size").index(field)
        before_values = []
        for node, before in transform["nodes"]:
            if not supports(node, "name"):
                continue
            old = before[field_index]
            if mode == "move":
                values = list(vec(node.position))
                for index in indices:
                    values[index] = value
                node.position = tuple(values)
            elif mode == "rotate" and supports(node, "rotationEuler"):
                values = list(vec(node.rotationEuler))
                for index in indices:
                    values[index] = value
                node.rotationEuler = tuple(values)
            elif mode == "scale" and supports(node, "size"):
                values = list(vec(node.size))
                for index in indices:
                    values[index] = value
                node.size = tuple(values)
            before_values.append((node, old))
        carbine.step(0)
        if mode == "scale":
            for node, _old in before_values:
                self.autoscale_node_textures(node)
        self.numeric.hide()
        self.transform["skip_undo"] = True
        self.confirm_transform()
        label = "+".join(axis.upper() for axis in axes)
        commands = [SetAttr(node, field, old, getattr(node, field, old),
                            f"{mode.title()} {label}")
                    for node, old in before_values
                    if plain_value(old) != plain_value(getattr(node, field, old))]
        if commands:
            self.undo_stack.push(Batch(f"{mode.title()} {label}", commands))
        self.log(f"{mode.title()} {label} = {value}", "success")

    def toggle_fly(self) -> None:
        self.fly_mode = not self.fly_mode
        self.held_keys.clear()
        if self.fly_mode:
            self.vw().setFocus()
            self.log("Fly: click viewport to lock · WASD + mouse · Esc exits", "warning")
        else:
            for viewport in self.viewports:
                viewport.locked = False
                viewport.unsetCursor()
            self.log("Fly off")

    def fly_step(self) -> None:
        if not self.fly_mode or not self.held_keys:
            return
        position, forward, right, _up = self.camera_basis()
        speed = 3.5 * max(carbine.dt(), 0.001)
        f = (Qt.Key.Key_W in self.held_keys) - (Qt.Key.Key_S in self.held_keys)
        r = (Qt.Key.Key_D in self.held_keys) - (Qt.Key.Key_A in self.held_keys)
        self.focus = tuple(self.focus[i] + forward[i] * f * speed + right[i] * r * speed
                           for i in range(3))
        self.camera_position()

    # ---- APIs ------------------------------------------------------------
    def log(self, message: str, kind: str = "normal") -> None:
        for widget in (getattr(self, "layout_output", None),
                       getattr(self, "build_output", None),
                       getattr(self, "animate_output", None),
                       getattr(self, "code_dock_output", None)):
            if widget is not None:
                widget.write(message, kind)

    def invert_selection(self) -> None:
        self.select_nodes([node for node in self.all_nodes() if node not in self.selection])

    def add_kind(self, kind: str, *, ui: bool = False, parent=None) -> None:
        if ui:
            node = carbine.ui.new(kind, parent=parent)
            if node not in self.ui_nodes:
                self.ui_nodes.append(node)
        else:
            node = carbine.new(kind, parent=parent)
            if self.cursor3d is not None and supports(node, "position"):
                with contextlib.suppress(Exception):
                    node.position = self.cursor3d
            if kind == "cylinder" and supports(node, "size"):
                with contextlib.suppress(Exception):
                    node.size = (2.0, 2.0, 2.0)
            elif kind == "cone" and supports(node, "size"):
                with contextlib.suppress(Exception):
                    node.size = (2.0, 2.0, 3.0)
        record = NodeRecord.capture(node)
        record.handle = node
        self.undo_stack.push(Structural([record], f"Add {kind}", deleting=False))
        self.log(f"Added {kind}: {node.name}", "success")
        self.select_node(node)
        self.refresh_all()

    def duplicate_selected(self) -> None:
        copies = []
        records = []
        for node in self.selection:
            with contextlib.suppress(Exception):
                result = carbine.duplicate(node)
            for copy in result or []:
                record = NodeRecord.capture(copy)
                record.handle = copy
                records.append(record)
                copies.append(copy)
        if records:
            self.undo_stack.push(Structural(records, "Duplicate", deleting=False))
            self.select_nodes(copies)
            self.log(f"Duplicated {len(copies)} object(s)", "success")
            self.refresh_all()

    def copy_node(self) -> None:
        self.duplicate_selected()

    def delete_nodes(self, nodes) -> None:
        records = []
        for node in nodes:
            if node is None:
                continue
            record = NodeRecord.capture(node)
            record.handle = node
            records.append(record)
        if not records:
            return
        self.undo_stack.push(Structural(records, "Delete", deleting=True))
        for record in records:
            with contextlib.suppress(Exception):
                record.handle.destroy()
            record.handle = None
        self.clear_selection()
        self.refresh_all()
        self.log(f"Deleted {len(records)} object(s)")

    def delete_node(self) -> None:
        self.delete_nodes(list(self.selection))

    def focus_selection(self) -> None:
        if self.selected and hasattr(self.selected, "position"):
            self.focus = vec(self.selected.position)
            self.camera_position()
            self.log(f"Framed {self.selected.name}")

    def pick_path(self, path: str, name: str | None = None, open_: bool = False) -> None:
        if open_:
            self.open_in_code(path)
            return
        for node in self.all_nodes():
            if node.name == name:
                self.select_node(node)
                return
        self.clear_selection()

    def pick_nodes(self, nodes) -> None:
        self.select_nodes(nodes)

    def select_mode(self, name: str) -> None:
        if name == "Code":
            name = "Script"  # older callers used the two-workspace name
        self.workspace = name
        for key, button in self.workspaces.items():
            button.setChecked(key == name)
        self.pages.setCurrentIndex(WORKSPACES.index(name) if name in WORKSPACES else 0)
        self.refresh_all()
        self.log(f"Workspace: {name}")
        self.update_status()

    def toggle_side(self) -> None:
        self.side_visible = not self.side_visible
        for view in self.scene_views + self.property_views:
            view.setVisible(self.side_visible)
        self.log(f"Side panel {'shown' if self.side_visible else 'hidden'}")

    def set_shading(self, name: str) -> None:
        carbine.lightType = name
        self.log(f"Shading: {name}")

    def new_scene(self) -> None:
        carbine.destroy("all")
        carbine.new("World")
        self.undo_stack.clear()
        self.build_grid()
        self.collect_ui_nodes()
        self.project = None
        self.clear_selection()
        self.refresh_all()
        self.log("New scene")

    def save_project(self, folder: str | None = None) -> None:
        if folder is None:
            self.centre_modal()
            folder, _ = QtWidgets.QFileDialog.getSaveFileName(self, "Save project")
        if not folder:
            return
        hidden = [node for node in carbine.objects() if node.name.startswith("__EB_")]
        for node in hidden:
            node.destroy()
        try:
            self.project = carbine.saveProject(folder)
        except Exception as error:
            self.build_grid()
            QtWidgets.QMessageBox.warning(self, "Enginebay", str(error))
            return
        self.build_grid()
        self.project_root = Path(folder)
        for view in self.scene_views:
            view.root = self.project_root
        self.refresh_all()
        self.log(f"Saved {self.project}", "success")
        self.status_project.setText(f"{self.adapter} | {self.project}")

    def open_project(self) -> None:
        self.centre_modal()
        folder = QtWidgets.QFileDialog.getExistingDirectory(self, "Open project")
        if not folder:
            return
        try:
            carbine.loadProject(folder)
        except Exception as error:
            QtWidgets.QMessageBox.warning(self, "Enginebay", str(error))
            return
        self.project_root = Path(folder)
        self.project = folder
        self.undo_stack.clear()
        self.build_grid()
        self.collect_ui_nodes()
        for view in self.scene_views:
            view.root = self.project_root
        self.refresh_all()
        self.status_project.setText(f"{self.adapter} | {self.project}")
        self.log(f"Opened {folder}", "success")

    def import_file(self, path: str | None = None) -> None:
        if path is None:
            self.centre_modal()
            path, _ = QtWidgets.QFileDialog.getOpenFileName(self, "Import file")
        if not path:
            return
        source = Path(path).resolve()
        destination = (self.project_root / source.name).resolve()
        if source != destination:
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
            node = carbine.new("video", name=source.stem)
            node.source = str(destination)
        elif suffix in (".wav", ".mp3"):
            node = carbine.new("sound", name=source.stem)
            node.source = str(destination)
        elif suffix in (".ktx2", ".png", ".jpg", ".jpeg", ".webp"):
            image = destination
            if suffix != ".ktx2":
                try:
                    image = Path(carbine.packager.image(str(destination)))
                except (ValueError, OSError) as error:
                    self.log(f"Could not pack image: {error}", "error")
                    return
            node = carbine.new("cube", name=source.stem)
            node.texture = str(image)
        elif suffix in (".py", ".txt", ".md", ".ron"):
            self.open_in_code(destination)
        if node is not None:
            if supports(node, "collision"):
                node.collision = True
                node.collisionType = "mesh"
            self.autoscale_node_textures(node)
            record = NodeRecord.capture(node)
            record.handle = node
            self.undo_stack.push(Structural([record], "Import", False))
            self.select_node(node)
        self.refresh_all()
        self.log(f"Imported {destination.name}", "success")

    def import_blend_dialog(self, path: str | None = None) -> None:
        if path is None:
            self.centre_modal()
            path, _ = QtWidgets.QFileDialog.getOpenFileName(
                self, "Import Blender", str(Path.home()), "Blender (*.blend)")
        if not path:
            return
        try:
            names = carbine.blendObjects(path)
        except (ValueError, RuntimeError) as error:
            QtWidgets.QMessageBox.warning(self, "Enginebay", str(error))
            return
        self.centre_modal()
        choice, accepted = QtWidgets.QInputDialog.getItem(
            self, "Import Blender", "Object:", ["all"] + names, 0, False)
        if not accepted or not choice:
            return
        try:
            result = carbine.importBlend(path, object=choice)
        except (ValueError, RuntimeError) as error:
            QtWidgets.QMessageBox.warning(self, "Enginebay", str(error))
            return
        created = result if isinstance(result, list) else [result]
        records = []
        for node in created:
            record = NodeRecord.capture(node)
            record.handle = node
            records.append(record)
        if records:
            self.undo_stack.push(Structural(records, "Import Blender", False))
            self.select_nodes(created)
        self.refresh_all()
        self.log(f"Imported {len(created)} Blender object(s)", "success")

    def drop_file(self, path: str) -> None:
        if path.lower().endswith(".blend"):
            self.import_blend_dialog(path)
        else:
            self.import_file(path)

    def open_in_code(self, path: str):
        self.select_mode("Script")
        return self.code_tabs.open(path)

    def current_editor(self):
        return self.code_tabs.current()

    # ---- menus -----------------------------------------------------------
    def build_add_menu(self) -> QtWidgets.QMenu:
        menu = QtWidgets.QMenu(self)
        obj = menu.addMenu(style.icon("cube"), "Object")
        for kind in KINDS:
            obj.addAction(style.icon(KIND_ICONS.get(kind, "cube")), kind.title(),
                          lambda k=kind: self.add_kind(k))
        ui = menu.addMenu(style.icon("viewport"), "UI (2D overlay)")
        for kind in UI_KINDS:
            glyph = {"text": "text", "image": "image", "video": "video",
                     "circle": "circle", "hexagon": "hexagon",
                     "triangle": "triangle"}.get(kind, "square")
            ui.addAction(style.icon(glyph), kind.title(),
                         lambda k=kind: self.add_kind(k, ui=True))
        phys = menu.addMenu(style.icon("physics"), "Physics")
        for kind in carbine.physics.kinds():
            phys.addAction(style.icon("warning"), kind.title(),
                           lambda k=kind: self.add_disaster(k))
        proc = menu.addMenu(style.icon("procedural"), "Procedural")
        proc.addAction(style.icon("terrain"), "Map", self.add_map)
        proc.addAction(style.icon("cube"), "Building", self.add_building)
        proc.addAction(style.icon("particle"), "Rain", self.add_rain)
        text = menu.addMenu(style.icon("txt"), "Text File")
        for suffix, label in ((".py", "Python"), (".md", "Markdown"), (".txt", "Text")):
            text.addAction(style.icon(suffix.lstrip(".")), label,
                           lambda s=suffix: self.add_text_file(s))
        return menu

    def add_menu(self) -> None:
        self.build_add_menu().exec(QtGui.QCursor.pos())

    def add_map(self) -> None:
        node = carbine.procedural.map()
        record = NodeRecord.capture(node)
        record.handle = node
        self.undo_stack.push(Structural([record], "Add map", False))
        self.select_node(node)
        self.refresh_all()
        self.log(f"Added map: {node.name}", "success")

    def add_building(self) -> None:
        node = carbine.procedural.building()
        record = NodeRecord.capture(node)
        record.handle = node
        self.undo_stack.push(Structural([record], "Add building", False))
        self.select_node(node)
        self.refresh_all()
        self.log(f"Added building: {node.name}", "success")

    def add_rain(self) -> None:
        node = carbine.atmosphere.new("rain")
        self.select_node(node)
        self.refresh_all()
        self.log(f"Added rain: {node.name}", "success")

    def add_disaster(self, kind: str) -> None:
        try:
            disaster = carbine.physics.new(kind)
            with contextlib.suppress(Exception):
                disaster.stop()
        except Exception as error:
            self.log(f"Disaster failed: {error}", "error")
            return
        self.disasters.append(disaster)
        self.log(f"Added {kind} — stopped until started", "success")
        self.refresh_properties()

    def add_text_file(self, suffix: str) -> None:
        index = 1
        while True:
            path = self.project_root / f"Untitled{index}{suffix}"
            if not path.exists():
                break
            index += 1
        path.write_text(f"# Enginebay'N3{suffix}\n" if suffix in (".py", ".md") else "",
                        encoding="utf-8")
        self.refresh_all()
        self.open_in_code(str(path))
        self.log(f"Created {path.name}", "success")

    def command_palette(self) -> None:
        commands = {
            "Add Cube": lambda: self.add_kind("cube"),
            "Add Sphere": lambda: self.add_kind("sphere"),
            "Add Light": lambda: self.add_kind("light"),
            "Add Map": self.add_map,
            "Delete Selected": self.delete_node,
            "Duplicate Selected": self.duplicate_selected,
            "Move": lambda: self.start_transform("move"),
            "Rotate": lambda: self.start_transform("rotate"),
            "Scale": lambda: self.start_transform("scale"),
            "Frame Selected": self.focus_selection,
            "Select All": self.select_all,
            "Reset View": self.reset_view,
            "Play / Stop": self.toggle_play,
            "Toggle Theme": lambda: self.log("Enginebay ships dark — KDE × Blender × VS Code"),
            "New Scene": self.new_scene,
            "Save Project": self.save_project,
            "Open Project": self.open_project,
            "Toggle Side Panel": self.toggle_side,
            "Nick Eh 30": lambda: self.log(carbine.nick(), "success"),
        }
        Picker(self, "Commands", list(commands), lambda name: commands[name]()).exec()

    def toggle_play(self) -> None:
        self.player.enabled = not self.player.enabled
        if self.player.enabled:
            self.vw().setFocus()
            with contextlib.suppress(Exception):
                self.player.grabMouse = True
            self.run_project_script()
            self.log("Play — WASD + mouse · 1/3 view · F5 stop", "success")
        else:
            with contextlib.suppress(Exception):
                self.player.grabMouse = False
            self.log("Stop", "normal")

    def run_project_script(self) -> None:
        """Run the project's main.py, the same entry a shipped build uses."""
        if not self.project_root:
            return
        script = Path(self.project_root) / "main.py"
        if not script.is_file():
            self.log("No main.py in the project — playing the scene as-is", "warning")
            return
        namespace = {"carbine": carbine, "app": self, "__name__": "__main__",
                     "__file__": str(script)}
        try:
            code = compile(script.read_text(encoding="utf-8"), str(script), "exec")
            exec(code, namespace)
            self.log(f"Ran {script.name}", "success")
        except Exception as error:
            self.log(f"{script.name}: {error}", "error")

    def player_key(self, name: str, down: bool) -> None:
        with contextlib.suppress(Exception):
            carbine.injectKey(name, down)

    def player_mouse(self, dx: float, dy: float) -> None:
        with contextlib.suppress(Exception):
            carbine.injectMouse(dx, dy)

    def player_body_candidates(self):
        """Authored world nodes that can be worn as the player's body."""
        candidates = []
        for node in self.all_nodes():
            if str(getattr(node, "name", "")).startswith("__EB_"):
                continue
            if not supports(node, "position") or not supports(node, "kind"):
                continue
            if str(node.kind).lower() in ("world", "sky", "skyceiling", "spawnpoint"):
                continue
            candidates.append(node)
        return candidates

    def set_player_body(self, node) -> None:
        if node is None:
            with contextlib.suppress(Exception):
                self.player.body = None
            self.log("Player body cleared")
            return
        try:
            self.player.body = node
        except Exception as error:
            self.log(f"Cannot wear {node.name}: {error}", "error")
            return
        self.log(f"Player wears {node.name}", "success")
        self.refresh_properties()

    def place_player(self, where: str) -> None:
        """Explicit placement only — nothing moves the player on its own."""
        feet = None
        if where == "cursor":
            feet = self.cursor3d
        elif where == "selection" and self.selected is not None \
                and supports(self.selected, "position"):
            feet = vec(self.selected.position)
        elif where == "spawn":
            spawn = next((node for node in self.all_nodes()
                          if supports(node, "kind") and node.kind == "spawnpoint"), None)
            if spawn is not None and supports(spawn, "position"):
                feet = vec(spawn.position)
            else:
                self.log("No spawnpoint in the scene", "warning")
                return
        elif where == "origin":
            feet = (0.0, 0.0, carbine.groundHeight)
        if feet is None:
            self.log("Set the 3D cursor or select a node first", "warning")
            return
        with contextlib.suppress(Exception):
            self.player.position = tuple(feet)
        self.log(f"Player placed {where}: {tuple(round(v, 2) for v in feet)}", "success")
        self.refresh_properties()

    def add_player_model(self, path: str | None = None) -> None:
        if path is None:
            self.centre_modal()
            path, _ = QtWidgets.QFileDialog.getOpenFileName(
                self, "Player body model", str(Path.home()), "GLB (*.glb)")
        if not path:
            return
        source = Path(path)
        try:
            node = carbine.new("model", name=source.stem)
            node.model = str(source)
            node.position = vec(self.player.position)
            if supports(node, "collision"):
                node.collision = True
                node.collisionType = "mesh"
        except Exception as error:
            self.log(f"Player model failed: {error}", "error")
            return
        record = NodeRecord.capture(node)
        record.handle = node
        self.undo_stack.push(Structural([record], "Player model", False))
        self.set_player_body(node)
        self.select_node(node)
        self.refresh_all()
        self.log(f"Player body model: {source.name}", "success")

    def toggle_time(self) -> None:
        self.time_frozen = not self.time_frozen
        self.log("Time frozen — place and edit freely" if self.time_frozen
                 else "Time running", "warning" if self.time_frozen else "success")
        self.update_status()

    # ---- keyboard --------------------------------------------------------
    def eventFilter(self, obj, event) -> bool:
        if event.type() == QtCore.QEvent.Type.KeyRelease:
            self.held_keys.discard(event.key())
            if self.player.enabled:
                name = PLAYER_KEYS.get(event.key())
                if name:
                    self.player_key(name, False)
            return False
        if event.type() != QtCore.QEvent.Type.KeyPress:
            return False
        if any(isinstance(top, (QtWidgets.QMenu, QtWidgets.QDialog)) and top.isVisible()
               for top in QtWidgets.QApplication.topLevelWidgets()):
            return False
        focus = self.focusWidget()
        typing = isinstance(focus, (QtWidgets.QLineEdit, QtWidgets.QPlainTextEdit,
                                    QtWidgets.QTextEdit, QtWidgets.QComboBox,
                                    QtWidgets.QAbstractSpinBox))
        key, mods = event.key(), event.modifiers()
        ctrl = bool(mods & Qt.KeyboardModifier.ControlModifier)
        shift = bool(mods & Qt.KeyboardModifier.ShiftModifier)
        alt = bool(mods & Qt.KeyboardModifier.AltModifier)
        viewport_focus = focus is self.vw() or self.vw().isAncestorOf(focus)
        # While typing in any text field, plain characters stay with the field;
        # only global shortcuts (Esc, F3, F5, Ctrl/Alt combos) pass through.
        if typing and not ctrl and not alt and key not in (
                Qt.Key.Key_Escape, Qt.Key.Key_F3, Qt.Key.Key_F5, Qt.Key.Key_F6,
                Qt.Key.Key_F4):
            return False

        if key == Qt.Key.Key_F3:
            self.command_palette(); return True
        if key == Qt.Key.Key_F5:
            self.toggle_play(); return True
        if key == Qt.Key.Key_F6:
            self.toggle_time(); return True
        if key == Qt.Key.Key_F4:
            self.toggle_ui_layer(); return True
        if key == Qt.Key.Key_Escape:
            if self.numeric:
                self.numeric.hide()
            if self.fly_mode:
                self.toggle_fly()
            self.cancel_transform()
            self.clear_selection()
            return True
        if ctrl and key == Qt.Key.Key_S:
            if self.code_tabs.current() and focus is not self.vw():
                self.code_tabs.save_current()
            else:
                self.save_project()
            return True
        if ctrl and key == Qt.Key.Key_O:
            self.open_project(); return True
        if ctrl and key == Qt.Key.Key_N:
            self.new_scene(); return True
        if ctrl and key == Qt.Key.Key_Z:
            (self.do_redo if shift else self.do_undo)(); return True
        if ctrl and key == Qt.Key.Key_Y:
            self.do_redo(); return True
        if shift and key == Qt.Key.Key_A:
            self.add_menu(); return True
        if shift and key == Qt.Key.Key_D:
            self.duplicate_selected(); return True
        if shift and key in (Qt.Key.Key_QuoteLeft, Qt.Key.Key_AsciiTilde):
            self.toggle_fly(); return True
        if self.fly_mode and key in (Qt.Key.Key_W, Qt.Key.Key_A, Qt.Key.Key_S, Qt.Key.Key_D):
            self.held_keys.add(key); return True

        if self.player.enabled:
            name = PLAYER_KEYS.get(key)
            if name:
                self.player_key(name, True)
                return True
            if key in (Qt.Key.Key_1, Qt.Key.Key_3):
                self.player.mode = "first" if key == Qt.Key.Key_1 else "third"
                return True
            if key == Qt.Key.Key_Escape:
                return True

        if self.transform is not None:
            if key in (Qt.Key.Key_X, Qt.Key.Key_Y, Qt.Key.Key_Z):
                axis = chr(key).lower()
                spec = f"!{axis}" if shift else axis
                self.transform["axis"] = spec
                self.vw().update()
                label = "+".join(a.upper() for a in locked_axes(spec))
                self.log(f"Axes {label}" + (" (excluded)" if shift else ""), "warning")
                return True
            if key == Qt.Key.Key_Period or key == Qt.Key.Key_Minus or Qt.Key.Key_0 <= key <= Qt.Key.Key_9:
                if event.text():
                    self.show_numeric(event.text()); return True
            if key == Qt.Key.Key_Return:
                self.confirm_transform(); return True

        if not viewport_focus:
            return False

        if key == Qt.Key.Key_N and not ctrl:
            self.toggle_side(); return True
        if key == Qt.Key.Key_G:
            self.start_transform("move"); return True
        if key == Qt.Key.Key_R:
            self.start_transform("rotate"); return True
        if key == Qt.Key.Key_S:
            self.start_transform("scale"); return True
        if key in (Qt.Key.Key_X, Qt.Key.Key_Delete):
            self.delete_node(); return True
        if key == Qt.Key.Key_A and not ctrl:
            self.select_all(); return True
        if alt and key == Qt.Key.Key_A:
            self.clear_selection(); return True
        if key == Qt.Key.Key_F:
            self.focus_selection(); return True
        if key == Qt.Key.Key_Home:
            self.reset_view(); return True
        if key in (Qt.Key.Key_1, Qt.Key.Key_2, Qt.Key.Key_3) and self.player.enabled:
            self.player.mode = ("first", "third", "first")[key - Qt.Key.Key_1]
            return True
        if not self.player.enabled and self.transform is None and not self.fly_mode \
                and (focus is self.vw() or self.vw().isAncestorOf(focus)):
            tab = {Qt.Key.Key_1: "World", Qt.Key.Key_2: "Object",
                   Qt.Key.Key_3: "Physics", Qt.Key.Key_4: "Player",
                   Qt.Key.Key_5: "Camera", Qt.Key.Key_6: "Atmosphere",
                   Qt.Key.Key_7: "Procedural", Qt.Key.Key_8: "Render"}.get(key)
            if tab:
                self.properties.select(tab)
                self.log(f"Panel: {tab}")
                return True
        return False

    def closeEvent(self, event) -> None:
        self.timer.stop()
        self.script_terminal.shutdown()
        carbine.end()
        super().closeEvent(event)


def locked_axes(spec) -> tuple[str, ...]:
    """'x' locks X; '!x' locks Y and Z (Shift+X in Blender)."""
    if not spec:
        return ("x", "y", "z")
    if isinstance(spec, str):
        if spec.startswith("!"):
            return tuple(axis for axis in "xyz" if axis != spec[1:])
        return (spec,)
    return tuple(spec)


def mode_to_field(mode: str) -> str:
    return {"move": "position", "rotate": "rotationEuler", "scale": "size"}.get(mode, "position")


def plain_value(value):
    if hasattr(value, "x") and hasattr(value, "y") and hasattr(value, "z"):
        return (value.x, value.y, value.z)
    return value


def plain_differs(a, b) -> bool:
    return plain_value(a) != plain_value(b)


def main() -> None:
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication(sys.argv)
    window = Enginebay()
    window.show()
    app.exec()


if __name__ == "__main__":
    main()
