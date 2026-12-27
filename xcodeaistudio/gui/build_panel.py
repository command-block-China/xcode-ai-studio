"""构建与调试面板：Build Log / Errors / Terminal / Console。"""
from __future__ import annotations

import html
from pathlib import Path
from typing import Dict, List, Optional

from PySide6.QtCore import QProcess, Qt, Signal, QProcessEnvironment
from PySide6.QtGui import QColor, QKeyEvent, QTextCursor
from PySide6.QtWidgets import (QHeaderView, QPlainTextEdit, QTabWidget, QTableWidget,
                               QTableWidgetItem, QVBoxLayout, QWidget, QLabel, QHBoxLayout,
                               QPushButton)

from . import theme


class BuildLogView(QPlainTextEdit):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setReadOnly(True)
        self.setFont(theme.mono_font(12))
        self.setStyleSheet("QPlainTextEdit { background:#141417; border:none; }")

    def append_chunk(self, text: str):
        cursor = self.textCursor()
        cursor.movePosition(QTextCursor.End)
        self.setTextCursor(cursor)
        self.insertPlainText(text)
        self.moveCursor(QTextCursor.End)

    def set_log(self, text: str):
        self.setPlainText(text)
        self.moveCursor(QTextCursor.End)


class ErrorTable(QTableWidget):
    open_issue = Signal(str, int)

    def __init__(self, parent=None):
        super().__init__(0, 5, parent)
        self.setHorizontalHeaderLabels(["文件", "行", "级别", "代码", "信息"])
        self.verticalHeader().setVisible(False)
        self.setSelectionBehavior(QTableWidget.SelectRows)
        self.setEditTriggers(QTableWidget.NoEditTriggers)
        self.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeToContents)
        self.horizontalHeader().setSectionResizeMode(4, QHeaderView.Stretch)
        self.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeToContents)
        self.horizontalHeader().setSectionResizeMode(3, QHeaderView.ResizeToContents)
        self.cellDoubleClicked.connect(self._open)

    def set_issues(self, issues: List[Dict]):
        self.setRowCount(0)
        for it in issues:
            row = self.rowCount()
            self.insertRow(row)
            vals = [Path(str(it.get("file", ""))).name, str(it.get("line", "")),
                    it.get("severity", ""), it.get("code", ""), it.get("message", "")]
            for col, v in enumerate(vals):
                cell = QTableWidgetItem(v)
                if it.get("severity") == "error":
                    cell.setForeground(QColor(theme.C["red"]))
                elif it.get("severity") == "warning":
                    cell.setForeground(QColor(theme.C["yellow"]))
                self.setItem(row, col, cell)

    def _open(self, row: int, _col: int):
        file_item = self.item(row, 0)
        line_item = self.item(row, 1)
        if file_item and line_item:
            self.open_issue.emit(file_item.text(), int(line_item.text() or 1))


class Terminal(QPlainTextEdit):
    """轻量终端：真实调用本机 bash，工作目录固定为项目根。"""

    def __init__(self, cwd: str = "", parent=None):
        super().__init__(parent)
        self.cwd = cwd or str(Path.home())
        self.setObjectName("terminal")
        self.setFont(theme.mono_font(12))
        self.setStyleSheet("QPlainTextEdit#terminal { background:#141417; border:none; }")
        self.proc = QProcess(self)
        self.proc.setProcessChannelMode(QProcess.MergedChannels)
        self.proc.readyReadStandardOutput.connect(self._read)
        self.proc.finished.connect(lambda *_: None)
        self.proc.start("bash", ["-lc", "set -o pipefail; exec bash -i"])
        env = QProcessEnvironment.systemEnvironment()
        env.insert("TERM", "dumb")
        self.proc.setProcessEnvironment(env)
        self._started = True
        self.appendPlainText(f"$ cd {self.cwd}   (Xcode AI Studio Terminal)")

    def set_cwd(self, cwd: str):
        self.cwd = cwd

    def _read(self):
        data = bytes(self.proc.readAllStandardOutput()).decode("utf-8", "replace")
        self.moveCursor(QTextCursor.End)
        self.insertPlainText(data)
        self.moveCursor(QTextCursor.End)

    def keyPressEvent(self, event: QKeyEvent):
        if event.key() in (Qt.Key_Return, Qt.Key_Enter):
            line = self.textCursor().block().text()
            idx = line.find("$ ")
            cmd = line[idx + 2:] if idx >= 0 else line
            self.appendPlainText("")
            if cmd.strip():
                if cmd.strip().startswith("cd "):
                    target = cmd.strip()[3:].strip()
                    newdir = Path(self.cwd) / target
                    if newdir.exists():
                        self.cwd = str(newdir.resolve())
                self.proc.write((f"cd {self.cwd} && {cmd}\n").encode())
            self.appendPlainText(f"$ ")
            return
        super().keyPressEvent(event)


class BuildPanel(QWidget):
    open_issue = Signal(str, int)

    def __init__(self, parent=None):
        super().__init__(parent)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(6, 4, 6, 6)
        layout.setSpacing(4)

        bar = QHBoxLayout()
        self.title = QLabel("构建与调试")
        self.title.setObjectName("h1")
        bar.addWidget(self.title)
        bar.addSpacing(10)
        self.state = QLabel("未构建")
        self.state.setObjectName("badge")
        bar.addWidget(self.state)
        bar.addStretch(1)
        self.engine = QLabel("")
        self.engine.setObjectName("dim")
        bar.addWidget(self.engine)
        layout.addLayout(bar)

        bar.addSpacing(4)
        self.tabs = QTabWidget()
        self.log = BuildLogView()
        self.errors = ErrorTable()
        self.errors.open_issue.connect(self.open_issue.emit)
        self.terminal = Terminal()
        self.console = BuildLogView()
        self.tabs.addTab(self.log, "Build Log")
        self.tabs.addTab(self.errors, "Errors")
        self.tabs.addTab(self.terminal, "Terminal")
        self.tabs.addTab(self.console, "Console")
        layout.addWidget(self.tabs, 1)

    def set_state(self, text: str, kind: str = "idle"):
        self.state.setText(text)
        self.state.setObjectName({"ok": "badgeGreen", "busy": "badge", "err": "badgeRed"}.get(kind, "badge"))
        self.state.style().unpolish(self.state)
        self.state.style().polish(self.state)

    def console_log(self, text: str):
        self.console.append_chunk(text.rstrip() + "\n")

    def show_log(self, text: str):
        self.log.set_log(text)
        self.tabs.setCurrentWidget(self.log)
