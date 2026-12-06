"""Enginebay'N3 smoke: launch, workspaces, input, undo, code and rendering."""

import os

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
pytest.importorskip("PySide6")

import carbine  # noqa: E402
from PySide6 import QtCore, QtGui, QtTest, QtWidgets  # noqa: E402

import carbine.editor as editor  # noqa: E402
from carbine import enginebay_code, enginebay_style, enginebay_undo  # noqa: E402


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


def test_enginebay_n3_flows(window, tmp_path):
    win = window
    assert win.windowTitle() == "Enginebay'N3"
    assert win.pages.count() == 4
    assert [button.text() for button in win.workspaces.values()] == [
        "Layout", "Build", "Animate", "Script"]
    assert len(win.properties.findChildren(QtWidgets.QToolButton)) == 5

    names = [win.scene_view.tree.topLevelItem(i).text(0)
             for i in range(win.scene_view.tree.topLevelItemCount())]
    assert "World" not in names
    assert "Groundplane" in names

    menu = win.build_add_menu()
    assert [action.text() for action in menu.actions()] == [
        "Object", "Overlay", "Procedural", "Text File"]

    win.add_kind("cube")
    assert win.selected is not None
    assert "Added cube" in win.output.toPlainText()

    win.viewport.setFocus()
    QtTest.QTest.keyClick(win, QtCore.Qt.Key_G)
    assert win.transform and win.transform["mode"] == "move"
    QtTest.QTest.keyClick(win, QtCore.Qt.Key_X)
    assert win.transform["axis"] == "x"
    win.show_numeric("2")
    win.commit_numeric()
    assert win.selected.position.x == pytest.approx(2.0, abs=0.01)

    # Undo / redo the typed move through the editor's public command stack.
    before = win.selected.position.x
    win.do_undo()
    assert win.selected.position.x != pytest.approx(before)
    win.do_redo()
    assert win.selected.position.x == pytest.approx(before)

    win.viewport.setFocus()
    QtTest.QTest.keyClick(win, QtCore.Qt.Key_2)
    assert win.properties.tab == "Object"
    QtTest.QTest.keyClick(win, QtCore.Qt.Key_1)
    assert win.properties.tab == "Scene"

    QtTest.QTest.keyClick(win, QtCore.Qt.Key_QuoteLeft, QtCore.Qt.ShiftModifier)
    assert win.fly_mode is True
    QtTest.QTest.keyClick(win, QtCore.Qt.Key_Escape)
    assert win.fly_mode is False

    win.select_mode("Code")
    assert win.pages.currentIndex() == 3
    assert isinstance(win.terminal, QtWidgets.QPlainTextEdit)

    source = tmp_path / "note.py"
    source.write_text("print('n3')\n", encoding="utf-8")
    win.import_file(str(source))
    assert (win.project_root / "note.py").is_file()
    editor_tab = win.open_in_code(str(win.project_root / "note.py"))
    assert editor_tab is not None
    assert win.code_tabs.tabbar.tabText(win.code_tabs.tabbar.count() - 1) == "note.py"

    win.save_project(str(tmp_path / "ProjectN3"))
    assert win.project == str(tmp_path / "ProjectN3")

    win.frame()
    assert win.viewport.image is not None


def test_multi_select_and_delete_undo(window):
    win = window
    win.add_kind("cube")
    first = win.selected
    win.add_kind("sphere")
    second = win.selected
    win.select_nodes([first, second])
    assert len(win.selection) == 2
    win.set_property("visible", False)
    assert not first.visible and not second.visible
    win.do_undo()
    assert first.visible and second.visible
    names = {first.name, second.name}
    win.delete_nodes([first, second])
    assert not win.selection
    assert not names & {node.name for node in win.all_nodes()}
    win.do_undo()
    assert names <= {node.name for node in win.all_nodes()}


