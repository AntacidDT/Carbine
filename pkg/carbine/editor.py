"""Enginebay - Carbine's desktop editor in a Blender-inspired style.

    python -m carbine.editor

The layout stays the one we agreed on: Scene above Properties on the left, a
big viewport in the middle, and a VS Code style dock below with a real shell
terminal and a Python REPL. What Blender contributes is *style*: compact dark
headers, glyph icons, collapsible panels, drag-scrub numbers, an axis gizmo and
an orange work-light accent. No workspace/area imitation.

Every content verb is a public Carbine call, so the editor eats its own dogfood.
"""

from __future__ import annotations

import math
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

import carbine

from . import theme
from .editors import (
    ConsoleEditor, KINDS, OutlinerEditor, OutputEditor, PropertiesEditor,
    TerminalEditor, UsageEditor, ViewportEditor,
)
from .theme import glyph, rgba_to_png  # re-exported for tests
from .widgets import IconTabs, NumberField, Panel

VIEW_W = 800
VIEW_H = 450
FRAME_MS = 33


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


class ThemeToggle(tk.Canvas):
    """A rotating sun/moon button drawn by hand, so it needs no icon asset."""

    def __init__(self, master, app, size: int = 28) -> None:
        super().__init__(master, width=size, height=size,
                         background=theme.RAISED, highlightthickness=0)
        self.app = app
        self.bind("<Button-1>", self.pressed)
        self.draw(1.0 if theme.MODE == "dark" else 0.0)

    def pressed(self, _event=None) -> None:
        self.app.toggle_theme()

    def draw(self, progress: float) -> None:
        self.delete("all")
        accent = theme.ORANGE_SOFT
        background = self.cget("background")
        angle = math.radians(progress * 180.0)
        middle = 14
        if progress < 0.5:  # sun
            reach = 6.0 + 3.0 * (0.5 - progress) * 2
            for i in range(8):
                a = angle + i * math.tau / 8
                self.create_line(
                    middle + math.cos(a) * 6.5, middle + math.sin(a) * 6.5,
                    middle + math.cos(a) * reach, middle + math.sin(a) * reach,
                    fill=accent, width=2,
                )
            self.create_oval(9, 9, 19, 19, fill=accent, outline="")
        else:  # moon crescent, the cut rotating with the angle
            offset = 5.0 * min(1.0, (progress - 0.5) * 2)
            ox = math.cos(angle) * offset
            oy = math.sin(angle) * offset
            self.create_oval(6, 6, 22, 22, fill=accent, outline="")
            self.create_oval(6 + ox, 6 + oy, 22 + ox, 22 + oy,
                             fill=background, outline="")


class _Picker(tk.Toplevel):
    """A small filtered list used by Shift+A and F3."""

    def __init__(self, app, title: str, items: list[str], command) -> None:
        super().__init__(app)
        self.app = app
        self.command = command
        self.items = items
        self.title(title)
        self.geometry("340x300")
        self.configure(background=theme.PANEL)
        self.transient(app)
        entry = ttk.Entry(self)
        entry.pack(fill=tk.X, padx=8, pady=8)
        self.entry = entry
        self.listbox = tk.Listbox(
            self, background=theme.INK, foreground=theme.TEXT,
            selectbackground=theme.BORDER, selectforeground=theme.TEXT,
            borderwidth=0, font="TkFixedFont",
        )
        self.listbox.pack(fill=tk.BOTH, expand=True, padx=8)
        entry.bind("<KeyRelease>", self.filter)
        entry.bind("<Down>", lambda _e: self.move(1))
        entry.bind("<Up>", lambda _e: self.move(-1))
        entry.bind("<Return>", lambda _e: self.choose())
        self.bind("<Escape>", lambda _e: self.destroy())
        self.filter()
        entry.focus_set()

    def filter(self, _event=None) -> None:
        needle = self.entry.get().lower().strip()
        self.shown = [item for item in self.items if not needle or needle in item.lower()]
        self.listbox.delete(0, tk.END)
        for item in self.shown:
            self.listbox.insert(tk.END, item)
        if self.shown:
            self.listbox.selection_set(0)

    def move(self, step: int) -> None:
        if not self.shown:
            return
        current = self.listbox.curselection()
        index = (current[0] if current else 0) + step
        index = max(0, min(len(self.shown) - 1, index))
        self.listbox.selection_clear(0, tk.END)
        self.listbox.selection_set(index)
        self.listbox.see(index)

    def choose(self) -> None:
        current = self.listbox.curselection()
        if not current:
            return
        value = self.shown[current[0]]
        self.destroy()
        self.command(value)


