"""项目导航器：文件树、文件夹管理、新建/删除/重命名、Assets/Info.plist 视图。"""
from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, List, Optional

from PySide6.QtCore import Qt, Signal, QSize
from PySide6.QtGui import QAction, QColor, QFont, QIcon, QPainter, QPixmap
from PySide6.QtWidgets import (QAbstractItemView, QHBoxLayout, QInputDialog, QLabel, QLineEdit,
                               QMenu, QMessageBox, QPushButton, QTreeWidget, QTreeWidgetItem,
                               QVBoxLayout, QWidget, QButtonGroup, QToolButton)

from . import theme

EXT_COLORS = {
    ".swift": theme.C["orange"],
    ".plist": theme.C["purple"],
    ".entitlements": theme.C["purple"],
    ".png": theme.C["cyan"],
    ".jpg": theme.C["cyan"],
    ".json": theme.C["yellow"],
    ".md": theme.C["dim"],
    ".pbxproj": theme.C["dim"],
    ".xcassets": theme.C["cyan"],
    ".xcodeproj": theme.C["text"],
}

EXT_LABELS = {
    ".swift": "sw", ".plist": "pl", ".entitlements": "en", ".png": "im", ".jpg": "im",
    ".json": "js", ".md": "md", ".pbxproj": "pb", ".xcassets": "as", ".xcodeproj": "xp",
    ".html": "ht", ".ttf": "tt", ".m": "m", ".h": "h",
}


def file_badge(name: str) -> QIcon:
    ext = Path(name).suffix.lower()
    if Path(name).suffix.lower() in {".xcassets"} or Path(name).name.endswith(".xcassets"):
        ext = ".xcassets"
    color = EXT_COLORS.get(ext, "#7A7A86")
    label = EXT_LABELS.get(ext, "·")
    pix = QPixmap(18, 18)
    pix.fill(Qt.transparent)
    p = QPainter(pix)
    p.setRenderHint(QPainter.Antialiasing)
    p.setBrush(QColor(color))
    p.setPen(Qt.NoPen)
    p.drawRoundedRect(0, 1, 18, 16, 3, 3)
    p.setPen(QColor("#12121A"))
    f = QFont(theme.ui_font(8).family(), 7)
    f.setBold(True)
    p.setFont(f)
    p.drawText(0, 1, 18, 16, Qt.AlignCenter, label)
    p.end()
    return QIcon(pix)