def test_gizmo_draws_every_mode(window):
    win = window
    win.add_kind("cube")
    image = QtGui.QImage(240, 160, QtGui.QImage.Format.Format_ARGB32)
    painter = QtGui.QPainter(image)
    try:
        for mode in ("move", "rotate", "scale"):
            win.gizmo_mode = mode
            win.draw_viewport_overlays(painter)
    finally:
        painter.end()
    from carbine.enginebay_gizmo import Gizmo, GizmoView
    view = GizmoView(lambda _point: (120, 80), lambda _point: 12.0)
    for axis in "xyz":
        points = Gizmo(view, "rotate").ring_points((0.0, 0.0, 0.0), axis)
        assert len(points) == 49 and all(point is not None for point in points)


def test_transform_modes_and_duplicate_undo(window):
    win = window
    win.add_kind("cube")
    node = win.selected
    win.start_transform("rotate")
    win.apply_transform(10, 0)
    assert node.rotationEuler.z == pytest.approx(5.0, abs=0.01)
    win.confirm_transform()
    win.do_undo()
    assert node.rotationEuler.z == pytest.approx(0.0)

    win.start_transform("scale")
    win.apply_transform(10, 0)
    assert node.size.x > 1.0
    win.confirm_transform()

    win.copy_node()
    assert len(win.selection) == 1 and win.selected is not node
    win.do_undo()
    assert node in win.all_nodes()


def test_code_editor_features(window, tmp_path):
    source = tmp_path / "demo.py"
    source.write_text("def hello():\n    return 'world'\n", encoding="utf-8")
    tabs = enginebay_code.CodeTabs()
    editor = tabs.open(str(source))
    assert editor is not None
    assert editor.language == "python"
    assert editor.toPlainText().count("\n") == 2
    assert isinstance(editor.highlighter, enginebay_code.SyntaxHighlighter)
    editor.setPlainText("")
    editor.insertPlainText("def bye():\n    return 1\n")
    assert editor.isModified()
    tabs.save_current()
    assert "bye" in source.read_text(encoding="utf-8")
    tabs.find.setText("bye")
    tabs.search(False)
    assert "bye" in source.read_text(encoding="utf-8")


def test_number_field_ignores_wheel_without_focus(window):
    from carbine.enginebay_widgets import NumberField
    values = []
    field = NumberField(5.0, values.append)
    field.clearFocus()
    event = QtGui.QWheelEvent(
        QtCore.QPointF(1, 1), QtCore.QPointF(1, 1), QtCore.QPoint(0, 0),
        QtCore.QPoint(0, 120), QtCore.Qt.MouseButton.NoButton,
        QtCore.Qt.KeyboardModifier.NoModifier, QtCore.Qt.ScrollPhase.NoScrollPhase, False)
    field.wheelEvent(event)
    assert values == []


def test_play_runs_main_and_injects_input(window, tmp_path, monkeypatch):
    win = window
    monkeypatch.setattr(win, "project_root", tmp_path)
    (tmp_path / "main.py").write_text("import carbine\nPLAYED = True\n",
                                      encoding="utf-8")
    win.toggle_play()
    assert win.player.enabled is True
    assert "Ran main.py" in win.layout_output.toPlainText()
    win.toggle_play()
    assert win.player.enabled is False


def test_apply_procedural_texture(window):
    win = window
    node = carbine.new("cube", name="Skinned")
    win.apply_procedural_texture(node, "grass")
    assert node.texture and node.texture.endswith(".ktx2")
    node.destroy()


def test_physics_panel_handles_touching_and_markers(window):
    win = window
    win.add_kind("cube")
    win.properties.select("Physics")
    labels = [label.text() for label in win.properties.findChildren(QtWidgets.QLabel)]
    assert "touching" in labels

    sky = next(node for node in win.all_nodes() if node.kind == "sky")
    win.select_node(sky)
    win.properties.select("Physics")
    labels = [label.text() for label in win.properties.findChildren(QtWidgets.QLabel)]
    panels = [button.text() for button in
              win.properties.findChildren(QtWidgets.QPushButton)]
    assert any("SCENERY" in text for text in panels)
    assert "Sky colours live in the World tab" in labels
    assert not any("COLLISION" in text for text in panels)


