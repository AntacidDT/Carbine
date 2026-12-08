"""Viewport gizmos for Enginebay'N3.

Pure projection maths plus Qt painting.  The gizmo is drawn by the viewport
widget and never becomes a Carbine node, so it cannot leak into a saved project.
Dragging an axis starts the same modal transform that G / R / S start.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Callable

from PySide6 import QtCore, QtGui

from . import enginebay_style as style

Qt = QtCore.Qt

AXES = ("x", "y", "z")
VECTORS = {"x": (1.0, 0.0, 0.0), "y": (0.0, 1.0, 0.0), "z": (0.0, 0.0, 1.0)}


def add(a, b):
    return (a[0] + b[0], a[1] + b[1], a[2] + b[2])


def scale(a, k):
    return (a[0] * k, a[1] * k, a[2] * k)


@dataclass
class GizmoView:
    """Camera information handed in by the editor, never read from Rust."""

    project: Callable[[tuple], tuple[float, float] | None]
    pixels_per_meter: Callable[[tuple], float]

    def segment(self, origin, axis: str, length: float):
        a = self.project(origin)
        b = self.project(add(origin, scale(VECTORS[axis], length)))
        return (a, b) if a and b else (None, None)


class Gizmo:
    """Move / rotate / scale handles drawn over the rendered frame."""

    def __init__(self, view: GizmoView, mode: str) -> None:
        self.view = view
        self.mode = mode
        self.hover: str | None = None
        self.active: str | None = None

    def length(self, origin) -> float:
        """Keep the gizmo a roughly constant size on screen."""
        return max(0.6, 84.0 / max(self.view.pixels_per_meter(origin), 1.0))

    def ring_points(self, origin, axis: str, steps: int = 48):
        radius = self.length(origin) * 0.8
        a, b, c = AXES.index(axis), (AXES.index(axis) + 1) % 3, (AXES.index(axis) + 2) % 3
        points = []
        for index in range(steps + 1):
            angle = 2 * math.pi * index / steps
            u = math.cos(angle) * radius
            v = math.sin(angle) * radius
            offset = [0.0, 0.0, 0.0]
            offset[a] = 0.0
            offset[b] = u
            offset[c] = v
            points.append(self.project_result(add(origin, tuple(offset))))
        return points

    def project_result(self, point):
        return self.view.project(point)

    def draw(self, painter: QtGui.QPainter, origin) -> None:
        painter.save()
        centre = self.view.project(origin)
        if centre is None:
            painter.restore()
            return
        cx, cy = centre
        length = self.length(origin)
        active = self.active_axes()
        for axis in AXES:
            colour = style.axis_color(axis)
            hot = axis == self.hover or axis in active
            selected = axis in active
            pen = QtGui.QPen(colour, 2.8 if selected else (2.4 if hot else 1.8))
            if selected:
                pen.setStyle(QtCore.Qt.PenStyle.SolidLine)
            painter.setPen(pen)
            if self.mode == "rotate":
                points = [p for p in self.ring_points(origin, axis) if p is not None]
                for a, b in zip(points, points[1:]):
                    painter.drawLine(QtCore.QPointF(*a), QtCore.QPointF(*b))
            else:
                a, b = self.view.segment(origin, axis, length)
                if a and b:
                    painter.drawLine(QtCore.QPointF(*a), QtCore.QPointF(*b))
                    self._handle(painter, b, axis, hot)
            label = axis.upper()
            if selected:
                label = f"[{label}]"
            tip = self.view.project(add(origin, scale(VECTORS[axis], length * 1.16)))
            if tip is not None:
                painter.setPen(QtGui.QPen(colour, 1))
                painter.drawText(QtCore.QRectF(tip[0] - 13, tip[1] - 9, 26, 18),
                                 Qt.AlignmentFlag.AlignCenter, label)
        painter.setBrush(QtGui.QBrush(QtGui.QColor(style.PALETTE["text"])))
        painter.setPen(QtCore.Qt.PenStyle.NoPen)
        painter.drawEllipse(QtCore.QPointF(cx, cy), 3, 3)
        painter.restore()

    def _handle(self, painter, point, axis, hot) -> None:
        colour = style.axis_color(axis)
        painter.setBrush(QtGui.QBrush(colour if hot else QtGui.QColor(style.PALETTE["panel"])))
        painter.setPen(QtGui.QPen(colour, 2))
        x, y = point
        if self.mode == "scale":
            painter.drawRect(QtCore.QRectF(x - 5, y - 5, 10, 10))
        else:
            painter.drawEllipse(QtCore.QPointF(x, y), 5, 5)

    def active_axes(self) -> set[str]:
        active = self.active
        if active is None:
            return set()
        if isinstance(active, str):
            return {active} if not active.startswith("!") else set(AXES) - {active[1:]}
        return set(active)

    def hit_test(self, point, origin) -> str | None:
        px, py = point
        best = None
        best_distance = 11.0
        for axis in AXES:
            if self.mode == "rotate":
                samples = [p for p in self.ring_points(origin, axis, 32) if p is not None]
                distance = min((math.hypot(px - x, py - y) for x, y in samples), default=1e9)
            else:
                a, b = self.view.segment(origin, axis, self.length(origin))
                distance = self._segment_distance((px, py), a, b)
            if distance < best_distance:
                best, best_distance = axis, distance
        return best

    @staticmethod
    def _segment_distance(point, a, b) -> float:
        if a is None or b is None:
            return 1e9
        ax, ay = a
        bx, by = b
        dx, dy = bx - ax, by - ay
        length_sq = dx * dx + dy * dy
        if length_sq < 1e-6:
            return math.hypot(point[0] - ax, point[1] - ay)
        t = max(0.0, min(1.0, ((point[0] - ax) * dx + (point[1] - ay) * dy) / length_sq))
        return math.hypot(point[0] - (ax + t * dx), point[1] - (ay + t * dy))

    def amount(self, axis: str, dx: float, dy: float, origin) -> float:
        """Screen drag -> world amount for the locked axis."""
        if self.mode == "rotate":
            return (dx - dy) * 0.5
        if self.mode == "scale":
            along = self._screen_direction(axis, origin)
            projection = dx * along[0] + dy * along[1] if along else (dx - dy)
            return projection * 0.01
        along = self._screen_direction(axis, origin)
        if along is None:
            return (dx - dy) / max(self.view.pixels_per_meter(origin), 1.0)
        projection = dx * along[0] + dy * along[1]
        return projection / max(self.view.pixels_per_meter(origin), 1.0)

    def _screen_direction(self, axis: str, origin):
        a, b = self.view.segment(origin, axis, 1.0)
        if a is None or b is None:
            return None
        dx, dy = b[0] - a[0], b[1] - a[1]
        length = math.hypot(dx, dy)
        if length < 1e-4:
            return None
        return dx / length, dy / length
