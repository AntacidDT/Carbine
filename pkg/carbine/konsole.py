"""Embed KDE Konsole in Enginebay's Code workspace, with a pty fallback.

PySide6 has no KParts bindings, so the practical X11 route is to start Konsole
and host its top-level window through Qt's foreign-window container. On Wayland
(or if Konsole is unavailable) the caller gets a plain widget and can fall back
to Enginebay's own pty terminal.
"""

from __future__ import annotations

import os
import shutil
import subprocess

from PySide6 import QtCore, QtWidgets

Qt = QtCore.Qt


class KonsolePane(QtWidgets.QWidget):
    def __init__(self, workdir: str, parent=None) -> None:
        super().__init__(parent)
        self.workdir = workdir
        self.embedded = False
        self.process = None
        layout = QtWidgets.QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        self.host = QtWidgets.QWidget(self)
        self.host.setAttribute(Qt.WidgetAttribute.WA_NativeWindow, True)
        layout.addWidget(self.host)
        # Konsole embedding is opt-in: an external terminal window is a common
        # source of focus and docking bugs. The pty fallback is the default.
        if os.environ.get("CARBINE_USE_KONSOLE") == "1":
            self.try_embed()

    def try_embed(self) -> None:
        if not shutil.which("konsole") or not shutil.which("xdotool"):
            return
        try:
            self.process = subprocess.Popen([
                "konsole", "--hide-menubar", "--hide-tabbar",
                "--workdir", self.workdir,
            ])
        except OSError:
            return
        QtCore.QTimer.singleShot(700, self.attach_window)

    def attach_window(self) -> None:
        try:
            found = subprocess.check_output(
                ["xdotool", "search", "--class", "konsole"],
                stderr=subprocess.DEVNULL,
            ).decode().split()
        except (OSError, subprocess.CalledProcessError):
            return
        if not found:
            return
        window = QtGui.QWindow.fromWinId(int(found[-1]))
        if window is None:
            return
        container = QtWidgets.QWidget.createWindowContainer(window, self.host)
        self.host.layout().addWidget(container) if self.host.layout() else None
        if self.host.layout() is None:
            layout = QtWidgets.QVBoxLayout(self.host)
            layout.setContentsMargins(0, 0, 0, 0)
            layout.addWidget(container)
        self.embedded = True

    def closeEvent(self, event) -> None:
        if self.process is not None and self.process.poll() is None:
            self.process.terminate()
        super().closeEvent(event)


# Imported late to keep the module importable on headless platforms.
from PySide6 import QtGui  # noqa: E402
