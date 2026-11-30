"""The editors Enginebay can place in an Area.

Every editor follows Blender's pattern: a header supplied by the Area, a main
region here, and optional tool/sidebar regions. They all drive Carbine through
its public Python API.
"""

from __future__ import annotations

import code
import contextlib
import fcntl
import io
import math
import os
import pty
import queue
import re
import struct
import subprocess
import termios
import threading
import tkinter as tk
from tkinter import ttk

import carbine

from . import theme
from .widgets import IconTabs, NumberField, Panel
from .theme import glyph, hex_of, rgba_to_png, vec, ANSI, VIEW_W, VIEW_H, fit_photo

KINDS = (
    "cube", "plane", "sphere", "rectangle", "light", "model",
    "vehicle", "terrain", "sound", "video", "world",
)


class Editor(ttk.Frame):
    def __init__(self, master, app, area) -> None:
        super().__init__(master, style="Area.TFrame")
        self.app = app
        self.area = area

    def build_tools(self, parent) -> None:
        pass

    def build_display(self, parent) -> None:
        pass

    def refresh(self) -> None:
        pass


def draw_tool_icon(canvas: tk.Canvas, name: str) -> None:
    ink = theme.MUTED
    c = 15
    if name == "select":
        canvas.create_polygon(8, 5, 8, 24, 13, 18, 17, 23, 20, 21, 16, 16, 23, 15,
                              fill="", outline=ink, width=1)
    elif name == "cursor":
        canvas.create_line(c, 4, c, 26, fill=ink)
        canvas.create_line(4, c, 26, c, fill=ink)
        canvas.create_oval(c - 4, c - 4, c + 4, c + 4, outline=ink)
    elif name == "move":
        canvas.create_line(c, 4, c, 26, fill=ink)
        canvas.create_line(4, c, 26, c, fill=ink)
        for x, y in ((c, 4), (c, 26), (4, c), (26, c)):
            canvas.create_oval(x - 2, y - 2, x + 2, y + 2, fill=ink)
    elif name == "rotate":
        canvas.create_oval(5, 5, 25, 25, outline=ink)
        canvas.create_polygon(22, 8, 25, 4, 26, 11, fill=ink)
    elif name == "scale":
        canvas.create_rectangle(5, 15, 18, 26, outline=ink)
        canvas.create_line(9, 15, 25, 4, fill=ink)
        canvas.create_polygon(22, 4, 27, 3, 25, 8, fill=ink)
    elif name == "transform":
        canvas.create_rectangle(6, 8, 24, 23, outline=ink)
        canvas.create_line(6, 8, 15, 4, 24, 8, fill=ink)
        canvas.create_oval(13, 13, 17, 17, fill=ink)
    elif name == "annotate":
        canvas.create_line(6, 23, 19, 8, 23, 12, 10, 27, 5, 26, fill=ink)
    elif name == "measure":
        canvas.create_rectangle(4, 11, 26, 19, outline=ink)
        for x in (9, 14, 19):
            canvas.create_line(x, 11, x, 15, fill=ink)
    elif name == "add":
        canvas.create_line(c, 6, c, 24, fill=ink, width=2)
        canvas.create_line(6, c, 24, c, fill=ink, width=2)