class AddMenu(_Picker):
    def __init__(self, app) -> None:
        super().__init__(app, "Add", list(KINDS), app.add_kind)


class CommandPalette(_Picker):
    def __init__(self, app) -> None:
        commands = {
            "Add Cube": lambda: app.add_kind("cube"),
            "Add Sphere": lambda: app.add_kind("sphere"),
            "Add Light": lambda: app.add_kind("light"),
            "Delete Selected": app.delete_node,
            "Duplicate Selected": app.copy_node,
            "Frame Selected": app.focus_selection,
            "Reset View": app.reset_view,
            "Play / Stop": app.toggle_play,
            "Toggle Theme": app.toggle_theme,
            "New Scene": app.new_scene,
            "Save Project": app.save_project,
            "Open Project": app.open_project,
            "Toggle Tool Rail": lambda: app.viewport.toggle_toolbar(),
            "Toggle Side Panel": app.toggle_right_column,
        }
        self.commands = commands
        super().__init__(app, "Commands", list(commands), lambda name: commands[name]())


class Enginebay(tk.Tk):
    def __init__(self) -> None:
        super().__init__()
        theme.apply(self)
        self.title("Enginebay — Carbine Editor")
        self.geometry("1440x860")
        self.configure(background=theme.PANEL)

        self.adapter = carbine.init(VIEW_W, VIEW_H, window=False, title="Enginebay")
        carbine.destroy("all")
        carbine.new("World")
        carbine.camera().mode = "perspective"
        self.player = carbine.player()
        self.player.enabled = False

        self.selected = None
        self.project: str | None = None
        self.orbit = {"yaw": 45.0, "pitch": 25.0, "distance": 14.0}
        self.focus = (0.0, 0.0, 1.5)
        self.drag = None
        self.transform = None
        self.drag_object = None
        self.drag_start = None
        self.dirty_tree = True
        self.dirty_props = True
        self.mark = tk.StringVar(value="")
        self.status = tk.StringVar(value=self.adapter)

        self.build_chrome()
        self.refresh_tree()
        self.refresh_props()
        self.aim_camera()
        self.protocol("WM_DELETE_WINDOW", self.shutdown)
        self.bind_all("<KeyPress>", self.on_key)
        self.after(FRAME_MS, self.frame)

    # ---- chrome ---------------------------------------------------------
    def build_chrome(self) -> None:
        menu = tk.Menu(self, background=theme.RAISED, foreground=theme.TEXT)
        file_menu = tk.Menu(menu, tearoff=0, background=theme.RAISED, foreground=theme.TEXT)
        file_menu.add_command(label="New", command=self.new_scene)
        file_menu.add_command(label="Open project…", command=self.open_project)
        file_menu.add_command(label="Save project…", command=self.save_project)
        file_menu.add_separator()
        file_menu.add_command(label="Quit", command=self.shutdown)
        menu.add_cascade(label="File", menu=file_menu)
        edit_menu = tk.Menu(menu, tearoff=0, background=theme.RAISED, foreground=theme.TEXT)
        edit_menu.add_command(label="Duplicate", command=self.copy_node)
        edit_menu.add_command(label="Delete", command=self.delete_node)
        edit_menu.add_command(label="Clear selection", command=self.clear_selection)
        menu.add_cascade(label="Edit", menu=edit_menu)
        help_menu = tk.Menu(menu, tearoff=0, background=theme.RAISED, foreground=theme.TEXT)
        help_menu.add_command(label="About Enginebay", command=self.about)
        menu.add_cascade(label="Help", menu=help_menu)
        self.config(menu=menu)

        top = tk.Frame(self, background=theme.PANEL, height=32)
        top.pack(side=tk.TOP, fill=tk.X)
        top.pack_propagate(False)
        self.mode_tabs = {}
        for name in ("Layout", "Build", "Animate", "Script", "+"):
            button = ttk.Button(
                top, text=name, style="Tab.TButton", width=9 if name != "+" else 3,
                command=lambda n=name: self.select_mode(n),
            )
            button.pack(side=tk.LEFT, padx=1, pady=1)
            self.mode_tabs[name] = button
        self.current_mode = "Layout"
        self.theme_button = ThemeToggle(top, self)
        self.theme_button.pack(side=tk.RIGHT, padx=10)
        ttk.Label(top, text="Theme", style="Small.TLabel").pack(side=tk.RIGHT)

        bottom = ttk.Frame(self, style="Header.TFrame", height=36)
        bottom.pack(side=tk.BOTTOM, fill=tk.X)
        bottom.pack_propagate(False)
        ttk.Label(bottom, textvariable=self.status, anchor=tk.W).pack(
            side=tk.LEFT, fill=tk.X, expand=True, padx=10, pady=5
        )
        ttk.Label(bottom, textvariable=self.mark, style="Muted.TLabel").pack(
            side=tk.LEFT, padx=10
        )

        shell = ttk.PanedWindow(self, orient=tk.VERTICAL)
        shell.pack(fill=tk.BOTH, expand=True)
        workspace = ttk.PanedWindow(shell, orient=tk.HORIZONTAL)
        shell.add(workspace, weight=5)

        # Centre: the viewport, with a compact Blender-style header.
        centre = ttk.Frame(workspace, style="Area.TFrame", width=780)
        workspace.add(centre, weight=1)
        header = ttk.Frame(centre, style="Header.TFrame")
        header.pack(fill=tk.X)
        self.viewport = ViewportEditor(centre, self, None)
        self.viewport.build_tools(header)
        self.viewport.build_display(header)
        self.viewport.pack(fill=tk.BOTH, expand=True)
        self.viewport.viewport.bind("<ButtonPress-1>", self.on_viewport_press)
        self.viewport.viewport.bind("<B1-Motion>", self.on_viewport_motion)
        self.viewport.viewport.bind("<ButtonRelease-1>", self.on_viewport_release)

        # Right column: Hierarchy above the side window (properties, etc.).
        right = ttk.PanedWindow(workspace, orient=tk.VERTICAL, width=380)
        workspace.add(right, weight=0)
        scene = ttk.Frame(right, style="Area.TFrame")
        right.add(scene, weight=3)
        outliner_header = ttk.Frame(scene, style="Header.TFrame")
        outliner_header.pack(fill=tk.X, padx=6)
        self.outliner = OutlinerEditor(scene, self, None)
        self.outliner.build_tools(outliner_header)
        self.outliner.build_display(outliner_header)
        self.outliner.pack(fill=tk.BOTH, expand=True, padx=6)

        props = ttk.Frame(right, style="Area.TFrame")
        right.add(props, weight=4)
        side_head = ttk.Frame(props, style="Header.TFrame")
        side_head.pack(fill=tk.X, padx=6, pady=(4, 2))
        self.panel_choice = ttk.Combobox(
            side_head,
            values=["Properties", "Procedural", "Modifiers", "etc."],
            state="readonly",
            width=9,
        )
        self.panel_choice.set("Properties")
        self.panel_choice.pack(side=tk.RIGHT)
        self.panel_choice.bind("<<ComboboxSelected>>", self.select_side_panel)
        self.properties = PropertiesEditor(props, self, None)
        self.properties.pack(fill=tk.BOTH, expand=True, padx=6)

        # Bottom: VS Code style dock with a shell and a Python REPL.
        dock = ttk.Frame(shell, style="Header.TFrame", height=200)
        shell.add(dock, weight=1)
        tabs = ttk.Notebook(dock)
        tabs.pack(fill=tk.BOTH, expand=True)
        self.dock_tabs = tabs
        self.terminal = TerminalEditor(tabs, self, None)
        self.console = ConsoleEditor(tabs, self, None)
        self.output = OutputEditor(tabs, self, None)
        self.usage = UsageEditor(tabs, self, None)
        tabs.add(self.terminal, text="  Terminal  ")
        tabs.add(self.console, text="  REPL  ")
        tabs.add(self.output, text="  Output  ")
        tabs.add(self.usage, text="  Usage  ")

    def select_side_panel(self, _event=None) -> None:
        choice = self.panel_choice.get()
        tab = {
            "Properties": "Scene",
            "Procedural": "World",
            "Modifiers": "Physics",
            "etc.": "Render",
        }.get(choice, "Scene")
        self.properties.tab = tab
        self.properties.strip.select(tab)
        self.dirty_props = True

    def select_mode(self, name: str) -> None:
        if name == "+":
            return
        self.current_mode = name
        for key, button in self.mode_tabs.items():
            button.configure(style="Accent.TButton" if key == name else "Tab.TButton")
        target = {
            "Layout": "  Output  ",
            "Build": "  Terminal  ",
            "Animate": "  REPL  ",
            "Script": "  REPL  ",
        }.get(name, "  Output  ")
        for index in range(self.dock_tabs.index("end")):
            if self.dock_tabs.tab(index, "text") == target:
                self.dock_tabs.select(index)
                break
        self.log(f"Mode: {name}")

    # ---- keyboard -------------------------------------------------------
    def on_key(self, event) -> None:
        focus = self.focus_get()
        if isinstance(focus, (tk.Text, tk.Entry, ttk.Entry)) and event.keysym not in ("Escape", "F3", "F5"):
            return
        key = event.keysym
        shift = bool(event.state & 0x0001)
        control = bool(event.state & 0x0004)

        if key == "F3":
            CommandPalette(self)
            return "break"
        if key == "F5":
            self.toggle_play()
            return "break"
        if key == "Escape":
            self.cancel_transform()
            self.clear_selection()
            return "break"
        if control and key.lower() == "s":
            self.save_project()
            return "break"
        if control and key.lower() == "o":
            self.open_project()
            return "break"
        if control and key.lower() == "n":
            self.new_scene()
            return "break"
        if shift and key.lower() == "a":
            AddMenu(self)
            return "break"
        if self.player.enabled and key in ("1", "3"):
            self.player.mode = "first" if key == "1" else "third"
            return "break"
        lower = key.lower()
        if lower == "g":
            self.start_transform("move")
        elif lower == "r":
            self.start_transform("rotate")
        elif lower == "s" and not control:
            self.start_transform("scale")
        elif lower == "x" or key == "Delete":
            self.delete_node()
        elif lower == "a" and not control:
            self.select_all()
        elif lower == "f":
            self.focus_selection()
        elif lower == "t":
            self.viewport.toggle_toolbar()
        elif lower == "n" and not control:
            self.toggle_right_column()
        elif key == "Home":
            self.reset_view()
        else:
            return None
        return "break"

    def tool_selected(self, name: str) -> None:
        if name in ("move", "rotate", "scale"):
            self.start_transform(name)
        elif name == "add":
            AddMenu(self)
        elif name in ("annotate", "measure"):
            self.log(f"{name.title()} tool is not wired up yet", "warning")
        else:
            self.cancel_transform()

    def toggle_right_column(self) -> None:
        if getattr(self, "right_pane", None) is None:
            return
        try:
            panes = self.workspace.panes()
        except tk.TclError:
            return
        if self.right_pane in panes:
            self.workspace.forget(self.right_pane)
        else:
            self.workspace.add(self.right_pane, weight=0)

    def toggle_play(self) -> None:
        self.player.enabled = not self.player.enabled
        kind = "success" if self.player.enabled else "normal"
        self.log("Play" if self.player.enabled else "Stop", kind)
        self.mark.set("playing" if self.player.enabled else f"{carbine.fps:.0f} fps")

    def pointer_in_viewport(self) -> tuple[int, int]:
        widget = self.viewport.viewport
        x, y = self.winfo_pointerxy()
        return (x - widget.winfo_rootx(), y - widget.winfo_rooty())

    def start_transform(self, mode: str) -> None:
        if self.selected is None:
            self.log("Nothing selected", "warning")
            return
        node = self.selected
        value = vec_tuple(node.position)
        self.transform = {
            "mode": mode,
            "node": node,
            "position": value,
            "rotation": vec_tuple(getattr(node, "rotationEuler", (0, 0, 0))) if hasattr(node, "rotationEuler") else (0, 0, 0),
            "size": vec_tuple(getattr(node, "size", (1, 1, 1))) if hasattr(node, "size") else (1, 1, 1),
            "mouse": self.pointer_in_viewport(),
            "basis": self.camera_basis(),
            "depth": self.depth_of(value),
        }
        self.log(f"{mode.title()}: move mouse, click to confirm, Esc to cancel", "warning")

    def cancel_transform(self) -> None:
        transform = self.transform
        self.transform = None
        self.drag_object = None
        if not transform:
            return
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
        self.transform = None
        self.drag_object = None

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
        height = max(self.viewport.viewport.winfo_height(), 1)
        return 2.0 * math.tan(math.radians(carbine.camera().fov) * 0.5) * depth / height

    def pick_at(self, x: int, y: int):
        position, forward, right, up = self.camera_basis()
        width = max(self.viewport.viewport.winfo_width(), 1)
        height = max(self.viewport.viewport.winfo_height(), 1)
        half_fov = math.tan(math.radians(carbine.camera().fov) * 0.5)
        best, best_depth = None, float("inf")

        def walk(node):
            nonlocal best, best_depth
            if not hasattr(node, "position"):
                return
            point = vec_tuple(node.position)
            depth = dot(sub(point, position), forward)
            if depth <= 0.0 or depth >= best_depth:
                return
            sx = width * 0.5 + dot(sub(point, position), right) / (depth * half_fov) * height * 0.5
            sy = height * 0.5 - dot(sub(point, position), up) / (depth * half_fov) * height * 0.5
            reach = 14.0
            if hasattr(node, "size"):
                value = vec_tuple(node.size)
                reach = max(14.0, max(value) * 0.5 / (depth * half_fov) * height * 0.5)
            if math.hypot(x - sx, y - sy) <= reach:
                best, best_depth = node, depth
            for child in getattr(node, "children", []):
                walk(child)

        for root in carbine.objects():
            walk(root)
        return best

    def on_viewport_press(self, event) -> None:
        if self.transform:
            self.confirm_transform()
            return
        node = self.pick_at(event.x, event.y)
        self.select_node(node)
        if node is not None:
            value = vec_tuple(node.position)
            self.drag_object = node
            self.drag_start = {
                "position": value,
                "mouse": (event.x, event.y),
                "basis": self.camera_basis(),
                "depth": self.depth_of(value),
            }

    def on_viewport_motion(self, event) -> None:
        transform = self.transform
        if transform is not None:
            self.apply_transform(transform, event)
            return
        if self.drag_object is None or self.drag_start is None:
            return
        dx = event.x - self.drag_start["mouse"][0]
        dy = event.y - self.drag_start["mouse"][1]
        _position, _forward, right, up = self.drag_start["basis"]
        scale = self.screen_scale(self.drag_start["depth"])
        start = self.drag_start["position"]
        self.drag_object.position = tuple(
            start[i] + right[i] * dx * scale - up[i] * dy * scale for i in range(3)
        )

    def on_viewport_release(self, _event=None) -> None:
        if self.drag_object is not None:
            self.log(f"Moved {self.drag_object.name}", "success")
        self.drag_object = None
        self.drag_start = None

    def apply_transform(self, transform, event) -> None:
        node = transform["node"]
        mode = transform["mode"]
        origin_x, origin_y = transform["mouse"]
        dx = event.x - origin_x
        dy = event.y - origin_y
        if mode == "move":
            _position, _forward, right, up = transform["basis"]
            scale = self.screen_scale(transform["depth"])
            start = transform["position"]
            node.position = tuple(
                start[i] + right[i] * dx * scale - up[i] * dy * scale for i in range(3)
            )
        elif mode == "rotate":
            base = transform["rotation"]
            node.rotationEuler = (base[0], base[1], base[2] + dx * 0.5)
        elif mode == "scale":
            base = transform["size"]
            factor = max(0.05, 1.0 + (dx - dy) * 0.01)
            node.size = tuple(max(0.01, value * factor) for value in base)

    def toggle_theme(self) -> None:
        if getattr(self, "animating", False):
            return
        self.animating = True
        target = "light" if theme.MODE == "dark" else "dark"
        start = 1.0 if target == "light" else 0.0
        end = 1.0 - start
        width, height = self.winfo_width(), self.winfo_height()
        cover = tk.Canvas(self, width=width, height=height, highlightthickness=0)
        cover.place(x=0, y=0)
        fill = theme.PALETTES[target]["PANEL"]
        band = cover.create_rectangle(-width, 0, 0, height, fill=fill, outline="")
        cover.tk.call("raise", str(cover))
        steps = 16
        app = self

        def step(index: int) -> None:
            t = index / steps
            progress = start + (end - start) * t
            app.theme_button.draw(progress)
            x = -width + 2 * width * t
            cover.coords(band, x, 0, x + width, height)
            if index == steps // 2:
                theme.restyle(app, target)
                app.log(f"Theme: {target}")
            if index < steps:
                app.after(18, lambda: step(index + 1))
            else:
                cover.destroy()
                self.animating = False

        step(0)

    def about(self) -> None:
        messagebox.showinfo(
            "Enginebay", "Carbine Enginebay — built with Carbine's own Python API."
        )

    # ---- selection and the public API verbs -----------------------------
    def log(self, message: str, kind: str = "normal") -> None:
        if hasattr(self, "output"):
            self.output.write(message, kind)

    def select_node(self, node) -> None:
        self.selected = node
        self.dirty_tree = self.dirty_props = True

    def clear_selection(self) -> None:
        self.select_node(None)

    def add_kind(self, kind: str) -> None:
        node = carbine.new(kind)
        self.log(f"Added {kind}: {node.name}")
        self.select_node(node)

    def add_node(self) -> None:
        self.select_node(carbine.new("cube"))

    def copy_node(self) -> None:
        if self.selected is not None:
            copy = carbine.duplicate(self.selected)[0]
            self.log(f"Duplicated {self.selected.name} -> {copy.name}")
            self.select_node(copy)

    def delete_node(self) -> None:
        if self.selected is not None:
            name = self.selected.name
            self.selected.destroy()
            self.log(f"Deleted {name}")
            self.clear_selection()

    def focus_selection(self) -> None:
        if self.selected is not None and hasattr(self.selected, "position"):
            value = self.selected.position
            self.focus = (value.x, value.y, value.z)
            self.aim_camera()

    def select_all(self) -> None:
        roots = carbine.objects()
        self.select_node(roots[0] if roots else None)

    def new_scene(self) -> None:
        carbine.destroy("all")
        carbine.new("World")
        self.project = None
        self.log("New scene")
        self.clear_selection()
        self.status.set(f"{self.adapter} | no project")

    def save_project(self) -> None:
        folder = filedialog.asksaveasfilename(title="Save project folder")
        if not folder:
            return
        try:
            self.project = carbine.saveProject(folder)
            self.log(f"Saved {self.project}")
        except Exception as error:
            messagebox.showerror("Enginebay", str(error))
            return
        self.status.set(f"{self.adapter} | {self.project}")

    def open_project(self) -> None:
        folder = filedialog.askdirectory(title="Open project folder")
        if not folder:
            return
        try:
            carbine.loadProject(folder)
        except Exception as error:
            messagebox.showerror("Enginebay", str(error))
            return
        self.project = folder
        self.log(f"Opened {folder}")
        self.clear_selection()
        self.status.set(f"{self.adapter} | {folder}")

    # ---- camera ---------------------------------------------------------
    def reset_view(self) -> None:
        self.orbit = {"yaw": 45.0, "pitch": 25.0, "distance": 14.0}
        self.focus = (0.0, 0.0, 1.5)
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

    def orbit_drag(self, event) -> None:
        if self.drag is None:
            return
        x, y, shifted = self.drag
        dx, dy = event.x - x, event.y - y
        self.drag = (event.x, event.y, shifted)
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

    def zoom_step(self, steps: int) -> None:
        self.orbit["distance"] = max(1.5, min(200.0, self.orbit["distance"] + steps))
        self.aim_camera()

    def tick_status(self) -> None:
        self.mark.set(f"{carbine.fps:.0f} fps | {carbine.clock.elapsed:.1f}s")

    # ---- refresh --------------------------------------------------------
    def refresh_tree(self) -> None:
        self.outliner.refresh()

    def refresh_props(self) -> None:
        self.properties.refresh()

    def frame(self) -> None:
        if self.dirty_tree:
            self.refresh_tree()
        if self.dirty_props:
            self.refresh_props()
        self.dirty_tree = self.dirty_props = False
        self.viewport.refresh()
        self.terminal.refresh()
        self.usage.refresh()
        self.after(FRAME_MS, self.frame)

    def shutdown(self) -> None:
        self.terminal.shutdown()
        carbine.end()
        self.destroy()


def main() -> None:
    Enginebay().mainloop()


if __name__ == "__main__":
    main()
