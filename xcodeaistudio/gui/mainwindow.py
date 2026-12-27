"""Xcode AI Studio 主窗口：Xcode 式三栏布局 + 构建面板 + AI 控制面板。"""
from __future__ import annotations

import json
import os
import sys
import time
from pathlib import Path
from typing import Any, Dict, List, Optional

from PySide6.QtCore import QObject, QSize, Qt, QThread, QTimer, Signal
from PySide6.QtGui import QAction, QColor, QIcon, QKeySequence, QPixmap, QTextCursor
from PySide6.QtWidgets import (QApplication, QComboBox, QDialog, QFileDialog, QHBoxLayout, QLabel,
                               QLineEdit, QListWidget, QListWidgetItem, QMainWindow, QMessageBox,
                               QPlainTextEdit, QPushButton, QSplitter, QStatusBar, QTabWidget,
                               QToolBar, QVBoxLayout, QWidget, QInputDialog, QCheckBox)

from . import theme
from .ai_panel import AIPanel
from .build_panel import BuildPanel
from .editor import EditorTabs
from .export_dialog import ExportDialog
from .navigator import Navigator
from ..core.api import IDE


# ---------------------------------------------------------------- 后台任务


class Worker(QObject):
    finished = Signal(object)
    progress = Signal(str)

    def __init__(self, fn, *args, **kwargs):
        super().__init__()
        self.fn, self.args, self.kwargs = fn, args, kwargs

    def run(self):
        try:
            result = self.fn(*self.args, **self.kwargs)
            self.finished.emit(result)
        except Exception as exc:  # 后台异常也要回到 UI，不能静默
            self.finished.emit({"ok": False, "error": {"code": "WORKER_CRASH",
                                                       "message": f"{type(exc).__name__}: {exc}"}})


class SearchDialog(QDialog):
    def __init__(self, ide: IDE, on_open, parent=None):
        super().__init__(parent)
        self.ide = ide
        self.on_open = on_open
        self.setWindowTitle("跨文件搜索")
        self.resize(720, 460)
        v = QVBoxLayout(self)
        row = QHBoxLayout()
        self.edit = QLineEdit()
        self.edit.setPlaceholderText("搜索关键字（支持正则）")
        self.regex = QCheckBox("正则")
        btn = QPushButton("搜索")
        btn.setObjectName("primary")
        row.addWidget(self.edit, 1)
        row.addWidget(self.regex)
        row.addWidget(btn)
        v.addLayout(row)
        self.results = QListWidget()
        v.addWidget(self.results, 1)
        self.info = QLabel("")
        self.info.setObjectName("dim")
        v.addWidget(self.info)
        btn.clicked.connect(self.search)
        self.edit.returnPressed.connect(self.search)
        self.results.itemDoubleClicked.connect(self._open)

    def search(self):
        q = self.edit.text().strip()
        if not q:
            return
        r = self.ide.search_project(q, regex=self.regex.isChecked())
        self.results.clear()
        data = r.data or {}
        for hit in data.get("results", []):
            item = QListWidgetItem(f"{hit['file']}:{hit['line']}   {hit['text'][:120]}")
            item.setData(Qt.UserRole, hit)
            self.results.addItem(item)
        self.info.setText(f"{data.get('count', 0)} 个结果" + ("（已截断）" if data.get("truncated") else ""))

    def _open(self, item: QListWidgetItem):
        hit = item.data(Qt.UserRole)
        if hit:
            self.on_open(hit["file"], hit["line"])
            self.accept()


# ---------------------------------------------------------------- 主窗口


