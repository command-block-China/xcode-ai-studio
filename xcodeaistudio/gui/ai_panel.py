"""AI 专用控制面板：任务状态、当前文件、项目分析、错误分析、自动修复、历史、构建记录。"""
from __future__ import annotations

from typing import Any, Dict, List, Optional

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (QGroupBox, QHBoxLayout, QLabel, QListWidget, QListWidgetItem,
                               QPlainTextEdit, QPushButton, QScrollArea, QSizePolicy, QVBoxLayout,
                               QWidget, QGridLayout)

from . import theme


class AIPanel(QWidget):
    analyze_requested = Signal()
    fix_requested = Signal()
    rollback_requested = Signal(str)
    build_requested = Signal()
    open_issue = Signal(str, int)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setMinimumWidth(300)
        self.setMaximumWidth(380)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(8, 6, 8, 6)
        outer.setSpacing(8)
        head = QLabel("AI 控制面板")
        head.setObjectName("h1")
        outer.addWidget(head)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QScrollArea.NoFrame)
        inner = QWidget()
        col = QVBoxLayout(inner)
        col.setContentsMargins(0, 0, 0, 0)
        col.setSpacing(8)

        # 任务状态
        g1 = QGroupBox("任务状态")
        v1 = QVBoxLayout(g1)
        self.status = QLabel("空闲")
        self.status.setObjectName("badgeGreen")
        self.status.setAlignment(Qt.AlignCenter)
        self.status.setMinimumHeight(24)
        v1.addWidget(self.status)
        self.task_detail = QLabel("等待指令")
        self.task_detail.setObjectName("dim")
        self.task_detail.setWordWrap(True)
        v1.addWidget(self.task_detail)
        col.addWidget(g1)

        # 当前文件
        g2 = QGroupBox("当前文件")
        v2 = QVBoxLayout(g2)
        self.current_file = QLabel("—")
        self.current_file.setWordWrap(True)
        self.current_file.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self.current_file.setStyleSheet(f"color: {theme.C['cyan']};")
        v2.addWidget(self.current_file)
        self.current_stat = QLabel("0 行 · 未修改")
        self.current_stat.setObjectName("dim")
        v2.addWidget(self.current_stat)
        col.addWidget(g2)

        # 项目分析
        g3 = QGroupBox("项目分析")
        grid = QVBoxLayout(g3)
        grid.setSpacing(3)
        self.kv: Dict[str, QLabel] = {}
        rows = [("files", "文件"), ("swift", "Swift 文件"), ("assets", "资源"),
                ("errors", "错误"), ("warnings", "警告"), ("rev", "当前版本")]
        for key, label in rows:
            row = QHBoxLayout()
            row.setSpacing(6)
            l = QLabel(label)
            l.setObjectName("dim")
            l.setMinimumWidth(66)
            val = QLabel("—")
            val.setStyleSheet("font-weight: 600;")
            val.setTextInteractionFlags(Qt.TextSelectableByMouse)
            row.addWidget(l)
            row.addWidget(val, 1)
            grid.addLayout(row)
            self.kv[key] = val
        col.addWidget(g3)

        # 错误分析
        g4 = QGroupBox("错误分析")
        v4 = QVBoxLayout(g4)
        self.issue_list = QListWidget()
        self.issue_list.setMaximumHeight(118)
        self.issue_list.itemDoubleClicked.connect(self._on_issue_click)
        v4.addWidget(self.issue_list)
        self.issue_summary = QLabel("尚未检查")
        self.issue_summary.setObjectName("dim")
        v4.addWidget(self.issue_summary)
        col.addWidget(g4)

        # 操作按钮
        g5 = QGroupBox("AI 操作")
        v5 = QVBoxLayout(g5)
        self.btn_analyze = QPushButton("分析项目")
        self.btn_analyze.clicked.connect(self.analyze_requested.emit)
        self.btn_fix = QPushButton("自动修复")
        self.btn_fix.setObjectName("primary")
        self.btn_fix.clicked.connect(self.fix_requested.emit)
        self.btn_build = QPushButton("构建项目")
        self.btn_build.clicked.connect(self.build_requested.emit)
        for b in (self.btn_analyze, self.btn_fix, self.btn_build):
            v5.addWidget(b)
        col.addWidget(g5)

        # 修改历史
        g6 = QGroupBox("文件修改历史")
        v6 = QVBoxLayout(g6)
        self.history_list = QListWidget()
        self.history_list.setMaximumHeight(104)
        self.history_list.itemDoubleClicked.connect(self._on_history_click)
        v6.addWidget(self.history_list)
        hint = QLabel("双击任意版本 → 回滚")
        hint.setObjectName("dim")
        v6.addWidget(hint)
        col.addWidget(g6)

        # 构建记录
        g7 = QGroupBox("构建记录")
        v7 = QVBoxLayout(g7)
        self.build_list = QListWidget()
        self.build_list.setMaximumHeight(92)
        v7.addWidget(self.build_list)
        col.addWidget(g7)

        col.addStretch(1)
        scroll.setWidget(inner)
        outer.addWidget(scroll, 1)

    # ------------------------------------------------------------ 更新
    def set_status(self, text: str, kind: str = "idle", detail: str = ""):
        self.status.setText(text)
        self.status.setObjectName({"ok": "badgeGreen", "busy": "badge", "err": "badgeRed"}.get(kind, "badgeGreen"))
        self.status.style().unpolish(self.status)
        self.status.style().polish(self.status)
        if detail:
            self.task_detail.setText(detail)

    def set_current_file(self, path: str, lines: int = 0, modified: bool = False):
        self.current_file.setText(path or "—")
        self.current_stat.setText(f"{lines} 行 · {'已修改（待自动保存）' if modified else '已保存'}")

    def update_analysis(self, info: Dict[str, Any], check: Optional[Dict[str, Any]] = None):
        self.kv["files"].setText(str(info.get("files", "—")))
        self.kv["swift"].setText(str(len(info.get("swift_files", [])) or "—"))
        self.kv["assets"].setText(str(len(info.get("assets", [])) or "—"))
        rev = (info.get("history_rev") or "—")
        self.kv["rev"].setText(rev[:8] if isinstance(rev, str) and len(rev) > 8 else str(rev))
        if check:
            self.apply_issues(check.get("issues", []), check.get("error_count", 0),
                              check.get("warning_count", 0), check.get("engine", ""))

    def apply_issues(self, issues: List[Dict], errors: int, warnings: int, engine: str = ""):
        self.kv["errors"].setText(str(errors))
        self.kv["warnings"].setText(str(warnings))
        self.kv["errors"].setStyleSheet(f"font-weight:600; color:{theme.C['red'] if errors else theme.C['green']};")
        self.kv["warnings"].setStyleSheet(f"font-weight:600; color:{theme.C['yellow'] if warnings else theme.C['dim']};")
        self.issue_list.clear()
        for it in issues[:60]:
            text = f"{'✕' if it['severity'] == 'error' else '!'} {it['file'].split('/')[-1]}:{it['line']}  {it['message'][:60]}"
            item = QListWidgetItem(text)
            item.setData(Qt.UserRole, it)
            if it["severity"] == "error":
                item.setForeground(Qt.GlobalColor.white)
            self.issue_list.addItem(item)
        short = engine.split("+")[0].strip() if engine else ""
        self.issue_summary.setText(f"{errors} 错误 / {warnings} 警告" + (f" · {short}" if short else ""))

    def set_history(self, entries: List[Dict]):
        self.history_list.clear()
        for e in entries:
            item = QListWidgetItem(f"{e.get('short', '')}  {e.get('message', '')[:38]}")
            item.setData(Qt.UserRole, e.get("rev"))
            item.setToolTip(f"{e.get('date')}  {e.get('message')}")
            self.history_list.addItem(item)

    def set_builds(self, builds: List[Dict]):
        self.build_list.clear()
        for b in builds:
            icon = {"succeeded": "✓", "failed": "✕", "blocked": "⊘"}.get(b.get("status", ""), "·")
            item = QListWidgetItem(f"{icon} #{b.get('id')} {b.get('mode')} — {b.get('status')}")
            item.setToolTip(str(b.get("detail", ""))[:400])
            self.build_list.addItem(item)

    def _on_issue_click(self, item: QListWidgetItem):
        data = item.data(Qt.UserRole) or {}
        self.open_issue.emit(data.get("file", ""), int(data.get("line", 1)))

    def _on_history_click(self, item: QListWidgetItem):
        rev = item.data(Qt.UserRole)
        if rev:
            self.rollback_requested.emit(rev)
