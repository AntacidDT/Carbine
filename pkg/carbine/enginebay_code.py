"""VS Code-flavoured code surface for Enginebay'N3.

A custom QPlainTextEdit with a line-number gutter, syntax highlighting, tabs,
a find bar and a status strip.  No web view and no second editor framework.
"""

from __future__ import annotations

import re
from pathlib import Path

from PySide6 import QtCore, QtGui, QtWidgets

from . import enginebay_style as style

Qt = QtCore.Qt


def highlighter_for(path: Path):
    suffix = path.suffix.lower()
    if suffix == ".py":
        return "python"
    if suffix == ".ron":
        return "ron"
    if suffix == ".md":
        return "markdown"
    return "plain"


class SyntaxHighlighter(QtGui.QSyntaxHighlighter):
    """Small, deterministic rule sets for the file types a Carbine project has."""

    RULES = {
        "python": [
            (r"#[^\n]*", "comment"),
            (r"(?:\"\"\"|\'\'\')[\s\S]*?(?:\"\"\"|\'\'\')", "string"),
            (r'"(?:\\.|[^"\\])*"|\'(?:\\.|[^\'\\])*\'', "string"),
            (r"\b\d+(?:\.\d+)?\b", "number"),
            (r"\b(def|class|return|if|elif|else|for|while|import|from|as|with|try|"
             r"except|finally|lambda|yield|pass|break|continue|raise|in|is|not|"
             r"and|or|True|False|None|async|await|global|nonlocal|assert|del)\b", "keyword"),
            (r"\b(print|len|range|str|int|float|list|dict|set|tuple|open|super|"
             r"self|carbine|app)\b", "builtin"),
            (r"\b[A-Za-z_]\w*(?=\s*\()", "function"),
            (r"\b[A-Z][A-Za-z0-9_]*\b", "type"),
        ],
        "ron": [
            (r"//[^\n]*", "comment"),
            (r'"(?:\\.|[^"\\])*"', "string"),
            (r"\b\d+(?:\.\d+)?\b", "number"),
            (r"\b(true|false|None|Some)\b", "keyword"),
            (r"^\s*[A-Za-z_]\w*(?=\s*:)", "builtin"),
        ],
        "markdown": [
            (r"^#{1,6} .*$", "keyword"),
            (r"`[^`]*`", "string"),
            (r"\*\*[^*]+\*\*", "function"),
            (r"\[[^\]]+\]\([^)]+\)", "builtin"),
        ],
        "plain": [],
    }

    def __init__(self, document, language: str) -> None:
        super().__init__(document)
        self.language = language
        self.formats = []
        for pattern, token in self.RULES.get(language, []):
            fmt = QtGui.QTextCharFormat()
            fmt.setForeground(QtGui.QColor(style.PALETTE.get(token, style.PALETTE["text"])))
            if token == "keyword":
                fmt.setFontWeight(QtGui.QFont.Weight.Bold)
            self.formats.append((re.compile(pattern), fmt))

    def highlightBlock(self, text: str) -> None:
        for pattern, fmt in self.formats:
            for match in pattern.finditer(text):
                self.setFormat(match.start(), match.end() - match.start(), fmt)


class LineNumbers(QtWidgets.QWidget):
    def __init__(self, editor: "CodeEditor") -> None:
        super().__init__(editor)
        self.editor = editor

    def sizeHint(self) -> QtCore.QSize:
        return QtCore.QSize(self.editor.gutter_width, 0)

    def paintEvent(self, event) -> None:
        painter = QtGui.QPainter(self)
        painter.fillRect(event.rect(), QtGui.QColor(style.PALETTE["gutter"]))
        block = self.editor.firstVisibleBlock()
        number = block.blockNumber()
        top = self.editor.blockBoundingGeometry(block).translated(self.editor.contentOffset()).top()
        bottom = top + self.editor.blockBoundingRect(block).height()
        pen = QtGui.QPen(QtGui.QColor(style.PALETTE["muted"]))
        painter.setPen(pen)
        while block.isValid() and top <= event.rect().bottom():
            if block.isVisible() and bottom >= event.rect().top():
                painter.drawText(0, int(top), self.width() - 6,
                                 int(self.editor.blockBoundingRect(block).height()),
                                 Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter,
                                 str(number + 1))
            block = block.next()
            top = bottom
            bottom = top + self.editor.blockBoundingRect(block).height()
            number += 1
        painter.end()