class ViewportEditor(Editor):
    """The 3D View: engine pixels, navigation, overlays and shading."""

    def build_tools(self, parent) -> None:
        for label, menu_items in (
            ("View", [("Reset view", self.app.reset_view),
                      ("Focus selection", self.app.focus_selection)]),
            ("Select", [("Select all", self.app.select_all),
                        ("Clear selection", self.app.clear_selection)]),
            ("Add", [(kind.capitalize(), lambda k=kind: self.app.add_kind(k)) for kind in KINDS]),
            ("Object", [("Duplicate", self.app.copy_node),
                        ("Delete", self.app.delete_node)]),
        ):
            button = tk.Menubutton(parent, text=label, relief=tk.FLAT,
                                   background=theme.RAISED, foreground=theme.TEXT)
            button.pack(side=tk.LEFT, padx=2)
            menu = tk.Menu(button, tearoff=0, background=theme.RAISED,
                           foreground=theme.TEXT, activebackground=theme.ORANGE)
            for text, command in menu_items:
                menu.add_command(label=text, command=command)
            button.configure(menu=menu)

    def build_display(self, parent) -> None:
        self.overlay = tk.BooleanVar(value=True)
        ttk.Checkbutton(parent, text="Overlays", variable=self.overlay).pack(side=tk.LEFT)
        self.shading = ttk.Combobox(parent, values=["Solid", "Wire", "Flat"],
                                    state="readonly", width=8)
        self.shading.set("Solid")
        self.shading.pack(side=tk.LEFT, padx=4)
        self.shading.bind("<<ComboboxSelected>>", self.change_shading)

    def __init__(self, master, app, area) -> None:
        super().__init__(master, app, area)
        self.image = None
        self.viewport = tk.Label(self, background=theme.INK)
        self.viewport.pack(fill=tk.BOTH, expand=True)
        self.viewport.bind("<ButtonPress-3>", self.drag_start)
        self.viewport.bind("<B3-Motion>", self.drag_move)
        self.viewport.bind("<ButtonRelease-3>", self.drag_end)
        self.viewport.bind("<MouseWheel>", self.zoom)
        self.viewport.bind("<Button-4>", lambda e: self.zoom_step(1))
        self.viewport.bind("<Button-5>", lambda e: self.zoom_step(-1))
        self.axis = tk.Canvas(self, width=76, height=76, background=theme.INK,
                              highlightthickness=0)
        self.axis.place(relx=0.0, rely=1.0, anchor=tk.SW)
        self.draw_axis()
        self.build_toolbar()

    def build_toolbar(self) -> None:
        self.toolbar = tk.Frame(self.viewport, background=theme.RAISED)
        self.toolbar.place(x=4, y=4)
        self.tools = {}
        for name in ("select", "cursor", "move", "rotate", "scale",
                     "transform", "annotate", "measure", "add"):
            icon = tk.Canvas(
                self.toolbar, width=30, height=30,
                background=theme.RAISED, highlightthickness=0,
            )
            icon.pack(pady=2)
            draw_tool_icon(icon, name)
            icon.bind("<Button-1>", lambda _e, n=name: self.app.tool_selected(n))
            self.tools[name] = icon

    def toggle_toolbar(self) -> None:
        if getattr(self, "toolbar", None) is None:
            return
        if self.toolbar.winfo_ismapped():
            self.toolbar.place_forget()
        else:
            self.toolbar.place(x=4, y=4)

    def draw_axis(self) -> None:
        self.axis.delete("all")
        self.axis.create_line(38, 38, 68, 38, fill="#C6433D", width=2)  # X
        self.axis.create_line(38, 38, 38, 12, fill="#5FA84F", width=2)  # Y
        self.axis.create_line(38, 38, 17, 55, fill="#4B86D6", width=2)  # Z
        for label, x, y, colour in (("X", 71, 38, "#C6433D"), ("Y", 38, 8, "#5FA84F"),
                                    ("Z", 11, 58, "#4B86D6")):
            self.axis.create_text(x, y, text=label, fill=colour,
                                  font=("IBM Plex Sans", 8, "bold"))

    def change_shading(self, _event=None) -> None:
        chosen = self.shading.get().lower()
        carbine.lightType = "straight" if chosen == "solid" else chosen

    def drag_start(self, event) -> None:
        self.app.drag = (event.x, event.y, event.state & 0x0001)

    def drag_move(self, event) -> None:
        self.app.orbit_drag(event)

    def drag_end(self, _event=None) -> None:
        self.app.drag = None

    def zoom(self, event) -> None:
        self.app.zoom_step(1 if event.delta > 0 else -1)

    def zoom_step(self, steps: int) -> None:
        self.app.zoom_step(steps)

    def refresh(self) -> None:
        carbine.render()
        pixels = carbine.readPixels()
        base = tk.PhotoImage(data=rgba_to_png(pixels, VIEW_W, VIEW_H))
        width, height = self.viewport.winfo_width(), self.viewport.winfo_height()
        self.image = fit_photo(base, width, height) if width > 1 and height > 1 else base
        self.base = base
        self.viewport.configure(image=self.image)
        if self.overlay.get():
            self.axis.place(relx=0.0, rely=1.0, anchor=tk.SW)
        else:
            self.axis.place_forget()
        self.app.tick_status()


