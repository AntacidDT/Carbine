"""End-to-end smoke test for Enginebay.

Drives the real Qt window headlessly through the flows that matter: launch,
add/select, modal transforms, fly mode, workspace switch, REPL, output, save,
theme toggle and a rendered frame. No modal dialogs are opened; their targets
are replaced or their menu builders are inspected directly.
"""

import os
import time

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

pytest.importorskip("PySide6")

import carbine  # noqa: E402
from PySide6 import QtCore, QtTest, QtWidgets  # noqa: E402

import carbine.editor as editor  # noqa: E402


@pytest.fixture
def window():
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    old_cap = carbine.fpsCap
    win = editor.Enginebay()
    win.show()
    app.processEvents()
    yield win
    win.close()
    carbine.fpsCap = old_cap
    app.processEvents()


def test_enginebay_smoke_flows(window, tmp_path, monkeypatch):
    win = window

    assert win.pages.count() == 2
    assert not hasattr(win.viewport, "toolbar")

    menu = win.build_add_menu()
    assert [action.text() for action in menu.actions()] == ["Object", "Text File"]
    object_items = [a.text() for a in menu.actions()[0].menu().actions()]
    text_items = [a.text() for a in menu.actions()[1].menu().actions()]
    assert "Cube" in object_items
    assert text_items == ["Python", "Markdown", "Text"]

    before = carbine.scene.nodeCount
    win.add_kind("cube")
    assert carbine.scene.nodeCount > before
    assert win.selected is not None
    assert "Added cube" in win.output.toPlainText()

    view = win.scene_view.tree
    names = [view.topLevelItem(i).text(0) for i in range(view.topLevelItemCount())]
    assert "World" not in names
    assert "Groundplane" in names
    assert len(win.properties.findChildren(QtWidgets.QToolButton)) == 5

    win.add_text_file(".py", "print(1)\n")
    win.scene_view.refresh()
    names = [win.scene_view.tree.topLevelItem(i).text(0) for i in range(win.scene_view.tree.topLevelItemCount())]
    py_path = next(win.project_root.glob("*.py"))
    assert py_path.name in names
    win.open_in_code(str(py_path))
    assert win.pages.currentIndex() == 1
    assert win.code_dock.tabText(win.code_dock.count() - 1) == py_path.name

    source = tmp_path / "imported.txt"
    source.write_text("hello")
    win.import_file(str(source))
    assert (win.project_root / "imported.txt").is_file()

    monkeypatch.setattr(carbine, "blendObjects", lambda path: ["Crate", "Ball"])
    monkeypatch.setattr(
        carbine, "importBlend",
        lambda path, object="all", **kwargs: (
            carbine.new("model", name=object) if object != "all"
            else [carbine.new("model", name="Crate"), carbine.new("model", name="Ball")]
        ),
    )
    monkeypatch.setattr(
        QtWidgets.QInputDialog, "getItem",
        lambda *args, **kwargs: ("Crate", True),
    )
    win.import_blend_dialog(str(tmp_path / "scene.blend"))
    assert win.selected is not None and win.selected.name == "Crate"

    win.viewport.setFocus()
    QtTest.QTest.keyClick(win, QtCore.Qt.Key_G)
    assert win.transform and win.transform["mode"] == "move"
    QtTest.QTest.keyClick(win, QtCore.Qt.Key_X)
    assert win.transform and win.transform["axis"] == "x"
    win.show_numeric("2")
    win.commit_numeric()
    assert win.selected.position.x == pytest.approx(2.0, abs=0.01)

    win.viewport.setFocus()
    QtTest.QTest.keyClick(win, QtCore.Qt.Key_QuoteLeft, QtCore.Qt.ShiftModifier)
    assert win.fly_mode is True
    QtTest.QTest.keyClick(win, QtCore.Qt.Key_Escape)
    assert win.fly_mode is False

    win.viewport.setFocus()
    QtTest.QTest.keyClick(win, QtCore.Qt.Key_2)
    assert win.properties.tab == "Object"
    QtTest.QTest.keyClick(win, QtCore.Qt.Key_1)
    assert win.properties.tab == "Scene"

    win.select_mode("Code")
    assert win.pages.currentIndex() == 1
    assert hasattr(win.konsole, "fallback")
    win.select_mode("Build")
    assert win.pages.currentIndex() == 0

    win.code_repl.entry.setText('carbine.new("sphere", name="Smoke")')
    win.code_repl.send()
    assert any(node.name == "Smoke" for node in carbine.objects())

    folder = str(tmp_path / "SmokeProject")
    monkeypatch.setattr(
        QtWidgets.QFileDialog, "getSaveFileName",
        lambda *args, **kwargs: (folder, ""),
    )
    win.save_project()
    assert win.project == folder

    start_mode = editor.GLOBAL_MODE
    win.toggle_theme()
    app = QtWidgets.QApplication.instance()
    for _ in range(40):
        app.processEvents()
        time.sleep(0.01)
    assert editor.GLOBAL_MODE != start_mode

    win.frame()
    assert win.viewport.image is not None
