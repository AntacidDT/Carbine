"""Small Blender-shaped widgets the editors are assembled from.

An Area owns a header plus one or more Editors. A Panel is a collapsible block
inside a region. NumberField gives a Blender-style drag-to-scrub entry. None of
this knows about Carbine; the engine stays in the editor modules.
"""

from __future__ import annotations

import tkinter as tk
from tkinter import ttk

from . import theme


class NumberField(ttk.Frame):
    """A numeric entry you can also click and drag to scrub."""

    def __init__(self, master, value: float, command=None, step: float = 0.05) -> None:
        super().__init__(master)
        self.command = command
        self.step = step
        self.var = tk.StringVar(value=f"{value:.3f}")
        self.entry = ttk.Entry(self, textvariable=self.var, width=9)
        self.entry.pack(side=tk.LEFT, fill=tk.X, expand=True)
        self.entry.bind("<ButtonPress-1>", self.press)
        self.entry.bind("<B1-Motion>", self.drag)
        self.entry.bind("<Return>", lambda _e: self.commit())

    def press(self, event) -> None:
        self.drag_from = (event.x, self.value())

    def drag(self, event) -> None:
        if not hasattr(self, "drag_from"):
            return
        x, start = self.drag_from
        self.var.set(f"{start + (event.x - x) * self.step:.3f}")
        self.commit()

    def value(self) -> float:
        try:
            return float(self.var.get())
        except ValueError:
            return 0.0

    def commit(self) -> None:
        if self.command:
            self.command(self.value())


class Panel(ttk.Frame):
    """A collapsible titled block, like a panel in Blender's Properties."""

    def __init__(self, master, title: str, open_: bool = True) -> None:
        super().__init__(master, style="Panel.TFrame")
        self.open = open_
        self.body = ttk.Frame(self, style="Panel.TFrame")
        self.header = ttk.Frame(self, style="Panel.TFrame")
        self.header.pack(fill=tk.X)
        self.arrow = ttk.Label(self.header, text="▼" if open_ else "►",
                               style="Header.TLabel", width=2)
        self.arrow.pack(side=tk.LEFT)
        self.title = ttk.Label(self.header, text=title, style="Header.TLabel")
        self.title.pack(side=tk.LEFT)
        for widget in (self.header, self.arrow, self.title):
            widget.bind("<Button-1>", self.toggle)
        if open_:
            self.body.pack(fill=tk.X, padx=(14, 0), pady=(2, 6))

    def toggle(self, _event=None) -> None:
        self.open = not self.open
        self.arrow.configure(text="▼" if self.open else "►")
        if self.open:
            self.body.pack(fill=tk.X, padx=(14, 0), pady=(2, 6))
        else:
            self.body.pack_forget()


class IconTabs(ttk.Frame):
    """A vertical strip of glyph tabs, Blender's Properties icon column."""

    def __init__(self, master, names: list[tuple[str, str]], command) -> None:
        super().__init__(master)
        self.buttons = {}
        for glyph, name in names:
            button = ttk.Button(
                self, text=glyph, width=3, style="Tab.TButton",
                command=lambda n=name: self.select(n),
            )
            button.pack(fill=tk.X, pady=1)
            self.buttons[name] = button
        self.command = command
        self.current = None

    def select(self, name: str) -> None:
        self.current = name
        for key, button in self.buttons.items():
            button.configure(style="Accent.TButton" if key == name else "Tab.TButton")
        self.command(name)


class Area(ttk.Frame):
    """A rectangle hosting one Editor, with a Blender-style header."""

    def __init__(self, master, app, editor_type: str, border: bool = True) -> None:
        super().__init__(master, style="Area.TFrame")
        self.app = app
        self.header = ttk.Frame(self, style="Header.TFrame")
        self.header.pack(fill=tk.X)
        self.main = ttk.Frame(self, style="Area.TFrame")
        self.main.pack(fill=tk.BOTH, expand=True)
        self.editor = None
        self.editor_type = None
        self.chooser = ttk.Combobox(
            self.header, values=app.EDITOR_TYPES, state="readonly", width=14
        )
        self.chooser.pack(side=tk.LEFT, padx=(4, 6), pady=3)
        self.chooser.bind("<<ComboboxSelected>>", lambda _e: self.set_editor(self.chooser.get()))
        self.tools = ttk.Frame(self.header, style="Header.TFrame")
        self.tools.pack(side=tk.LEFT, fill=tk.X, expand=True)
        self.display = ttk.Frame(self.header, style="Header.TFrame")
        self.display.pack(side=tk.RIGHT)
        self.set_editor(editor_type)

    def set_editor(self, kind: str) -> None:
        for child in list(self.main.children.values()):
            child.destroy()
        for child in list(self.tools.children.values()):
            child.destroy()
        for child in list(self.display.children.values()):
            child.destroy()
        self.editor_type = kind
        self.chooser.set(kind)
        editor = self.app.make_editor(kind, self.main, self)
        editor.build_tools(self.tools)
        editor.build_display(self.display)
        editor.pack(fill=tk.BOTH, expand=True)
        self.editor = editor
        self.app.editor_changed(self, editor)