class OutlinerEditor(Editor):
    """Scene tree with a view-layer header and a search filter."""

    def build_tools(self, parent) -> None:
        self.search = tk.StringVar()
        ttk.Label(parent, text="Filter", style="Small.TLabel").pack(side=tk.LEFT, padx=(6, 2))
        entry = ttk.Entry(parent, textvariable=self.search, width=18)
        entry.pack(side=tk.LEFT, padx=2, pady=4)
        entry.bind("<KeyRelease>", lambda _e: self.refresh())
        ttk.Button(parent, text="+ Add", command=self.app.add_node).pack(side=tk.RIGHT, padx=4)

    def build_display(self, parent) -> None:
        pass

    def __init__(self, master, app, area) -> None:
        super().__init__(master, app, area)
        self.tree = ttk.Treeview(self, show="tree", selectmode="browse")
        self.tree.pack(fill=tk.BOTH, expand=True, padx=4, pady=4)
        self.tree.bind("<<TreeviewSelect>>", self.on_select)
        self.by_row: dict[str, object] = {}

    def on_select(self, _event=None) -> None:
        rows = self.tree.selection()
        self.app.select_node(self.by_row.get(rows[0]) if rows else None)

    def refresh(self) -> None:
        self.tree.delete(*self.tree.get_children())
        self.by_row.clear()
        needle = self.search.get().lower().strip()
        for node in carbine.objects():
            self.insert("", node, needle)

    def insert(self, parent: str, node, needle: str) -> None:
        children = list(getattr(node, "children", []))
        matches = not needle or needle in node.name.lower() or any(
            needle in child.name.lower() for child in children
        )
        if matches:
            row = self.tree.insert(parent, "end", text=f"{glyph(node.kind)}   {node.name}")
            self.by_row[row] = node
            parent = row
        for child in children:
            self.insert(parent, child, needle)


