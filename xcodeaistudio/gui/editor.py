"""Swift 编辑器：行号、折叠、语法高亮、自动补全、错误标记、多标签、自动保存。"""
from __future__ import annotations

import re
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from PySide6.QtCore import QPoint, QRect, QSize, Qt, QTimer, Signal
from PySide6.QtGui import (QColor, QFont, QKeyEvent, QPainter, QPalette, QPolygon, QTextCharFormat,
                           QTextCursor, QTextFormat, QFontMetrics, QSyntaxHighlighter)
from PySide6.QtWidgets import (QCompleter, QPlainTextEdit, QTabWidget, QTextEdit, QVBoxLayout,
                               QWidget, QLabel, QHBoxLayout, QToolButton)

from . import theme

SWIFT_KEYWORDS = """import class struct enum protocol extension func var let init deinit subscript
static final override private public internal fileprivate open lazy weak unowned mutating
nonmutating convenience required typealias associatedtype where as is in return if else guard
switch case default for while repeat do try catch throw throws defer break continue fallthrough
self Self super nil true false async await actor some any operator precedencegroup willSet
didSet get set""".split()

SWIFT_API = """SwiftUI UIKit Foundation Combine WebKit MapKit AVFoundation CoreData PhotosUI
AppStorage SceneStorage State Binding StateObject ObservedObject EnvironmentObject Environment
View App Scene WindowGroup VStack HStack ZStack LazyVStack LazyHStack Grid GridRow GridItem
ScrollView List Form Section NavigationStack NavigationSplitView NavigationLink NavigationView
TabView Text Image Button Toggle Picker Slider Stepper TextField SecureField Label Link Menu
ProgressView Spacer Divider Group GeometryReader ScrollViewReader AnyView EmptyView
Color Font Shape Path RoundedRectangle Capsule Circle Rectangle LinearGradient AngularGradient
RadialGradient Material ImageRenderer ShareLink Table Chart Animation withAnimation
UIView UIViewController UILabel UIButton UIImage UIColor UIFont UIWindow UIWindowScene
UINavigationController UITableView UICollectionView UIStackView UIScrollView UITextField
WKWebView URLRequest URLSession URL JSONDecoder JSONEncoder UserDefaults Bundle FileManager
Date UUID Data Codable Identifiable Hashable Equatable CaseIterable ObservableObject Published
MainActor Task DispatchQueue NotificationCenter Timer Locale Calendar TimeZone
UIApplicationDelegate UIApplication SceneDelegate UIViewRepresentable
UIViewControllerRepresentable Coordinator Preview NavigationTitle Toolbar ToolbarItem
Sheet Alert ConfirmationDialog ContextMenu SwipeActions Refreshable Searchable TabItem
padding foregroundStyle background frame navigationTitle toolbar tabItem sheet alert
buttonStyle textFieldStyle listStyle sectionHeader onAppear onDisappear onChange task
""".split()

TOKEN_SPECS: List[Tuple[str, str]] = [
    ("comment", r"//[^\n]*"),
    ("string", r'"""(?:.|\n)*?"""'),
    ("string", r'"(?:[^"\\\n]|\\.)*"'),
    ("attribute", r"@[A-Za-z_][A-Za-z0-9_]*"),
    ("number", r"\b\d+(?:\.\d+)?\b"),
    ("property", r"\.\b[A-Za-z_][A-Za-z0-9_]*\b"),
    ("type", r"\b[A-Z][A-Za-z0-9_]*\b"),
    ("function", r"\b[a-z_][A-Za-z0-9_]*(?=\s*\()"),
    ("keyword", r"\b(?:" + "|".join(SWIFT_KEYWORDS) + r")\b"),
]