class Navigator(QWidget):
    file_activated = Signal(str)          # path
    request_new_file = Signal(str)        # parent dir
    request_new_folder = Signal(str)
    request_rename = Signal(str)
    request_delete = Signal(str)
    status_message = Signal(str)

    def __init__(self, ide_getter, parent=None):
        super().__init__(parent)
        self.ide_getter = ide_getter
        self.current_dir = ""
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(4)

        header = QHBoxLayout()
        header.setContentsMargins(10, 6, 8, 0)
        title = QLabel("导航器")
        title.setObjectName("h1")
        header.addWidget(title)
        header.addStretch(1)
        self.btn_new = QToolButton(); self.btn_new.setText("＋")
        self.btn_new.setToolTip("新建文件 / 文件夹")
        self.btn_new.clicked.connect(self._new_menu)
        header.addWidget(self.btn_new)
        self.btn_refresh = QToolButton(); self.btn_refresh.setText("⟳")
        self.btn_refresh.setToolTip("刷新")
        self.btn_refresh.clicked.connect(self.refresh)
        header.addWidget(self.btn_refresh)
        layout.addLayout(header)

        # 分段控件
        seg = QHBoxLayout()
        seg.setContentsMargins(8, 2, 8, 4)
        self.seg_btns = {}
        for key, label in (("files", "文件"), ("assets", "资源"), ("config", "配置")):
            b = QToolButton()
            b.setText(label)
            b.setCheckable(True)
            b.setObjectName("seg")
            b.clicked.connect(lambda _=False, k=key: self.set_mode(k))
            seg.addWidget(b)
            self.seg_btns[key] = b
        self.seg_btns["files"].setChecked(True)
        seg.addStretch(1)
        layout.addLayout(seg)
        self.setStyleSheet(
            "QToolButton#seg { background: #2A2A31; border: 1px solid #33333B; padding: 4px 12px; }"
            "QToolButton#seg:checked { background: #0A84FF; color: white; }")

        self.filter = QLineEdit()
        self.filter.setPlaceholderText("按文件名过滤…")
        self.filter.textChanged.connect(self._apply_filter)
        self.filter.setContentsMargins(8, 0, 8, 0)
        wrap = QHBoxLayout(); wrap.setContentsMargins(8, 0, 8, 4); wrap.addWidget(self.filter)
        layout.addLayout(wrap)

        self.tree = QTreeWidget()
        self.tree.setHeaderHidden(True)
        self.tree.setIndentation(13)
        self.tree.setIconSize(QSize(16, 16))
        self.tree.setContextMenuPolicy(Qt.CustomContextMenu)
        self.tree.customContextMenuRequested.connect(self._context_menu)
        self.tree.itemDoubleClicked.connect(self._activate)
        self.tree.setSelectionMode(QAbstractItemView.SingleSelection)
        layout.addWidget(self.tree, 1)

        self.mode = "files"
        self._tree_data: List[Dict] = []

    # ------------------------------------------------------------ 数据
    def set_mode(self, mode: str):
        self.mode = mode
        for k, b in self.seg_btns.items():
            b.setChecked(k == mode)
        self.refresh()

    def refresh(self):
        self.tree.clear()
        ide = self.ide_getter()
        if ide is None or ide.p is None:
            root = QTreeWidgetItem(["（尚未打开项目）"])
            self.tree.addTopLevelItem(root)
            return
        if self.mode == "files":
            self._fill_files(ide)
        elif self.mode == "assets":
            self._fill_assets(ide)
        else:
            self._fill_config(ide)

    def _fill_files(self, ide):
        data = ide.list_tree().data.get("tree", [])
        self._tree_data = data
        proj = ide.p
        top = QTreeWidgetItem([f"{proj.name}"])
        top.setIcon(0, file_badge("App.app"))
        f = top.font(0); f.setBold(True); top.setFont(0, f)
        self.tree.addTopLevelItem(top)
        self._build(top, data)
        top.setExpanded(True)
        for i in range(top.childCount()):
            child = top.child(i)
            if child.text(0) in {f"{proj.target}.xcodeproj", proj.target}:
                child.setExpanded(True)

    def _build(self, parent: QTreeWidgetItem, nodes: List[Dict]):
        for node in nodes:
            item = QTreeWidgetItem([node.get("name", "")])
            item.setData(0, Qt.UserRole, node.get("path"))
            item.setData(0, Qt.UserRole + 1, node.get("type"))
            if node.get("type") == "dir":
                item.setIcon(0, file_badge("x.xcassets" if node["name"].endswith(".xcassets") else "folder"))
                if node["name"].endswith((".xcodeproj", ".xcassets")):
                    item.setForeground(0, QColor(theme.C["dim"]))
            else:
                item.setIcon(0, file_badge(node["name"]))
            parent.addChild(item)
            if node.get("children"):
                self._build(item, node["children"])

    def _fill_assets(self, ide):
        items = ide.list_assets().data.get("items", [])
        if not items:
            self.tree.addTopLevelItem(QTreeWidgetItem(["（没有资源，Assets.xcassets 为空）"]))
            return
        root = QTreeWidgetItem(["Assets.xcassets"])
        root.setIcon(0, file_badge("x.xcassets"))
        for it in items:
            node = QTreeWidgetItem([f"{it['name']}  ({it['kind']})"])
            node.setIcon(0, file_badge(it["name"]))
            node.setData(0, Qt.UserRole, it["path"])
            for f in it.get("files", []):
                node.addChild(QTreeWidgetItem([f]))
            root.addChild(node)
        self.tree.addTopLevelItem(root)
        root.setExpanded(True)

    def _fill_config(self, ide):
        proj = ide.p
        root = QTreeWidgetItem([proj.target])
        root.setIcon(0, file_badge("x.xcassets"))
        entries = [
            ("Info.plist", proj.rel(proj.info_plist), "Info.plist"),
            (f"{proj.target}.entitlements", proj.rel(proj.entitlements), "Entitlements"),
            ("project.xas.json", "project.xas.json", "项目配置"),
            (f"{proj.target}.xcodeproj/project.pbxproj", proj.rel(proj.pbxproj), "xcodeproj"),
        ]
        for label, path, badge in entries:
            it = QTreeWidgetItem([label])
            it.setIcon(0, file_badge(badge))
            it.setData(0, Qt.UserRole, path)
            it.setData(0, Qt.UserRole + 1, "file")
            root.addChild(it)
        self.tree.addTopLevelItem(root)
        root.setExpanded(True)

    def _apply_filter(self, text: str):
        text = text.strip().lower()

        def walk(item: QTreeWidgetItem) -> bool:
            visible = False
            for i in range(item.childCount()):
                if walk(item.child(i)):
                    visible = True
            if not text or text in item.text(0).lower():
                visible = True
            item.setHidden(not visible)
            return visible
        for i in range(self.tree.topLevelItemCount()):
            walk(self.tree.topLevelItem(i))

    # ------------------------------------------------------------ 交互
    def _activate(self, item: QTreeWidgetItem, _col: int):
        path = item.data(0, Qt.UserRole)
        kind = item.data(0, Qt.UserRole + 1)
        if path and kind != "dir":
            self.file_activated.emit(path)

    def _current_path(self) -> str:
        item = self.tree.currentItem()
        if not item:
            return ""
        return item.data(0, Qt.UserRole) or ""

    def _new_menu(self):
        menu = QMenu(self)
        a1 = menu.addAction("新建 Swift 文件")
        a2 = menu.addAction("新建文件夹")
        chosen = menu.exec(self.btn_new.mapToGlobal(self.btn_new.rect().bottomLeft()))
        ide = self.ide_getter()
        if ide is None or ide.p is None or chosen is None:
            return
        base = self._current_path()
        if base and base.endswith(".swift"):
            base = str(Path(base).parent)
            if base == ".":
                base = ""
        if chosen == a1:
            name, ok = QInputDialog.getText(self, "新建 Swift 文件", "文件名（含 .swift）:", text="NewFile.swift")
            if ok and name.strip():
                path = str(Path(base) / name.strip()) if base else name.strip()
                self.request_new_file.emit(path)
        elif chosen == a2:
            name, ok = QInputDialog.getText(self, "新建文件夹", "文件夹名:")
            if ok and name.strip():
                path = str(Path(base) / name.strip()) if base else name.strip()
                self.request_new_folder.emit(path)

    def _context_menu(self, pos):
        item = self.tree.itemAt(pos)
        path = item.data(0, Qt.UserRole) if item else None
        kind = item.data(0, Qt.UserRole + 1) if item else None
        menu = QMenu(self)
        act_new = menu.addAction("新建文件…")
        act_newfolder = menu.addAction("新建文件夹…")
        menu.addSeparator()
        act_rename = menu.addAction("重命名…")
        act_delete = menu.addAction("移到回收站")
        for a in (act_rename, act_delete):
            a.setEnabled(bool(path) and kind != "dir" or bool(path and kind == "dir"))
        menu.addSeparator()
        act_reveal = menu.addAction("在文件管理器中显示")
        chosen = menu.exec(self.tree.viewport().mapToGlobal(pos))
        if chosen is None:
            return
        if chosen == act_new:
            self._new_menu()
        elif chosen == act_newfolder:
            self._new_menu()
        elif chosen == act_rename and path:
            self.request_rename.emit(path)
        elif chosen == act_delete and path:
            self.request_delete.emit(path)
        elif chosen == act_reveal and path:
            ide = self.ide_getter()
            if ide and ide.p:
                self.status_message.emit(str(ide.p.root))