class PropertiesEditor(Editor):
    """Context-sensitive property tabs, panels and drag-scrub numbers."""

    TABS = (
        ("◈", "Scene"), ("◆", "Object"), ("◎", "Physics"),
        ("◌", "World"), ("☀", "Render"),
    )

    def __init__(self, master, app, area) -> None:
        super().__init__(master, app, area)
        self.tab = "Scene"
        strip = IconTabs(self, self.TABS, self.select_tab)
        strip.pack(side=tk.LEFT, fill=tk.Y)
        self.strip = strip
        canvas = tk.Canvas(self, background=theme.PANEL, highlightthickness=0)
        bar = ttk.Scrollbar(self, orient=tk.VERTICAL, command=canvas.yview)
        canvas.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        bar.pack(side=tk.RIGHT, fill=tk.Y)
        canvas.configure(yscrollcommand=bar.set)
        self.stack = ttk.Frame(canvas, style="Area.TFrame")
        self.window = canvas.create_window(
            (0, 0), window=self.stack, anchor=tk.NW, width=280
        )
        canvas.bind(
            "<Configure>",
            lambda e: canvas.itemconfigure(self.window, width=e.width),
        )
        self.stack.bind(
            "<Configure>", lambda e: canvas.configure(scrollregion=canvas.bbox("all"))
        )
        self.canvas = canvas
        strip.select("Scene")

    def select_tab(self, name: str) -> None:
        self.tab = name
        self.refresh()

    def number(self, panel, label: str, value: float, setter) -> None:
        row = ttk.Frame(panel.body)
        row.pack(fill=tk.X, pady=1)
        ttk.Label(row, text=label, width=11, style="Muted.TLabel").pack(side=tk.LEFT)
        NumberField(row, value, setter).pack(side=tk.LEFT, fill=tk.X, expand=True)

    def text(self, panel, label: str, value: str, setter) -> None:
        row = ttk.Frame(panel.body)
        row.pack(fill=tk.X, pady=1)
        ttk.Label(row, text=label, width=11, style="Muted.TLabel").pack(side=tk.LEFT)
        var = tk.StringVar(value=str(value))
        entry = ttk.Entry(row, textvariable=var)
        entry.pack(side=tk.LEFT, fill=tk.X, expand=True)
        entry.bind("<Return>", lambda _e: setter(var.get()))

    def boolean(self, panel, label: str, value: bool, setter) -> None:
        var = tk.BooleanVar(value=bool(value))
        ttk.Checkbutton(panel.body, text=label, variable=var,
                        command=lambda: setter(var.get())).pack(anchor=tk.W)

    def clear(self) -> None:
        for child in list(self.stack.children.values()):
            child.destroy()

    def refresh(self) -> None:
        self.clear()
        node = self.app.selected
        tab = self.tab
        if tab == "Scene":
            panel = Panel(self.stack, "Scene")
            panel.pack(fill=tk.X, pady=(4, 0))
            self.number(panel, "groundHeight", carbine.groundHeight,
                        lambda v: setattr(carbine, "groundHeight", v))
            self.number(panel, "fps cap", carbine.fpsCap or 0,
                        lambda v: setattr(carbine, "fpsCap", int(v)))
            panel = Panel(self.stack, "Clock")
            panel.pack(fill=tk.X, pady=(4, 0))
            self.text(panel, "mode", carbine.clock.mode,
                      lambda v: setattr(carbine.clock, "mode", v))
            self.number(panel, "tickRate", carbine.clock.tickRate,
                        lambda v: setattr(carbine.clock, "tickRate", v))
        elif tab == "Object" and node is not None:
            panel = Panel(self.stack, "Transform")
            panel.pack(fill=tk.X, pady=(4, 0))
            self.text(panel, "Name", node.name, lambda v: setattr(node, "name", v))
            for field in ("position", "rotationEuler", "size"):
                if not hasattr(node, field):
                    continue
                values = vec(node, field)
                for axis, value in zip("xyz", values):
                    self.number(
                        panel, f"{field}.{axis}", value,
                        lambda v, f=field, a=axis: self.set_axis(node, f, a, v),
                    )
            panel = Panel(self.stack, "Appearance")
            panel.pack(fill=tk.X, pady=(4, 0))
            if hasattr(node, "colorHex"):
                self.text(panel, "Color", node.colorHex, lambda v: setattr(node, "color", v))
            if hasattr(node, "visible"):
                self.boolean(panel, "visible", node.visible,
                             lambda v: setattr(node, "visible", v))
            if hasattr(node, "texture"):
                self.text(panel, "Texture", str(node.texture or ""),
                          lambda v: setattr(node, "texture", v) if v else None)
            if hasattr(node, "model"):
                self.text(panel, "Model", str(node.model or ""),
                          lambda v: setattr(node, "model", v) if v else None)
        elif tab == "Physics" and node is not None:
            panel = Panel(self.stack, "Collision")
            panel.pack(fill=tk.X, pady=(4, 0))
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
            panel = Panel(self.stack, "Atmosphere")
            panel.pack(fill=tk.X, pady=(4, 0))
            self.number(panel, "fog", atmo.fog, lambda v: setattr(atmo, "fog", v))
            self.text(panel, "fogColor", hex_of(atmo.fogColor),
                      lambda v: setattr(atmo, "fogColor", v))
            panel = Panel(self.stack, "Sky")
            panel.pack(fill=tk.X, pady=(4, 0))
            self.boolean(panel, "enabled", sky.enabled, lambda v: setattr(sky, "enabled", v))
            self.text(panel, "zenith", hex_of(sky.zenith), lambda v: self.set_sky(sky, v, None))
            self.text(panel, "horizon", hex_of(sky.horizon), lambda v: self.set_sky(sky, None, v))
        elif tab == "Render":
            atmo = carbine.atmosphere
            panel = Panel(self.stack, "Lighting")
            panel.pack(fill=tk.X, pady=(4, 0))
            self.text(panel, "lightType", carbine.lightType,
                      lambda v: setattr(carbine, "lightType", v))
            self.text(panel, "lightQuality", atmo.lightQuality,
                      lambda v: setattr(atmo, "lightQuality", v))
        else:
            empty = Panel(self.stack, f"No {tab.lower()} selection")
            empty.pack(fill=tk.X, pady=(4, 0))
        self.canvas.configure(scrollregion=self.canvas.bbox("all"))

    def set_axis(self, node, field: str, axis: str, value: float) -> None:
        values = list(vec(node, field))
        values["xyz".index(axis)] = value
        setattr(node, field, tuple(values))

    def set_sky(self, sky, zenith, horizon) -> None:
        current_z = hex_of(sky.zenith)
        current_h = hex_of(sky.horizon)
        sky.colors(zenith or current_z, horizon or current_h)