def test_destroyed_node_does_not_spam_transform(window):
    win = window
    win.add_kind("cube")
    node = win.selected
    win.start_transform("move")
    node.destroy()
    win.apply_transform(10, 0)
    assert win.transform is None
    win.viewport_move(QtCore.QPointF(20, 20))


def test_object_context_menu_actions(window):
    win = window
    win.add_kind("cube")
    menu = win.build_object_menu(win.selected)
    labels = [action.text() for action in menu.actions()]
    assert "Rename…" in labels
    assert "Duplicate" in labels
    assert any(text.startswith("Move") for text in labels)
    assert "Delete" in labels


def test_active_viewport_tracking(window):
    win = window
    assert win.vw() is win.viewport
    other = win.viewports[1]
    QtTest.QTest.mousePress(other, QtCore.Qt.MouseButton.LeftButton,
                            QtCore.Qt.KeyboardModifier.NoModifier, QtCore.QPoint(10, 10))
    QtTest.QTest.mouseRelease(other, QtCore.Qt.MouseButton.LeftButton,
                              QtCore.Qt.KeyboardModifier.NoModifier, QtCore.QPoint(10, 10))
    assert win.vw() is other


def test_scene_view_live_updates(window):
    win = window
    view = win.scene_view
    assert view.mode == "files"

    def names():
        return [item.text(0) for item in view.items()]

    win.add_kind("cube")
    assert "Cube" in names()

    carbine.new("cube", name="FromRepl")
    assert "FromRepl" not in names()
    for _ in range(31):
        win.frame()
    assert "FromRepl" in names()

    item = next(item for item in view.items() if item.text(0) == "FromRepl")
    item.setSelected(True)
    view.refresh()
    assert any(entry.text(0) == "FromRepl" and entry.isSelected()
               for entry in view.items())


def test_import_from_files_panel_and_drop(window, tmp_path, monkeypatch):
    win = window
    monkeypatch.setattr(win, "project_root", tmp_path)
    for view in win.scene_views:
        view.root = tmp_path
    asset = tmp_path / "beep.wav"
    asset.write_bytes(b"RIFF\x00\x00\x00\x00WAVEfmt ")
    win.scene_view.refresh()
    items = [win.scene_view.tree.topLevelItem(i)
             for i in range(win.scene_view.tree.topLevelItemCount())]
    item = next(item for item in items if item.text(0) == "beep.wav")
    win.scene_view.double_clicked(item, 0)
    assert any(node.name == "beep" for node in win.all_nodes())
    assert "Imported beep.wav" in win.output.toPlainText()

    # Files / Dolphin / Nautilus drops arrive as text/uri-list.
    mime = QtCore.QMimeData()
    mime.setUrls([QtCore.QUrl.fromLocalFile(str(asset))])
    event = QtGui.QDropEvent(
        QtCore.QPointF(10, 10), QtCore.Qt.DropAction.CopyAction, mime,
        QtCore.Qt.MouseButton.LeftButton, QtCore.Qt.KeyboardModifier.NoModifier,
    )
    win.viewport.dropEvent(event)
    assert win.output.toPlainText().count("Imported beep.wav") == 2


def test_icon_pack_loads():
    names = (
        "cube", "video", "sound", "frame", "folder", "py", "txt", "md", "ron",
        "file", "search", "plus", "close", "gear", "play", "pause", "refresh",
        "terminal", "code", "layers", "move", "rotate", "scale", "transform",
        "procedural", "particle", "import-blend", "terrain", "vehicle", "seat",
    )
    for name in names:
        assert not enginebay_style.icon(name).isNull()


def test_undo_stack_record(tmp_path):
    stack = enginebay_undo.UndoStack()
    node = carbine.new("cube")
    before = node.position
    node.position = (3.0, 2.0, 1.0)
    stack.changed_attr(node, "position", before, node.position)
    assert node.position.x == pytest.approx(3.0)
    stack.undo()
    assert node.position.x == pytest.approx(before.x)
    stack.redo()
    assert node.position.x == pytest.approx(3.0)
    node.destroy()
