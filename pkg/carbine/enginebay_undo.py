"""Editor-side undo for Enginebay'N3.

Every command is expressed with Carbine's public API only: handles, properties
and ``carbine.new`` / ``destroy``.  The engine has no undo stack; the editor
keeps one here so a script and a menu item travel the same road.
"""

from __future__ import annotations

import contextlib
import time
from dataclasses import dataclass, field

import carbine

# Attributes worth remembering for a node that is deleted and brought back.
# Excluded are derived/read-only views such as colorHex, mesh, bounds and counts.
NODE_PROPS = (
    "position", "rotationEuler", "size", "scale", "color", "transparent",
    "visible", "texture", "textureTiling", "model", "anchored", "gravity",
    "gravityPull", "mass", "collision", "collisionType", "brightness", "reach",
    "driveable", "type", "topSpeed", "turnRate", "grip", "health", "damage",
    "hitPause", "stayAfterDeath", "content", "wordWrap", "width", "outline",
    "outlineWidth", "outlineColor", "corner", "polygon", "source", "volume",
    "looping", "time", "shape", "count", "speed", "direction", "area",
    "lifetime", "seed", "active", "collide", "splash", "recycle", "onSky",
    "relief", "quality", "biome", "treeCount", "textureFps",
)

UI_KINDS = {
    "square", "rectangle", "triangle", "hexagon", "circle", "text", "image",
}
WORLD_CHILDREN = {"groundplane", "skyceiling", "sky", "spawnpoint"}


def plain(value):
    """Turn engine vectors/quats into plain tuples for a command record."""
    if hasattr(value, "x") and hasattr(value, "y") and hasattr(value, "z"):
        if hasattr(value, "w"):
            return (value.x, value.y, value.z, value.w)
        return (value.x, value.y, value.z)
    return value


def supports(target, attr: str) -> bool:
    """Role knobs raise on the wrong handle; a plain hasattr would propagate."""
    try:
        getattr(target, attr)
        return True
    except Exception:
        return False


def safe_set(target, attr: str, value) -> bool:
    try:
        setattr(target, attr, value)
        return True
    except (AttributeError, ValueError, TypeError, RuntimeError):
        return False


class Command:
    label = "Edit"

    def redo(self) -> None:
        raise NotImplementedError

    def undo(self) -> None:
        raise NotImplementedError

    def merge(self, other: "Command") -> bool:
        return False


class SetAttr(Command):
    """One property write, undoable and mergeable with its neighbours."""

    def __init__(self, target, attr: str, before, after, label: str | None = None):
        self.target = target
        self.attr = attr
        self.before = plain(before)
        self.after = plain(after)
        self.label = label or f"Change {attr}"
        self.stamp = time.monotonic()

    def redo(self) -> None:
        safe_set(self.target, self.attr, self.after)

    def undo(self) -> None:
        safe_set(self.target, self.attr, self.before)

    def merge(self, other: Command) -> bool:
        if not isinstance(other, SetAttr):
            return False
        if self.target is not other.target or self.attr != other.attr:
            return False
        if other.stamp - self.stamp > 1.5:
            return False
        self.after = other.after
        self.stamp = other.stamp
        return True


class Batch(Command):
    """Several writes that belong to one gesture (a gizmo drag, for example)."""

    def __init__(self, label: str, commands: list[Command]):
        self.label = label
        self.commands = commands

    def redo(self) -> None:
        for command in self.commands:
            command.redo()

    def undo(self) -> None:
        for command in self.commands:
            command.undo()


@dataclass
class NodeRecord:
    kind: str
    name: str
    props: dict = field(default_factory=dict)
    children: list["NodeRecord"] = field(default_factory=list)
    factory: str = "carbine"

    @classmethod
    def capture(cls, node) -> "NodeRecord":
        kind = str(getattr(node, "kind", "cube"))
        factory = "ui" if kind.lower() in UI_KINDS and not supports(node, "collision") else "carbine"
        props = {}
        for attr in NODE_PROPS:
            if not supports(node, attr):
                continue
            with contextlib.suppress(Exception):
                props[attr] = plain(getattr(node, attr))
        children = []
        for child in getattr(node, "children", []) or []:
            name = str(getattr(child, "name", ""))
            if name.startswith("__EB_"):
                continue
            if kind.lower() == "world" and child.kind.lower() in WORLD_CHILDREN:
                # These arrive with new("World"); recording them would double them.
                continue
            children.append(cls.capture(child))
        return cls(kind=kind, name=str(getattr(node, "name", "")), props=props,
                   children=children, factory=factory)

    def create(self, parent=None):
        if self.factory == "ui":
            node = carbine.ui.new(self.kind, name=self.name or None, parent=parent)
        elif self.name:
            node = carbine.new(self.kind, name=self.name, parent=parent)
        else:
            node = carbine.new(self.kind, parent=parent)
        for attr, value in self.props.items():
            safe_set(node, attr, value)
        for child in self.children:
            child.create(node)
        return node

    def destroy(self) -> None:
        with contextlib.suppress(Exception):
            self.restore_handle().destroy()

    # Created records keep the live handle for a cheap undo of a just-made node.
    handle = None

    def restore_handle(self):
        return self.handle


class Structural(Command):
    """Create or delete a subtree through the public API."""

    def __init__(self, records: list[NodeRecord], label: str, deleting: bool):
        self.records = records
        self.label = label
        self.deleting = deleting

    def redo(self) -> None:
        if self.deleting:
            self._destroy()
        else:
            self._create()

    def undo(self) -> None:
        if self.deleting:
            self._create()
        else:
            self._destroy()

    def _destroy(self) -> None:
        for record in self.records:
            node = record.handle
            if node is None:
                continue
            with contextlib.suppress(Exception):
                node.destroy()
            record.handle = None

    def _create(self) -> None:
        for record in self.records:
            record.handle = record.create()


class UndoStack:
    """A small linear stack with a limit and consecutive-write coalescing."""

    def __init__(self, limit: int = 100) -> None:
        self.limit = limit
        self.undo_stack: list[Command] = []
        self.redo_stack: list[Command] = []
        self.listeners: list = []

    def changed(self) -> None:
        for listener in self.listeners:
            listener()

    def push(self, command: Command) -> None:
        if self.undo_stack and self.undo_stack[-1].merge(command):
            self.redo_stack.clear()
            self.changed()
            return
        self.undo_stack.append(command)
        if len(self.undo_stack) > self.limit:
            self.undo_stack.pop(0)
        self.redo_stack.clear()
        self.changed()

    def changed_attr(self, target, attr: str, before, after, label=None) -> None:
        if plain(before) == plain(after):
            return
        self.push(SetAttr(target, attr, before, after, label))

    def undo(self) -> str | None:
        if not self.undo_stack:
            return None
        command = self.undo_stack.pop()
        command.undo()
        self.redo_stack.append(command)
        self.changed()
        return command.label

    def redo(self) -> str | None:
        if not self.redo_stack:
            return None
        command = self.redo_stack.pop()
        command.redo()
        self.undo_stack.append(command)
        self.changed()
        return command.label

    def clear(self) -> None:
        self.undo_stack.clear()
        self.redo_stack.clear()
        self.changed()

    @property
    def can_undo(self) -> bool:
        return bool(self.undo_stack)

    @property
    def can_redo(self) -> bool:
        return bool(self.redo_stack)