class TimelineEditor(Editor):
    """A scrubber over the engine clock, in the style of Blender's Timeline."""

    def __init__(self, master, app, area) -> None:
        super().__init__(master, app, area)
        self.canvas = tk.Canvas(self, background=theme.PANEL, highlightthickness=0, height=110)
        self.canvas.pack(fill=tk.BOTH, expand=True)
        self.canvas.bind("<ButtonPress-1>", self.scrub_start)
        self.canvas.bind("<B1-Motion>", self.scrub)
        self.end = 30.0
        self.dragging = False

    def build_tools(self, parent) -> None:
        self.play = ttk.Button(parent, text="▶ Play", command=self.toggle_play, width=9)
        self.play.pack(side=tk.LEFT, padx=2)
        ttk.Label(parent, text="Frame", style="Muted.TLabel").pack(side=tk.LEFT)
        self.frame = tk.StringVar(value="0")
        ttk.Entry(parent, textvariable=self.frame, width=6).pack(side=tk.LEFT)
        ttk.Label(parent, text="End", style="Muted.TLabel").pack(side=tk.LEFT)
        self.end_var = tk.StringVar(value="30")
        ttk.Entry(parent, textvariable=self.end_var, width=6).pack(side=tk.LEFT)

    def toggle_play(self) -> None:
        running = carbine.clock.mode != "manual"
        carbine.clock.mode = "manual" if running else "variable"
        self.play.configure(text="▶ Play" if running else "❚❚ Pause")

    def scrub_start(self, event) -> None:
        self.dragging = True
        self.scrub(event)

    def scrub(self, event) -> None:
        if not self.dragging:
            return
        try:
            self.end = max(1.0, float(self.end_var.get()))
        except ValueError:
            self.end = 30.0
        seconds = max(0.0, min(self.end, event.x / max(self.canvas.winfo_width(), 1) * self.end))
        carbine.clock.mode = "manual"
        carbine.step(max(0.0, seconds - carbine.clock.elapsed))
        self.play.configure(text="▶ Play")

    def refresh(self) -> None:
        self.canvas.delete("all")
        width = self.canvas.winfo_width()
        height = self.canvas.winfo_height()
        if width < 10:
            return
        try:
            self.end = max(1.0, float(self.end_var.get()))
        except ValueError:
            self.end = 30.0
        for second in range(0, int(self.end) + 1, 5):
            x = second / self.end * width
            self.canvas.create_line(x, height - 26, x, height - 16, fill=theme.MUTED)
            self.canvas.create_text(x + 2, height - 10, text=str(second),
                                    fill=theme.MUTED, anchor=tk.NW,
                                    font=("IBM Plex Mono", 8))
        now = carbine.clock.elapsed
        x = min(width, now / self.end * width)
        self.canvas.create_line(x, 0, x, height - 20, fill=theme.ORANGE, width=2)
        self.canvas.create_polygon(
            [x - 6, 0, x + 6, 0, x, 10], fill=theme.ORANGE_SOFT
        )
        self.frame.set(str(round(now * 60)))


class ReplWriter(io.TextIOBase):
    def __init__(self, text: tk.Text) -> None:
        self.text = text

    def write(self, value: str) -> int:
        self.text.insert(tk.END, value)
        self.text.see(tk.END)
        return len(value)