class MainWindow(QMainWindow):
    def __init__(self, project_path: Optional[str] = None):
        super().__init__()
        self.setWindowTitle("Xcode AI Studio")
        self.resize(1500, 940)
        self.ide = IDE(actor="gui")
        self.project_path: Optional[str] = None
        self._thread: Optional[QThread] = None
        self._worker: Optional[Worker] = None
        self._last_result: Optional[Dict[str, Any]] = None
        self._build_status = "未构建"

        self._build_ui()
        self._build_menu()
        self._build_toolbar()
        self._wire()

        self._start_timer = QTimer(self)
        self._start_timer.setSingleShot(True)
        self._start_timer.timeout.connect(lambda: self._open_initial(project_path))
        self._start_timer.start(50)

    # ------------------------------------------------------------ UI
    def _build_ui(self):
        central = QWidget()
        v = QVBoxLayout(central)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(0)

        self.vsplit = QSplitter(Qt.Vertical)
        self.hsplit = QSplitter(Qt.Horizontal)

        self.navigator = Navigator(lambda: self.ide)
        self.navigator.setMinimumWidth(230)
        self.navigator.setMaximumWidth(420)

        self.editors = EditorTabs(on_save=self._on_autosave)
        welcome = QLabel("Xcode AI Studio\n\n从左侧导航器打开文件，或按 ⌘/Ctrl+N 新建项目\n"
                         "AI 可以直接调用 ide.* 接口操作本项目")
        welcome.setAlignment(Qt.AlignCenter)
        welcome.setStyleSheet(f"color: {theme.C['dim']}; font-size: 15px;")
        idx = self.editors.addTab(welcome, "欢迎")
        from PySide6.QtWidgets import QTabBar
        self.editors.tabBar().setTabButton(idx, QTabBar.RightSide, None)

        self.ai = AIPanel()
        self.hsplit.addWidget(self.navigator)
        self.hsplit.addWidget(self.editors)
        self.hsplit.addWidget(self.ai)
        self.hsplit.setSizes([280, 900, 320])
        self.hsplit.setStretchFactor(1, 1)

        self.build_panel = BuildPanel()
        self.build_panel.setMinimumHeight(240)
        self.vsplit.addWidget(self.hsplit)
        self.vsplit.addWidget(self.build_panel)
        self.vsplit.setSizes([620, 320])
        self.vsplit.setStretchFactor(0, 1)
        v.addWidget(self.vsplit)
        self.setCentralWidget(central)

        sb = QStatusBar()
        self.setStatusBar(sb)
        self.lbl_project = QLabel("未打开项目")
        self.lbl_cursor = QLabel("行 1，列 1")
        self.lbl_swift = QLabel("swift: 检测中…")
        self.lbl_node = QLabel("节点: —")
        self.lbl_build = QLabel("构建: 未构建")
        for w in (self.lbl_project, self.lbl_cursor, self.lbl_swift, self.lbl_node, self.lbl_build):
            sb.addWidget(w)
            sb.addWidget(QLabel("  "))
        self.brand = QLabel("Xcode AI Studio 1.0")
        self.brand.setObjectName("dim")
        sb.addPermanentWidget(self.brand)

    def _build_toolbar(self):
        tb = QToolBar("主工具栏")
        tb.setIconSize(QSize(18, 18))
        tb.setMovable(False)
        self.addToolBar(tb)

        self.scheme_combo = QComboBox()
        self.scheme_combo.setMinimumWidth(160)
        self.scheme_combo.setToolTip("Scheme / Target")
        tb.addWidget(QLabel(" 方案  "))
        tb.addWidget(self.scheme_combo)

        self.device_combo = QComboBox()
        self.device_combo.addItems(["Any iOS Device (arm64)", "iPhone 15", "iPad Pro 13-inch"])
        self.device_combo.setMinimumWidth(180)
        tb.addWidget(QLabel("  设备  "))
        tb.addWidget(self.device_combo)

        tb.addSeparator()
        self.act_build = QAction("▶ 构建", self)
        self.act_build.setShortcut("Ctrl+B")
        self.act_clean = QAction("⌫ 清理", self)
        self.act_run = QAction("⏵ 运行", self)
        self.act_debug = QAction("⛯ 调试", self)
        for a in (self.act_build, self.act_clean, self.act_run, self.act_debug):
            tb.addAction(a)
        tb.addSeparator()
        self.act_export = QAction("⬆ 导出 IPA", self)
        tb.addAction(self.act_export)
        tb.addSeparator()
        self.act_check = QAction("✓ 检查", self)
        self.act_fix = QAction("✧ 自动修复", self)
        tb.addAction(self.act_check)
        tb.addAction(self.act_fix)
        spacer = QWidget()
        spacer.setSizePolicy(spacer.sizePolicy().horizontalPolicy(), spacer.sizePolicy().verticalPolicy())
        tb.addWidget(spacer)
        self.lbl_brand = QLabel("  Xcode AI Studio  ")
        self.lbl_brand.setStyleSheet(f"color:{theme.C['accent']}; font-weight:700;")
        tb.addWidget(self.lbl_brand)

    def _build_menu(self):
        mb = self.menuBar()
        m_file = mb.addMenu("文件")
        a_new = QAction("新建项目…", self); a_new.setShortcut(QKeySequence.New)
        a_new.triggered.connect(self.new_project_dialog)
        a_open = QAction("打开项目…", self); a_open.setShortcut(QKeySequence.Open)
        a_open.triggered.connect(self.open_project_dialog)
        a_newfile = QAction("新建文件", self); a_newfile.setShortcut("Ctrl+N")
        a_newfile.triggered.connect(lambda: self._new_file_in_current_dir())
        a_save = QAction("保存全部", self); a_save.setShortcut(QKeySequence.Save)
        a_save.triggered.connect(self._save_all)
        a_quit = QAction("退出", self); a_quit.setShortcut("Ctrl+Q")
        a_quit.triggered.connect(self.close)
        for a in (a_new, a_open, a_newfile, a_save):
            m_file.addAction(a)
        m_file.addSeparator()
        m_file.addAction(a_quit)

        m_edit = mb.addMenu("编辑")
        a_find = QAction("跨文件搜索…", self); a_find.setShortcut("Ctrl+Shift+F")
        a_find.triggered.connect(self.open_search)
        a_fold = QAction("折叠全部", self)
        a_fold.triggered.connect(lambda: self._fold_all(True))
        a_unfold = QAction("展开全部", self)
        a_unfold.triggered.connect(lambda: self._fold_all(False))
        for a in (a_find, a_fold, a_unfold):
            m_edit.addAction(a)

        m_build = mb.addMenu("构建")
        a_b = QAction("Build", self); a_b.triggered.connect(lambda: self.start_build("validate"))
        a_c = QAction("Clean", self); a_c.triggered.connect(self.clean_build)
        a_r = QAction("Run", self); a_r.triggered.connect(self.run_app)
        a_d = QAction("Debug", self); a_d.triggered.connect(self.debug_app)
        a_log = QAction("打开最近构建日志", self); a_log.triggered.connect(self.show_last_log)
        for a in (a_b, a_c, a_r, a_d, a_log):
            m_build.addAction(a)

        m_ai = mb.addMenu("AI")
        a_an = QAction("分析项目", self); a_an.triggered.connect(self.analyze)
        a_fx = QAction("自动修复错误", self); a_fx.triggered.connect(self.auto_fix)
        a_exp = QAction("导出 IPA…", self); a_exp.triggered.connect(self.export_dialog)
        a_hist = QAction("版本历史 / 回滚…", self); a_hist.triggered.connect(self.show_history_dialog)
        a_node = QAction("构建节点设置…", self); a_node.triggered.connect(self.node_dialog)
        for a in (a_an, a_fx, a_exp, a_hist, a_node):
            m_ai.addAction(a)

        m_help = mb.addMenu("帮助")
        a_about = QAction("关于 Xcode AI Studio", self); a_about.triggered.connect(self.about)
        a_api = QAction("AI 接口说明", self); a_api.triggered.connect(self.show_api_help)
        m_help.addAction(a_about)
        m_help.addAction(a_api)

    def _wire(self):
        self.navigator.file_activated.connect(self.open_file)
        self.navigator.request_new_file.connect(self.create_file_at)
        self.navigator.request_new_folder.connect(self.create_folder_at)
        self.navigator.request_rename.connect(self.rename_path)
        self.navigator.request_delete.connect(self.delete_path)
        self.navigator.status_message.connect(self.statusBar().showMessage)
        self.editors.current_file_changed.connect(self._on_current_file)
        self.editors.cursor_changed.connect(lambda l, c: self.lbl_cursor.setText(f"行 {l}，列 {c}"))
        self.ai.analyze_requested.connect(self.analyze)
        self.ai.fix_requested.connect(self.auto_fix)
        self.ai.build_requested.connect(lambda: self.start_build("validate"))
        self.ai.rollback_requested.connect(self.rollback_to)
        self.ai.open_issue.connect(self.open_file_at)
        self.build_panel.open_issue.connect(self.open_file_at)
        self.act_build.triggered.connect(lambda: self.start_build("validate"))
        self.act_clean.triggered.connect(self.clean_build)
        self.act_run.triggered.connect(self.run_app)
        self.act_debug.triggered.connect(self.debug_app)
        self.act_export.triggered.connect(self.export_dialog)
        self.act_check.triggered.connect(self.analyze)
        self.act_fix.triggered.connect(self.auto_fix)

    # ------------------------------------------------------------ 项目打开
    def _open_initial(self, path: Optional[str]):
        if path and Path(path).exists():
            self.open_project(path)
            return
        cfg = Path.home() / ".xcode-ai-studio" / "last_project.txt"
        if cfg.exists():
            last = cfg.read_text().strip()
            if last and (Path(last) / "project.xas.json").exists():
                self.open_project(last)
                return
        self.ai.set_status("等待项目", "idle", "用「文件 → 新建项目」或 Ctrl+N 创建一个 iOS 工程")
        self.brand.setText("Xcode AI Studio 1.0 · 未打开项目")

    def open_project(self, path: str):
        r = self.ide.open(path)
        self.build_panel.console_log(json.dumps({"op": "ide.open_project", "ok": r.ok,
                                                 "data": r.data if r.ok else r.error}, ensure_ascii=False))
        if not r.ok:
            QMessageBox.warning(self, "打开失败", (r.error or {}).get("message", ""))
            return
        self.project_path = str(path)
        p = self.ide.p
        self.setWindowTitle(f"{p.name} — Xcode AI Studio")
        self.lbl_project.setText(f"{p.target} · {p.bundle_id}")
        self.scheme_combo.clear()
        self.scheme_combo.addItem(f"{p.target} ▸ {p.target}")
        self.build_panel.terminal.set_cwd(str(p.root))
        (Path.home() / ".xcode-ai-studio").mkdir(parents=True, exist_ok=True)
        (Path.home() / ".xcode-ai-studio" / "last_project.txt").write_text(str(p.root))
        self.refresh_all()
        self.statusBar().showMessage(f"已打开 {p.root}", 5000)
        QTimer.singleShot(120, self.analyze)

    def refresh_all(self):
        if self.ide.p is None:
            return
        self.navigator.refresh()
        info = self.ide.project_info().data or {}
        self.ai.update_analysis(info)
        self.ai.set_history((self.ide.history_log(30).data or {}).get("entries", []))
        self.ai.set_builds((self.ide.list_builds(10).data or {}).get("builds", []))
        tc = info.get("swift_toolchain") or {}
        self.lbl_swift.setText(f"swift: {tc.get('version', '不可用')[:34] if tc.get('available') else '未安装'}")
        st = info.get("node") or {}
        mac = (st.get("mac_node") or {}).get("configured")
        gha = (st.get("github_actions") or {}).get("configured")
        self.lbl_node.setText("节点: " + ("macOS ✓" if mac else ("GitHub Actions ✓" if gha else "未配置")))
        self.lbl_node.setStyleSheet(f"color:{theme.C['green'] if (mac or gha) else theme.C['yellow']};")

    # ------------------------------------------------------------ 文件操作
    def open_file(self, path: str, line: int = 1):
        if self.ide.p is None:
            self.statusBar().showMessage("尚未打开项目", 3000)
            return
        r = self.ide.read_file(path)
        if not r.ok:
            self.statusBar().showMessage((r.error or {}).get("message", "无法读取文件"), 4000)
            return
        data = r.data or {}
        if data.get("binary"):
            self.statusBar().showMessage(f"{path} 是二进制文件（{data.get('size')} 字节），不在编辑器打开", 4000)
            return
        self.editors.open_file(path, data.get("content", ""), line)
        self._on_current_file(path)

    def open_file_at(self, path: str, line: int):
        self.open_file(path, line or 1)

    def _on_current_file(self, path: str):
        ed = self.editors.current_editor()
        if ed:
            self.ai.set_current_file(path, ed.blockCount(), self.editors.modified.get(path, False))

    def _on_autosave(self, path: str, content: str):
        r = self.ide.create_file(path, content, overwrite=True)
        if r.ok:
            self.statusBar().showMessage(f"已自动保存 {path}", 1500)
            self.ai.set_history((self.ide.history_log(30).data or {}).get("entries", []))
            self.navigator.refresh()
        else:
            self.statusBar().showMessage(f"保存失败: {(r.error or {}).get('message', '')}", 5000)

    def _save_all(self):
        self.editors.save_now()
        self.statusBar().showMessage("已保存全部编辑中的文件", 2000)

    def _new_file_in_current_dir(self):
        if self.ide.p is None:
            QMessageBox.information(self, "提示", "先打开或新建一个项目")
            return
        self.create_file_at(self.ide.p.rel(self.ide.p.source_dir) + "/NewFile.swift")

    def create_file_at(self, path: str):
        if self.ide.p is None:
            return
        name, ok = QInputDialog.getText(self, "新建文件", "文件路径（相对项目根）:", text=path)
        if not ok or not name.strip():
            return
        name = name.replace("\\", "/")
        content = self._default_content(name)
        r = self.ide.create_file(name, content)
        if not r.ok:
            QMessageBox.warning(self, "创建失败", (r.error or {}).get("message", ""))
            return
        if Path(name).suffix == ".swift":
            self.ide.builder and self.ide.builder.prepare.__self__  # noqa: keep simple
        self.navigator.refresh()
        self.open_file(name)

    @staticmethod
    def _default_content(name: str) -> str:
        stem = Path(name).stem
        suffix = Path(name).suffix.lower()
        if suffix == ".swift":
            return f"""import SwiftUI

struct {stem}: View {{
    var body: some View {{
        VStack(spacing: 12) {{
            Text("{stem}")
                .font(.title2.bold())
        }}
        .padding()
    }}
}}

#Preview {{
    {stem}()
}}
"""
        if suffix == ".plist":
            return """<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict/>
</plist>
"""
        if suffix == ".json":
            return "{\n}\n"
        return ""

    def create_folder_at(self, path: str):
        name, ok = QInputDialog.getText(self, "新建文件夹", "文件夹路径（相对项目根）:", text=path)
        if not ok or not name.strip():
            return
        r = self.ide.create_folder(name.strip())
        if not r.ok:
            QMessageBox.warning(self, "创建失败", (r.error or {}).get("message", ""))
            return
        self.navigator.refresh()

    def rename_path(self, path: str):
        new, ok = QInputDialog.getText(self, "重命名", "新名称:", text=Path(path).name)
        if not ok or not new.strip():
            return
        r = self.ide.rename(path, new.strip())
        if not r.ok:
            QMessageBox.warning(self, "重命名失败", (r.error or {}).get("message", ""))
            return
        self.navigator.refresh()

    def delete_path(self, path: str):
        ans = QMessageBox.question(self, "确认删除", f"把 {path} 移入回收站？\n（可在 .xas/trash 中恢复）")
        if ans != QMessageBox.Yes:
            return
        r = self.ide.delete_file(path, confirm=True)
        if not r.ok:
            QMessageBox.warning(self, "删除失败", (r.error or {}).get("message", ""))
            return
        self.navigator.refresh()
        self.statusBar().showMessage(f"已移入回收站: {r.data.get('trash_path')}", 4000)

    # ------------------------------------------------------------ 检查/修复
    def analyze(self):
        if self.ide.p is None:
            return
        self.ai.set_status("分析中…", "busy", "静态检查 + 工程结构校验")
        self._run_worker(self._analyze_task, self._on_analyzed)

    def _analyze_task(self) -> Dict[str, Any]:
        check = self.ide.check_project(deep=True).to_dict()
        info = self.ide.project_info().to_dict()
        return {"check": check, "info": info}

    def _on_analyzed(self, result: Dict[str, Any]):
        check = (result.get("check") or {}).get("data") or {}
        info = (result.get("info") or {}).get("data") or {}
        issues = check.get("issues", [])
        self.ai.update_analysis(info, check)
        self.editors.apply_issues(issues)
        self.build_panel.errors.set_issues(issues)
        errors = check.get("error_count", 0)
        warnings = check.get("warning_count", 0)
        self.ai.set_status("检查完成" if not errors else f"{errors} 个错误", "ok" if not errors else "err",
                           f"{warnings} 个警告 · {check.get('engine', '')}")
        # 不要覆盖构建面板上更有信息量的构建结论
        if self.build_panel.state.text() not in ("本地校验通过", "构建成功", "被阻塞", "构建失败", "构建中…"):
            self.build_panel.set_state("检查完成", "ok" if not errors else "err")
        self.build_panel.console_log(json.dumps({"op": "ide.check_project", "errors": errors,
                                                 "warnings": warnings}, ensure_ascii=False))
        if errors:
            self.build_panel.tabs.setCurrentWidget(self.build_panel.errors)
        self.statusBar().showMessage(f"检查完成：{errors} 错误 / {warnings} 警告", 4000)

    def auto_fix(self):
        if self.ide.p is None:
            return
        r = self.ide.fix_errors(apply=True)
        data = r.data or {}
        self.build_panel.console_log(json.dumps({"op": "ide.fix_errors",
                                                 "before": data.get("before"),
                                                 "after": data.get("after")}, ensure_ascii=False))
        for f in data.get("fixed", []):
            self.build_panel.console_log(f"  修复 {f['file']}: {'; '.join(f['changes'])}")
        self.analyze()
        self.refresh_all()
        self._reload_open_files()
        self.ai.set_status("自动修复完成" if r.ok else "部分修复", "ok" if r.ok else "err",
                           f"{data.get('before', 0)} → {data.get('after', 0)} 个错误")

    def _reload_open_files(self):
        for path, ed in list(self.editors.editors.items()):
            r = self.ide.read_file(path)
            if r.ok and r.data.get("content") is not None:
                if ed.toPlainText() != r.data["content"]:
                    ed.set_text_silent(r.data["content"])

    def _fold_all(self, collapse: bool):
        ed = self.editors.current_editor()
        if ed:
            ed.fold_all(collapse)

    # ------------------------------------------------------------ 构建
    def start_build(self, mode: str = "validate", signing: Optional[Dict[str, Any]] = None):
        if self.ide.p is None:
            QMessageBox.information(self, "提示", "先打开或新建一个项目")
            return
        if self._thread and self._thread.isRunning():
            QMessageBox.information(self, "提示", "已有构建任务在运行")
            return
        self.build_panel.set_state("构建中…", "busy")
        self.ai.set_status("构建中…", "busy", f"mode={mode}")
        self.build_panel.tabs.setCurrentWidget(self.build_panel.log)
        self.build_panel.show_log("")
        self._run_worker(lambda: self.ide.build_project(mode=mode, signing=signing).to_dict(),
                         self._on_build_done)

    def _on_build_done(self, result: Dict[str, Any]):
        self._last_result = result
        data = result.get("data") or {}
        status = data.get("status", "failed")
        log_path = data.get("log_path")
        if log_path and Path(log_path).exists():
            self.build_panel.show_log(Path(log_path).read_text(encoding="utf-8", errors="replace"))
        self.build_panel.console_log(json.dumps({"op": "ide.build_project", "status": status,
                                                 "ok": result.get("ok"),
                                                 "blocked": result.get("blocked"),
                                                 "ipa": data.get("ipa")}, ensure_ascii=False))
        stages = data.get("stages", [])
        if stages and stages[0].get("checks"):
            rows = stages[0]["checks"]
            hard = [r for r in rows if r.get("severity") != "warning"]
            self.build_panel.set_state("校验通过" if all(r["ok"] for r in hard) else "校验失败",
                                       "ok" if all(r["ok"] for r in hard) else "err")
        if status == "validated":
            self.build_panel.set_state("本地校验通过", "ok")
            self.ai.set_status("校验通过", "ok", "工程可交付 macOS 节点构建")
            self.analyze()
        elif status == "succeeded":
            self.build_panel.set_state("构建成功", "ok")
            self.ai.set_status("构建成功", "ok", f"IPA: {data.get('ipa')}")
            QMessageBox.information(self, "构建成功", f"产物：\n{data.get('ipa')}")
        elif status == "blocked":
            self.build_panel.set_state("被阻塞", "err")
            self.ai.set_status("无法完成官方构建", "err",
                               "缺少 macOS 节点：Ubuntu 无 iOS SDK / xcodebuild")
            self.build_panel.console_log("BLOCKED: " + str(result.get("blocked_reason")))
            QMessageBox.warning(self, "无法完成官方 iOS 构建",
                                (result.get("blocked_reason") or "")[:1200])
        else:
            self.build_panel.set_state("构建失败", "err")
            self.ai.set_status("构建失败", "err", (result.get("error") or {}).get("message", ""))
            if data.get("reason"):
                self.build_panel.console_log("ERROR: " + str(data["reason"]))
        self.lbl_build.setText(f"构建: {status}")
        self.refresh_all()

    def clean_build(self):
        if self.ide.p is None:
            return
        import shutil
        d = self.ide.p.build_dir
        if d.exists():
            shutil.rmtree(d, ignore_errors=True)
        self.build_panel.show_log("[xas] 已清理 .xas/build 目录（产物与日志已删除）\n")
        self.build_panel.set_state("已清理", "idle")
        self.statusBar().showMessage("已清理构建产物", 3000)

    def run_app(self):
        self.build_panel.console_log(
            "Run：iOS App 只能运行在模拟器/真机上。Ubuntu 没有 Simulator，"
            "请在 macOS 节点用 Xcode 打开本工程运行；本机可先做 validate 构建。")
        self.start_build("validate")

    def debug_app(self):
        self.build_panel.console_log(
            "Debug：LLDB 调试需要 macOS + Simulator。本机已提供 Terminal / Build Log / Error List，"
            "可先用「检查 + 自动修复」定位问题。")
        self.analyze()

    def show_last_log(self):
        if self.ide.p is None:
            return
        r = self.ide.get_build_log()
        if r.ok:
            self.build_panel.show_log(r.data.get("log", ""))

    # ------------------------------------------------------------ 导出
    def export_dialog(self):
        if self.ide.p is None:
            QMessageBox.information(self, "提示", "先打开或新建一个项目")
            return
        dlg = ExportDialog(self.ide, self)
        dlg.run_requested.connect(lambda payload: self._export_run(dlg, payload))
        dlg.exec()

    def _export_run(self, dlg: ExportDialog, payload: Dict[str, Any]):
        cert = payload.get("cert")
        profile = payload.get("profile")
        if cert and profile:
            self.build_panel.console_log(f"签名构建：cert={cert} profile={profile} method={payload.get('method')}")
            self.start_build("device", signing=None)
            self._run_worker(lambda: self.ide.sign_app(cert, profile, payload.get("method", "ad-hoc")).to_dict(),
                             lambda res: self._on_export_done(dlg, res))
        else:
            self.start_build("device")

    def _on_export_done(self, dlg: ExportDialog, result: Dict[str, Any]):
        data = result.get("data") or {}
        if result.get("ok"):
            ipa = ((data.get("build") or {}).get("ipa"))
            dlg.set_result(f"✓ 构建并签名成功：{ipa}")
            r = self.ide.export_ipa()
            dlg.set_result(f"✓ 交付包：{r.data.get('dir')}" if r.ok else
                           f"✗ 导出失败：{r.blocked_reason or (r.error or {}).get('message')}")
        else:
            reason = result.get("blocked_reason") or (result.get("error") or {}).get("message", "")
            dlg.set_result(f"✗ 未完成：{reason}")
        self.refresh_all()

    # ------------------------------------------------------------ 历史/节点
    def show_history_dialog(self):
        if self.ide.p is None:
            return
        entries = (self.ide.history_log(50).data or {}).get("entries", [])
        dlg = QDialog(self)
        dlg.setWindowTitle("版本历史")
        dlg.resize(680, 460)
        v = QVBoxLayout(dlg)
        lst = QListWidget()
        for e in entries:
            item = QListWidgetItem(f"{e['short']}  {e['date']}  {e['message']}")
            item.setData(Qt.UserRole, e["rev"])
            lst.addItem(item)
        v.addWidget(lst)
        row = QHBoxLayout()
        btn = QPushButton("回滚到选中版本")
        btn.setObjectName("primary")
        row.addStretch(1)
        row.addWidget(btn)
        v.addLayout(row)

        def do_rollback():
            item = lst.currentItem()
            if not item:
                return
            rev = item.data(Qt.UserRole)
            r = self.ide.rollback(rev)
            if r.ok:
                QMessageBox.information(dlg, "已回滚", f"已恢复到 {rev[:8]}，并保留回滚前的安全快照")
                self.refresh_all()
                self._reload_open_files()
                dlg.accept()
            else:
                QMessageBox.warning(dlg, "回滚失败", (r.error or {}).get("message", ""))

        btn.clicked.connect(do_rollback)
        dlg.exec()

    def node_dialog(self):
        dlg = QDialog(self)
        dlg.setWindowTitle("构建节点设置")
        dlg.resize(640, 480)
        v = QVBoxLayout(dlg)
        info = QLabel("macOS 节点（SSH）——由远端执行 xcodebuild archive / exportArchive")
        info.setObjectName("h1")
        v.addWidget(info)
        from PySide6.QtWidgets import QFormLayout, QSpinBox
        f = QFormLayout()
        host = QLineEdit(); user = QLineEdit(); port = QSpinBox(); port.setRange(1, 65535); port.setValue(22)
        ident = QLineEdit(); work = QLineEdit("~/xas-build")
        f.addRow("主机 / IP", host); f.addRow("用户名", user); f.addRow("端口", port)
        f.addRow("私钥路径", ident); f.addRow("远端工作目录", work)
        v.addLayout(f)
        info2 = QLabel("GitHub Actions 后端（macos runner 免费额度，需 repo + token）")
        info2.setObjectName("h1")
        v.addWidget(info2)
        f2 = QFormLayout()
        repo = QLineEdit(); token = QLineEdit(); token.setEchoMode(QLineEdit.Password)
        wf = QLineEdit("xas-ios-build.yml"); ref = QLineEdit("main")
        f2.addRow("仓库 owner/repo", repo); f2.addRow("Token", token)
        f2.addRow("Workflow 文件", wf); f2.addRow("分支", ref)
        v.addLayout(f2)
        out = QPlainTextEdit(); out.setReadOnly(True); out.setMaximumHeight(120)
        v.addWidget(out)
        row = QHBoxLayout()
        btn_save = QPushButton("保存配置")
        btn_test = QPushButton("测试连接")
        btn_close = QPushButton("关闭")
        row.addWidget(btn_save); row.addWidget(btn_test); row.addStretch(1); row.addWidget(btn_close)
        v.addLayout(row)

        def save():
            r = self.ide.node_configure(mac_host=host.text().strip(), mac_user=user.text().strip(),
                                        mac_port=port.value(), identity=ident.text().strip(),
                                        workdir=work.text().strip() or "~/xas-build",
                                        gha_repo=repo.text().strip(), gha_token=token.text().strip(),
                                        gha_workflow=wf.text().strip() or "xas-ios-build.yml",
                                        gha_ref=ref.text().strip() or "main")
            out.appendPlainText("✓ 已保存到 ~/.xcode-ai-studio/config.json（0600）" if r.ok else "✗ 保存失败")
            self.refresh_all()

        def test():
            out.appendPlainText("→ 测试 macOS 节点…")
            r = self.ide.node_test("mac")
            out.appendPlainText(json.dumps(r.data, ensure_ascii=False, indent=1)[:1200])

        btn_save.clicked.connect(save)
        btn_test.clicked.connect(test)
        btn_close.clicked.connect(dlg.accept)
        dlg.exec()

    # ------------------------------------------------------------ 其它
    def new_project_dialog(self):
        dlg = QDialog(self)
        dlg.setWindowTitle("新建 iOS 项目")
        dlg.resize(560, 460)
        v = QVBoxLayout(dlg)
        from PySide6.QtWidgets import QFormLayout
        f = QFormLayout()
        name = QLineEdit("AI Studio Test")
        bid = QLineEdit("com.example.aistudiotest")
        dest = QLineEdit(str(Path.cwd() / "AIStudioTest"))
        pick = QPushButton("选择…")
        roww = QHBoxLayout(); roww.addWidget(dest, 1); roww.addWidget(pick)
        tmpl = QComboBox()
        from ..core.project import TEMPLATES
        for key, label in TEMPLATES.items():
            tmpl.addItem(f"{label}  ({key})", key)
        family = QComboBox(); family.addItems(["iPhone + iPad", "iPhone", "iPad"])
        ios = QComboBox(); ios.addItems(["16.0", "17.0", "18.0"])
        version = QLineEdit("1.0.0")
        build = QLineEdit("1")
        f.addRow("应用名称", name)
        f.addRow("Bundle Identifier", bid)
        f.addRow("项目位置", roww)
        f.addRow("模板", tmpl)
        f.addRow("设备", family)
        f.addRow("最低 iOS", ios)
        f.addRow("版本", version)
        f.addRow("Build", build)
        v.addLayout(f)
        out = QLabel("")
        out.setWordWrap(True)
        v.addWidget(out)
        row = QHBoxLayout()
        okbtn = QPushButton("创建")
        okbtn.setObjectName("primary")
        cancel = QPushButton("取消")
        row.addStretch(1); row.addWidget(okbtn); row.addWidget(cancel)
        v.addLayout(row)

        def choose():
            d = QFileDialog.getExistingDirectory(dlg, "选择项目位置", str(Path.cwd()))
            if d:
                dest.setText(str(Path(d) / name.text().replace(" ", "")))

        def create():
            fam = {"iPhone + iPad": "1,2", "iPhone": "1", "iPad": "2"}[family.currentText()]
            r = self.ide.create_project(name.text().strip(), dest.text().strip(),
                                        bundle_id=bid.text().strip(), template=tmpl.currentData(),
                                        deployment_target=ios.currentText(), device_family=fam,
                                        version=version.text().strip(), build_number=build.text().strip())
            if not r.ok:
                out.setText("✗ " + (r.error or {}).get("message", ""))
                return
            out.setText("✓ 项目已创建")
            self.open_project(r.data["root"])
            dlg.accept()

        pick.clicked.connect(choose)
        okbtn.clicked.connect(create)
        cancel.clicked.connect(dlg.reject)
        dlg.exec()

    def open_project_dialog(self):
        d = QFileDialog.getExistingDirectory(self, "选择项目目录（含 project.xas.json）", str(Path.cwd()))
        if d:
            self.open_project(d)

    def open_search(self):
        if self.ide.p is None:
            return
        dlg = SearchDialog(self.ide, lambda p, l: self.open_file(p, l), self)
        dlg.exec()

    def rollback_to(self, rev: str):
        ans = QMessageBox.question(self, "回滚", f"回滚到版本 {rev[:8]}？\n当前状态会先自动存为快照。")
        if ans != QMessageBox.Yes:
            return
        r = self.ide.rollback(rev)
        if r.ok:
            self._reload_open_files()
            self.refresh_all()
            self.statusBar().showMessage(f"已回滚到 {rev[:8]}", 4000)
        else:
            QMessageBox.warning(self, "回滚失败", (r.error or {}).get("message", ""))

    def show_api_help(self):
        from ..server import HELP
        dlg = QDialog(self)
        dlg.setWindowTitle("AI 接口（ide.*）")
        dlg.resize(760, 560)
        v = QVBoxLayout(dlg)
        te = QPlainTextEdit()
        te.setReadOnly(True)
        te.setFont(theme.mono_font(12))
        te.setPlainText("\n".join(HELP["operations"]))
        v.addWidget(te)
        dlg.exec()

    def about(self):
        QMessageBox.about(self, "关于", "Xcode AI Studio 1.0\n\n"
                                        "为 AI 打造的 iOS/iPadOS IDE：\n"
                                        "· Ubuntu 原生桌面界面（PySide6）\n"
                                        "· Swift 编辑 / 检查 / 自动修复\n"
                                        "· 工程生成（project.pbxproj / scheme）\n"
                                        "· 结构化 ide.* API + JSON Lines RPC\n"
                                        "· 远程 macOS 构建与 IPA 导出\n\n"
                                        "不会伪造构建结果：缺少 macOS 节点时如实返回 blocked。")

    # ------------------------------------------------------------ 线程
    def _run_worker(self, fn, on_done):
        # 已有任务在跑时不丢弃请求，而是排队等当前线程结束后接着执行
        # （例如 build 完成后自动触发 analyze，此时 build 线程尚未真正退出）
        if self._thread and self._thread.isRunning():
            self._pending_worker = (fn, on_done)
            return
        self._pending_worker = None
        self._thread = QThread(self)
        self._worker = Worker(fn)
        self._worker.moveToThread(self._thread)
        self._thread.started.connect(self._worker.run)
        self._worker.finished.connect(on_done)
        self._worker.finished.connect(self._thread.quit)
        self._thread.finished.connect(self._after_worker)
        self._set_busy(True)
        self._thread.start()

    def _after_worker(self):
        self._set_busy(False)
        pending = getattr(self, "_pending_worker", None)
        self._pending_worker = None
        if pending:
            fn, on_done = pending
            self._run_worker(fn, on_done)

    def _set_busy(self, busy: bool):
        for a in (self.act_build, self.act_run, self.act_debug):
            a.setEnabled(not busy)

    def closeEvent(self, event):
        self.editors.save_now()
        if self.ide.p:
            self.ide.p.save()
        super().closeEvent(event)


def main(argv: Optional[List[str]] = None) -> int:
    argv = list(argv if argv is not None else sys.argv[1:])
    if not (os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY")):
        # 无显示环境（服务器/容器）自动离屏，便于截图与冒烟验证
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    app = QApplication.instance() or QApplication(sys.argv)
    theme.apply(app)
    path = None
    if argv:
        cand = Path(argv[0]).expanduser()
        if (cand / "project.xas.json").exists():
            path = str(cand)
    win = MainWindow(path)
    win.show()
    return app.exec()