class CodeEditor(QtWidgets.QPlainTextEdit):
    """A text tab: path, highlighter, gutter and cursor reporting."""

    cursorMoved = QtCore.Signal(int, int)

    def __init__(self, path: str | Path, text: str = "") -> None:
        super().__init__()
        self.path = Path(path)
        self.language = highlighter_for(self.path)
        self.setObjectName("code")
        self.setPlainText(text)
        self.highlighter = SyntaxHighlighter(self.document(), self.language)
        self.gutter_width = 44
        self.gutter = LineNumbers(self)
        self.setViewportMargins(self.gutter_width, 0, 0, 0)
        self.verticalScrollBar().valueChanged.connect(self._scroll)
        self.cursorPositionChanged.connect(self.report)
        self.setTabStopDistance(4 * self.fontMetrics().horizontalAdvance(" "))
        self.report()

    def _scroll(self, _value) -> None:
        self.gutter.update()

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self.gutter.setGeometry(0, 0, self.gutter_width, self.height())

    def report(self) -> None:
        cursor = self.textCursor()
        self.cursorMoved.emit(cursor.blockNumber() + 1, cursor.columnNumber() + 1)
        digits = max(2, len(str(self.blockCount())))
        self.gutter_width = 24 + digits * 8
        self.setViewportMargins(self.gutter_width, 0, 0, 0)
        self.gutter.update()

    def isModified(self) -> bool:
        return self.document().isModified()

    def setModified(self, value: bool) -> None:
        self.document().setModified(value)

    def save(self) -> None:
        self.path.write_text(self.toPlainText(), encoding="utf-8")
        self.setModified(False)

    def path_label(self) -> str:
        return "/".join(self.path.parts[-3:])