class ConsoleEditor(Editor):
    """Python's InteractiveConsole: `app` and `carbine` are already in scope."""

    def build_tools(self, parent) -> None:
        ttk.Button(parent, text="Clear", command=self.clear).pack(side=tk.LEFT)

    def __init__(self, master, app, area) -> None:
        super().__init__(master, app, area)
        self.output = tk.Text(self, background=theme.INK, foreground=theme.TEXT,
                              insertbackground=theme.ORANGE_SOFT,
                              font="TkFixedFont", wrap=tk.WORD, borderwidth=0,
                              height=4, padx=6, pady=4)
        self.output.pack(fill=tk.BOTH, expand=True)
        line = ttk.Frame(self, style="Header.TFrame")
        line.pack(fill=tk.X)
        self.prompt = ttk.Label(line, text=">>>", style="Header.TLabel")
        self.prompt.pack(side=tk.LEFT, padx=(6, 2))
        self.entry = ttk.Entry(line)
        self.entry.pack(side=tk.LEFT, fill=tk.X, expand=True, pady=4)
        self.entry.bind("<Return>", self.send)
        self.console = code.InteractiveConsole(
            locals={"app": app, "carbine": carbine, "theme": theme}
        )
        self.writer = ReplWriter(self.output)
        with contextlib.redirect_stdout(self.writer), contextlib.redirect_stderr(self.writer):
            self.console.push("")
            self.output.insert(tk.END, "Carbine Python Console — `app` is the editor.\n")

    def send(self, _event=None) -> None:
        line = self.entry.get()
        self.entry.delete(0, tk.END)
        self.output.insert(tk.END, f"{self.prompt.cget('text')} {line}\n")
        with contextlib.redirect_stdout(self.writer), contextlib.redirect_stderr(self.writer):
            more = self.console.push(line)
        self.prompt.configure(text="..." if more else ">>>")
        self.output.see(tk.END)

    def clear(self) -> None:
        self.output.delete("1.0", tk.END)