class SwiftHighlighter(QSyntaxHighlighter):
    """Swift 语法高亮（含多行注释跨行状态）。"""

    def __init__(self, document):
        super().__init__(document)
        from PySide6.QtCore import QRegularExpression
        self.rules = []
        for kind, pattern in TOKEN_SPECS:
            fmt = QTextCharFormat()
            fmt.setForeground(QColor(theme.SYNTAX[kind]))
            if kind == "keyword":
                fmt.setFontWeight(QFont.DemiBold)
            if kind == "comment":
                fmt.setFontItalic(True)
            self.rules.append((QRegularExpression(pattern), fmt))
        self.multi = QTextCharFormat()
        self.multi.setForeground(QColor(theme.SYNTAX["comment"]))
        self.multi.setFontItalic(True)
        self.start_expr = QRegularExpression(r"/\*")
        self.end_expr = QRegularExpression(r"\*/")

    def highlightBlock(self, text: str):
        for regex, fmt in self.rules:
            it = regex.globalMatch(text)
            while it.hasNext():
                m = it.next()
                self.setFormat(m.capturedStart(), m.capturedLength(), fmt)
        self.setCurrentBlockState(0)
        if self.previousBlockState() == 1:
            start = 0
        else:
            first = self.start_expr.match(text)
            start = first.capturedStart() if first.hasMatch() else -1
        while start >= 0:
            end_match = self.end_expr.match(text, start)
            if end_match.hasMatch():
                length = end_match.capturedEnd() - start
            else:
                length = len(text) - start
                self.setCurrentBlockState(1)
            self.setFormat(start, length, self.multi)
            nxt = self.start_expr.match(text, start + length)
            start = nxt.capturedStart() if nxt.hasMatch() else -1


class LineNumberArea(QWidget):
    def __init__(self, editor: "CodeEditor"):
        super().__init__(editor)
        self.editor = editor

    def sizeHint(self) -> QSize:
        return QSize(self.editor.gutter_width(), 0)

    def paintEvent(self, event):
        self.editor.paint_gutter(event)

    def mousePressEvent(self, event):
        self.editor.gutter_click(event)