class CodeTabs(QtWidgets.QWidget):
    """Tab bar, editor stack, find bar and a VS Code-style status strip."""

    def __init__(self, on_log=None) -> None:
        super().__init__()
        self.setObjectName("codeArea")
        self.on_log = on_log
        self.editors: list[CodeEditor] = []
        self.tabbar = QtWidgets.QTabBar()
        self.tabbar.setDrawBase(False)
        self.tabbar.setTabsClosable(True)
        self.tabbar.setMovable(True)
        self.tabbar.setObjectName("codeTabs")
        self.tabbar.currentChanged.connect(self.show_editor)
        self.tabbar.tabCloseRequested.connect(self.close_tab)
        self.stack = QtWidgets.QStackedWidget()

        self.find = QtWidgets.QLineEdit()
        self.find.setObjectName("find")
        self.find.setPlaceholderText("Find")
        self.find.returnPressed.connect(lambda: self.search(False))
        self.find_bar = QtWidgets.QWidget()
        row = QtWidgets.QHBoxLayout(self.find_bar)
        row.setContentsMargins(8, 2, 8, 2)
        row.addWidget(QtWidgets.QLabel("Find"))
        row.addWidget(self.find)
        prev = QtWidgets.QToolButton()
        prev.setText("↑")
        prev.clicked.connect(lambda: self.search(True))
        nxt = QtWidgets.QToolButton()
        nxt.setText("↓")
        nxt.clicked.connect(lambda: self.search(False))
        row.addWidget(prev)
        row.addWidget(nxt)
        close = QtWidgets.QToolButton()
        close.setText("×")
        close.clicked.connect(self.find_bar.hide)
        row.addWidget(close)
        self.find_bar.hide()

        self.breadcrumb = QtWidgets.QLabel("")
        self.breadcrumb.setObjectName("secondary")
        self.status = QtWidgets.QLabel("")
        self.status.setObjectName("codeStatus")
        strip = QtWidgets.QHBoxLayout()
        strip.setContentsMargins(8, 1, 8, 1)
        strip.addWidget(self.breadcrumb, 1)
        strip.addWidget(self.status)

        self.empty = QtWidgets.QLabel("No file open\n\nDouble-click a file in the Scene list\nto edit it here.")
        self.empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.empty.setObjectName("secondary")
        self.holder = QtWidgets.QStackedWidget()
        self.holder.addWidget(self.empty)
        self.holder.addWidget(self.stack)
        self.holder.setCurrentWidget(self.empty)
        layout = QtWidgets.QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        layout.addWidget(self.tabbar)
        layout.addWidget(self.find_bar)
        layout.addWidget(self.holder, 1)
        layout.addLayout(strip)

    # ---- tabs ------------------------------------------------------------
    def open(self, path: str | Path) -> CodeEditor | None:
        target = Path(path)
        for editor in self.editors:
            if editor.path == target:
                self.show_editor(self.editors.index(editor))
                return editor
        try:
            text = target.read_text(encoding="utf-8")
        except (OSError, UnicodeError):
            return None
        editor = CodeEditor(target, text)
        editor.modificationChanged.connect(lambda _d, e=editor: self.mark_dirty(e))
        editor.cursorMoved.connect(self.cursor_status)
        self.editors.append(editor)
        self.stack.addWidget(editor)
        index = self.tabbar.addTab(style.icon("py" if target.suffix == ".py" else
                                              "ron" if target.suffix == ".ron" else
                                              "md" if target.suffix == ".md" else "txt"),
                                   target.name)
        self.tabbar.setTabData(index, str(target))
        self.tabbar.setCurrentIndex(index)
        self.show_editor(index)
        return editor

    def mark_dirty(self, editor: CodeEditor) -> None:
        index = self.editors.index(editor) if editor in self.editors else -1
        if index < 0:
            return
        name = editor.path.name
        self.tabbar.setTabText(index, f"{name} ●" if editor.isModified() else name)

    def show_editor(self, index: int) -> None:
        self.holder.setCurrentWidget(self.stack if self.editors else self.empty)
        if 0 <= index < self.stack.count():
            self.stack.setCurrentIndex(index)
            editor = self.current()
            self.breadcrumb.setText(editor.path_label() if editor else "")
            self.cursor_status(1, 1)

    def close_tab(self, index: int) -> None:
        editor = self.editors[index]
        if editor.isModified():
            answer = QtWidgets.QMessageBox.question(
                self, "Enginebay", f"Save changes to {editor.path.name}?",
                QtWidgets.QMessageBox.StandardButton.Save |
                QtWidgets.QMessageBox.StandardButton.Discard |
                QtWidgets.QMessageBox.StandardButton.Cancel,
            )
            if answer == QtWidgets.QMessageBox.StandardButton.Cancel:
                return
            if answer == QtWidgets.QMessageBox.StandardButton.Save:
                editor.save()
        self.stack.removeWidget(editor)
        editor.deleteLater()
        self.editors.pop(index)
        self.tabbar.removeTab(index)
        if not self.editors:
            self.holder.setCurrentWidget(self.empty)
            self.breadcrumb.clear()

    def current(self) -> CodeEditor | None:
        index = self.tabbar.currentIndex()
        return self.editors[index] if 0 <= index < len(self.editors) else None

    def save_current(self) -> bool:
        editor = self.current()
        if editor is None:
            return False
        try:
            editor.path.write_text(editor.toPlainText(), encoding="utf-8")
        except OSError:
            return False
        editor.setModified(False)
        self.mark_dirty(editor)
        if self.on_log:
            self.on_log(f"Saved {editor.path.name}", "success")
        return True

    def search(self, backwards: bool) -> None:
        editor = self.current()
        needle = self.find.text()
        if editor is None or not needle:
            return
        flags = QtGui.QTextDocument.FindFlags()
        if backwards:
            flags |= QtGui.QTextDocument.FindFlag.FindBackward
        found = editor.document().find(needle, editor.textCursor(), flags)
        if found.isNull():
            cursor = editor.textCursor()
            cursor.movePosition(QtGui.QTextCursor.MoveOperation.Start if backwards
                                else QtGui.QTextCursor.MoveOperation.End)
            found = editor.document().find(needle, cursor, flags)
        if not found.isNull():
            editor.setTextCursor(found)
            editor.setFocus()
        else:
            self.find.setStyleSheet("color: #E05252;")

    def toggle_find(self) -> None:
        self.find_bar.setVisible(not self.find_bar.isVisible())
        if self.find_bar.isVisible():
            self.find.setFocus()
            self.find.selectAll()

    def cursor_status(self, line: int, column: int) -> None:
        editor = self.current()
        language = editor.language.upper() if editor else "PLAIN"
        self.status.setText(f"  Ln {line}, Col {column}    UTF-8    {language}    Spaces: 4")

    def keyPressEvent(self, event) -> None:
        if event.modifiers() & Qt.KeyboardModifier.ControlModifier and event.key() == Qt.Key.Key_F:
            self.toggle_find()
            return
        super().keyPressEvent(event)