class TerminalEditor(Editor):
    """A real shell on a pty, driven by the text pane itself."""

    def __init__(self, master, app, area) -> None:
        super().__init__(master, app, area)
        self.output = tk.Text(
            self, background=theme.INK, foreground=theme.TEXT,
            insertbackground=theme.TEXT, font="TkFixedFont", wrap=tk.WORD,
            borderwidth=0, height=4, padx=6, pady=4,
        )
        self.output.pack(fill=tk.BOTH, expand=True)
        self.output.bind("<KeyPress>", self.send_key)
        self.output.bind("<Configure>", self.resize)
        self.out: queue.Queue[str] = queue.Queue()
        self.fd, slave = pty.openpty()
        self.shell = subprocess.Popen(
            ["/bin/bash", "-i"], stdin=slave, stdout=slave, stderr=slave,
            env={**os.environ, "TERM": "xterm"}, cwd=os.getcwd(),
        )
        os.close(slave)
        self.thread = threading.Thread(target=self.read, daemon=True)
        self.thread.start()

    def resize(self, _event=None) -> None:
        rows = max(4, self.output.winfo_height() // 18)
        cols = max(20, self.output.winfo_width() // 8)
        with contextlib.suppress(OSError, struct.error):
            fcntl.ioctl(self.fd, termios.TIOCSWINSZ, struct.pack("HHHH", rows, cols, 0, 0))

    def read(self) -> None:
        try:
            while True:
                try:
                    data = os.read(self.fd, 4096)
                except OSError:
                    break
                if not data:
                    break
                self.out.put(ANSI.sub("", data.decode("utf-8", "replace")))
        finally:
            self.out.put("")

    def send_key(self, event) -> None:
        key = event.keysym
        if event.state & 0x0004 and key.lower() == "c":
            data = "\x03"
        elif event.state & 0x0004 and key.lower() == "d":
            data = "\x04"
        elif key == "Return":
            data = "\r"
        elif key == "BackSpace":
            data = "\x7f"
        elif key == "Tab":
            data = "\t"
        elif key == "Up":
            data = "\x1b[A"
        elif key == "Down":
            data = "\x1b[B"
        elif key == "Left":
            data = "\x1b[D"
        elif key == "Right":
            data = "\x1b[C"
        elif event.char and ord(event.char) >= 32:
            data = event.char
        else:
            return None
        with contextlib.suppress(OSError):
            os.write(self.fd, data.encode())
        return "break"

    def refresh(self) -> None:
        while not self.out.empty():
            text = self.out.get()
            if text == "":
                return
            self.output.insert(tk.END, text)
            self.output.see(tk.END)

    def shutdown(self) -> None:
        with contextlib.suppress(OSError):
            os.close(self.fd)
        with contextlib.suppress(OSError):
            self.shell.terminate()
        self.thread.join(timeout=0.5)


class OutputEditor(Editor):
    """A simple log pane fed by the editor's own status messages."""

    def build_tools(self, parent) -> None:
        ttk.Button(parent, text="Clear", command=self.clear).pack(side=tk.LEFT)

    def __init__(self, master, app, area) -> None:
        super().__init__(master, app, area)
        self.output = tk.Text(
            self, background=theme.INK, foreground=theme.TEXT,
            insertbackground=theme.ORANGE_SOFT, font="TkFixedFont",
            wrap=tk.WORD, borderwidth=0, height=4, padx=6, pady=4,
        )
        self.output.pack(fill=tk.BOTH, expand=True)
        for tag, colour in (
            ("normal", theme.TEXT), ("warning", theme.WARNING),
            ("error", theme.ERROR), ("success", theme.SUCCESS),
        ):
            self.output.tag_configure(tag, foreground=colour)
        self.output.insert(tk.END, "Enginebay output\n", "normal")
        self.output.configure(state=tk.DISABLED)

    def write(self, message: str, kind: str = "normal") -> None:
        self.output.configure(state=tk.NORMAL)
        self.output.insert(tk.END, f"{message}\n", kind if kind in ("warning", "error", "success") else "normal")
        self.output.see(tk.END)
        self.output.configure(state=tk.DISABLED)

    def clear(self) -> None:
        self.output.configure(state=tk.NORMAL)
        self.output.delete("1.0", tk.END)
        self.output.configure(state=tk.DISABLED)


class UsageEditor(Editor):
    """Live system and engine telemetry, not a help page."""

    def __init__(self, master, app, area) -> None:
        super().__init__(master, app, area)
        self.text = tk.Text(
            self, background=theme.INK, foreground=theme.TEXT,
            font="TkFixedFont", wrap=tk.WORD, borderwidth=0,
            height=4, padx=8, pady=6,
        )
        self.text.pack(fill=tk.BOTH, expand=True)
        for tag, colour in (
            ("normal", theme.TEXT), ("warning", theme.WARNING),
            ("error", theme.ERROR), ("success", theme.SUCCESS),
        ):
            self.text.tag_configure(tag, foreground=colour)
        self.last_cpu = None
        self.last_wall = None
        self.frame_count = 0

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
        delta_cpu = max(0.0, wall - (self.last_wall or 0.0))
        percent = (ticks - self.last_cpu) / 100.0 / max(delta_cpu, 1e-6) * 100.0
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
        self.frame_count += 1
        if self.frame_count % 10:
            return
        self.text.configure(state=tk.NORMAL)
        self.text.delete("1.0", tk.END)
        rows = (
            ("CPU", f"{self.cpu_percent():5.1f}%"),
            ("Memory", f"{self.memory_mb():7.1f} MB"),
            ("FPS", f"{carbine.fps:5.1f}"),
            ("Frame", f"{carbine.dt() * 1000:6.2f} ms"),
            ("Clock", f"{carbine.clock.mode} @ {carbine.clock.elapsed:.1f}s"),
            ("Ticks", str(carbine.clock.tickCount)),
            ("Nodes", str(carbine.scene.nodeCount)),
        )
        for label, value in rows:
            self.text.insert(tk.END, f"{label:<9} {value}\n", "normal")
        self.text.configure(state=tk.DISABLED)


EDITORS = {
    "3D Viewport": ViewportEditor,
    "Outliner": OutlinerEditor,
    "Properties": PropertiesEditor,
    "Timeline": TimelineEditor,
    "Python Console": ConsoleEditor,
    "Terminal": TerminalEditor,
    "Output": OutputEditor,
    "Usage": UsageEditor,
}