class CodeEditor(QPlainTextEdit):
    """带行号 / 折叠 / 错误标记 / 补全的 Swift 代码编辑器。"""

    cursor_moved = Signal(int, int)
    content_modified = Signal()

    FOLD_ZONE = 14

    def __init__(self, path: str = "", parent=None):
        super().__init__(parent)
        self.path = path
        self.issues: List[Dict] = []
        self.fold_regions: List[Tuple[int, int]] = []
        self.collapsed: set = set()
        self._completer: Optional[QCompleter] = None
        self._gutter = LineNumberArea(self)
        self._font = theme.mono_font(13)
        self.setFont(self._font)
        self.setTabStopDistance(QFontMetrics(self._font).horizontalAdvance(" ") * 4)
        pal = self.palette()
        pal.setColor(QPalette.Base, QColor(theme.C["bg"]))
        pal.setColor(QPalette.Text, QColor(theme.SYNTAX["plain"]))
        pal.setColor(QPalette.Highlight, QColor("#264F78"))
        pal.setColor(QPalette.HighlightedText, QColor("#FFFFFF"))
        self.setPalette(pal)
        self.setLineWrapMode(QPlainTextEdit.NoWrap)
        self.setStyleSheet("QPlainTextEdit { border: none; }")
        self.setCursorWidth(2)
        self._highlighter = SwiftHighlighter(self.document())
        self.blockCountChanged.connect(self._update_gutter_width)
        self.updateRequest.connect(self._update_gutter)
        self.cursorPositionChanged.connect(self._on_cursor)
        self.textChanged.connect(self._on_text_changed)
        self._update_gutter_width()
        self.setup_completer()

    # ------------------------------------------------------------ 布局
    def gutter_width(self) -> int:
        digits = max(3, len(str(self.blockCount())))
        return 14 + self.fontMetrics().horizontalAdvance("9") * digits + self.FOLD_ZONE

    def _update_gutter_width(self, _=None):
        self.setViewportMargins(self.gutter_width(), 0, 0, 0)

    def _update_gutter(self, rect, dy):
        if dy:
            self._gutter.scroll(0, dy)
        else:
            self._gutter.update(0, rect.y(), self._gutter.width(), rect.height())
        if rect.contains(self.viewport().rect()):
            self._update_gutter_width()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        cr = self.contentsRect()
        self._gutter.setGeometry(QRect(cr.left(), cr.top(), self.gutter_width(), cr.height()))

    # ------------------------------------------------------------ 绘制
    def paint_gutter(self, event):
        painter = QPainter(self._gutter)
        painter.fillRect(event.rect(), QColor(theme.C["panel"]))
        painter.setPen(QColor(theme.C["border"]))
        painter.drawLine(self._gutter.width() - 1, event.rect().top(),
                         self._gutter.width() - 1, event.rect().bottom())
        block = self.firstVisibleBlock()
        number = block.blockNumber()
        top = round(self.blockBoundingGeometry(block).translated(self.contentOffset()).top())
        bottom = top + round(self.blockBoundingRect(block).height())
        current_line = self.textCursor().blockNumber()
        num_width = self._gutter.width() - self.FOLD_ZONE
        while block.isValid() and top <= event.rect().bottom():
            if block.isVisible() and bottom >= event.rect().top():
                is_current = number == current_line
                painter.setPen(QColor(theme.C["accent"] if is_current else "#6E6E7A"))
                painter.setFont(self._font)
                painter.drawText(0, top, num_width - 6, self.fontMetrics().height(),
                                 Qt.AlignRight | Qt.AlignVCenter, str(number + 1))
                # 错误圆点
                sev = self._severity_of_line(number)
                if sev:
                    color = QColor(theme.C["red"] if sev == "error" else theme.C["yellow"])
                    painter.setBrush(color)
                    painter.setPen(Qt.NoPen)
                    painter.drawEllipse(2, top + self.fontMetrics().height() // 2 - 2, 4, 4)
                # 折叠三角
                region = self._region_starting_at(number)
                if region:
                    painter.setPen(Qt.NoPen)
                    painter.setBrush(QColor("#8A8A96"))
                    cx = num_width + self.FOLD_ZONE // 2 - 2
                    cy = top + self.fontMetrics().height() // 2
                    if number in self.collapsed:
                        pts = [QPoint(cx - 4, cy - 4), QPoint(cx + 4, cy - 4), QPoint(cx, cy + 3)]
                    else:
                        pts = [QPoint(cx - 4, cy - 5), QPoint(cx + 3, cy), QPoint(cx - 4, cy + 5)]
                    painter.drawPolygon(QPolygon(pts))
            block = block.next()
            top = bottom
            bottom = top + round(self.blockBoundingRect(block).height())
            number += 1

    def gutter_click(self, event):
        if event.position().x() < self.gutter_width() - self.FOLD_ZONE - 8:
            return
        block = self.firstVisibleBlock()
        y = event.position().y()
        top = self.blockBoundingGeometry(block).translated(self.contentOffset()).top()
        while block.isValid():
            h = self.blockBoundingRect(block).height()
            if top <= y <= top + h:
                self.toggle_fold(block.blockNumber())
                return
            top += h
            block = block.next()

    def _severity_of_line(self, line: int) -> Optional[str]:
        for it in self.issues:
            if it.get("line") == line + 1:
                return it.get("severity")
        return None

    # ------------------------------------------------------------ 折叠
    def recompute_folds(self):
        regions: List[Tuple[int, int]] = []
        stack: List[int] = []
        depth = 0
        for i in range(self.blockCount()):
            text = self.document().findBlockByNumber(i).text()
            clean = re.sub(r'"(?:[^"\\]|\\.)*"', '""', text)
            clean = re.sub(r"//.*$", "", clean)
            for ch in clean:
                if ch == "{":
                    if depth == 0:
                        stack.append(i)
                    depth += 1
                elif ch == "}":
                    depth = max(0, depth - 1)
                    if depth == 0 and stack:
                        start = stack.pop()
                        if i > start:
                            regions.append((start, i))
        self.fold_regions = regions

    def _region_starting_at(self, line: int) -> Optional[Tuple[int, int]]:
        for s, e in self.fold_regions:
            if s == line:
                return (s, e)
        return None

    def toggle_fold(self, line: int):
        region = self._region_starting_at(line)
        if not region:
            return
        s, e = region
        collapse = line not in self.collapsed
        for i in range(s + 1, e + 1):
            block = self.document().findBlockByNumber(i)
            if block.isValid():
                block.setVisible(not collapse)
        if collapse:
            self.collapsed.add(line)
        else:
            self.collapsed.discard(line)
        self._gutter.update()
        self.viewport().update()

    def fold_all(self, collapse: bool = True):
        for s, e in self.fold_regions:
            for i in range(s + 1, e + 1):
                b = self.document().findBlockByNumber(i)
                if b.isValid():
                    b.setVisible(not collapse)
            if collapse:
                self.collapsed.add(s)
            else:
                self.collapsed.discard(s)
        self._gutter.update()
        self.viewport().update()

    # ------------------------------------------------------------ 错误标记
    def set_issues(self, issues: List[Dict]):
        self.issues = issues
        selections: List[QTextEdit.ExtraSelection] = []
        for it in issues:
            if it.get("file") and self.path and not str(it["file"]).endswith(Path(self.path).name):
                continue
            block = self.document().findBlockByNumber(max(0, int(it.get("line", 1)) - 1))
            if not block.isValid():
                continue
            sel = QTextEdit.ExtraSelection()
            fmt = QTextCharFormat()
            color = QColor(theme.C["red"] if it.get("severity") == "error" else theme.C["yellow"])
            fmt.setUnderlineStyle(QTextCharFormat.WaveUnderline)
            fmt.setUnderlineColor(color)
            sel.format = fmt
            cursor = QTextCursor(block)
            cursor.select(QTextCursor.LineUnderCursor)
            sel.cursor = cursor
            selections.append(sel)
        self.setExtraSelections(selections)
        self._gutter.update()

    # ------------------------------------------------------------ 补全
    def setup_completer(self):
        self._completer = QCompleter(sorted(set(SWIFT_KEYWORDS) | set(SWIFT_API)), self)
        self._completer.setWidget(self)
        self._completer.setCompletionMode(QCompleter.PopupCompletion)
        self._completer.setCaseSensitivity(Qt.CaseInsensitive)
        self._completer.activated.connect(self._insert_completion)
        popup = self._completer.popup()
        popup.setStyleSheet(
            f"background: {theme.C['panel']}; color: {theme.C['text']};"
            f"selection-background-color: {theme.C['accent']}; border: 1px solid {theme.C['border']};"
            f"font-family: {self._font.family()};")

    def _text_under_cursor(self) -> str:
        cursor = self.textCursor()
        cursor.select(QTextCursor.WordUnderCursor)
        return cursor.selectedText()

    def _insert_completion(self, text: str):
        cursor = self.textCursor()
        cursor.select(QTextCursor.WordUnderCursor)
        cursor.insertText(text)
        self.setTextCursor(cursor)

    def refresh_completion_words(self):
        words = set(SWIFT_KEYWORDS) | set(SWIFT_API)
        text = self.toPlainText()
        words |= {w for w in re.findall(r"\b[A-Za-z_][A-Za-z0-9_]{2,}\b", text)}
        model = self._completer.model()
        from PySide6.QtCore import QStringListModel
        self._completer.setModel(QStringListModel(sorted(words)))

    def keyPressEvent(self, event: QKeyEvent):
        popup = self._completer.popup() if self._completer else None
        if popup and popup.isVisible() and event.key() in (Qt.Key_Enter, Qt.Key_Return, Qt.Key_Tab):
            event.ignore()
            return
        if event.key() == Qt.Key_Space and event.modifiers() & Qt.ControlModifier:
            self.refresh_completion_words()
            self._completer.setCompletionPrefix(self._text_under_cursor())
            self._completer.complete()
            return
        super().keyPressEvent(event)
        prefix = self._text_under_cursor()
        if event.text() and (len(prefix) >= 2 or (prefix and prefix[0].isupper())):
            self.refresh_completion_words()
            self._completer.setCompletionPrefix(prefix)
            if self._completer.completionCount() > 0:
                rect = self.cursorRect()
                rect.setWidth(self._completer.popup().sizeHintForColumn(0) + 30)
                self._completer.complete(rect)
            else:
                popup and popup.hide()
        elif popup:
            popup.hide()

    # ------------------------------------------------------------ 事件
    def _on_cursor(self):
        cur = self.textCursor()
        self.cursor_moved.emit(cur.blockNumber() + 1, cur.columnNumber() + 1)
        self._gutter.update()

    def _on_text_changed(self):
        self.recompute_folds()
        if self.collapsed:
            for start in list(self.collapsed):
                region = self._region_starting_at(start)
                if not region:
                    self.collapsed.discard(start)
        self.content_modified.emit()

    def set_text_silent(self, text: str):
        self.blockSignals(True)
        self.setPlainText(text)
        self.blockSignals(False)
        self.recompute_folds()
        self.document().setModified(False)


class EditorTabs(QTabWidget):
    """多标签编辑 + 自动保存。"""

    save_requested = Signal(str, str)      # path, content
    current_file_changed = Signal(str)
    cursor_changed = Signal(int, int)

    def __init__(self, on_save=None, parent=None):
        super().__init__(parent)
        self.setTabsClosable(True)
        self.setMovable(True)
        self.setDocumentMode(True)
        self.on_save = on_save
        self.editors: Dict[str, CodeEditor] = {}
        self.modified: Dict[str, bool] = {}
        self._autosave = QTimer(self)
        self._autosave.setSingleShot(True)
        self._autosave.setInterval(900)
        self._autosave.timeout.connect(self._do_autosave)
        self._pending: Dict[str, str] = {}
        self.tabCloseRequested.connect(self.close_file)
        self.currentChanged.connect(self._on_tab_changed)

    def open_file(self, path: str, content: str, line: int = 1):
        if path in self.editors:
            idx = self.indexOf(self.editors[path])
            self.setCurrentIndex(idx)
            if line > 1:
                self._goto_line(self.editors[path], line)
            return
        ed = CodeEditor(path)
        ed.set_text_silent(content)
        ed.content_modified.connect(lambda p=path: self._mark_modified(p))
        ed.cursor_moved.connect(self.cursor_changed.emit)
        self.editors[path] = ed
        self.modified[path] = False
        idx = self.addTab(ed, Path(path).name)
        self.setTabToolTip(idx, path)
        self.setCurrentIndex(idx)
        if line > 1:
            self._goto_line(ed, line)

    def _goto_line(self, ed: CodeEditor, line: int):
        cursor = QTextCursor(ed.document().findBlockByNumber(max(0, line - 1)))
        ed.setTextCursor(cursor)
        ed.centerCursor()

    def _mark_modified(self, path: str):
        self.modified[path] = True
        idx = self.indexOf(self.editors[path])
        if idx >= 0:
            self.setTabText(idx, "● " + Path(path).name)
        self._pending[path] = self.editors[path].toPlainText()
        self._autosave.start()

    def _do_autosave(self):
        for path, content in list(self._pending.items()):
            if self.modified.get(path):
                if self.on_save:
                    self.on_save(path, content)
                self.modified[path] = False
                idx = self.indexOf(self.editors[path])
                if idx >= 0:
                    self.setTabText(idx, Path(path).name)
        self._pending.clear()

    def save_now(self):
        self._pending = {p: e.toPlainText() for p, e in self.editors.items() if self.modified.get(p)}
        self._do_autosave()

    def _on_tab_changed(self, index: int):
        ed = self.currentWidget()
        if isinstance(ed, CodeEditor):
            self.current_file_changed.emit(ed.path)
            ed._gutter.update()

    def current_editor(self) -> Optional[CodeEditor]:
        w = self.currentWidget()
        return w if isinstance(w, CodeEditor) else None

    def close_file(self, index: int):
        w = self.widget(index)
        if isinstance(w, CodeEditor):
            if self.modified.get(w.path):
                self._pending[w.path] = w.toPlainText()
                self._do_autosave()
            self.editors.pop(w.path, None)
            self.modified.pop(w.path, None)
        self.removeTab(index)
        if isinstance(w, CodeEditor):
            w.deleteLater()

    def apply_issues(self, issues: List[Dict]):
        for path, ed in self.editors.items():
            ed.set_issues([i for i in issues if str(i.get("file", "")).endswith(Path(path).name)])

    def set_theme_font(self, size: int):
        for ed in self.editors.values():
            ed.setFont(theme.mono_font(size))
