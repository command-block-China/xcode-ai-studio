"""IPA 导出界面：应用信息、图标、启动屏、证书与描述文件、导出结果。"""
from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, List, Optional

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (QComboBox, QDialog, QFileDialog, QFormLayout, QGroupBox,
                               QHBoxLayout, QLabel, QLineEdit, QMessageBox, QPlainTextEdit,
                               QPushButton, QVBoxLayout, QWidget, QCheckBox)

from . import theme


class ExportDialog(QDialog):
    """导出流程入口：先写回配置，再走 build → export。"""

    run_requested = Signal(dict)

    def __init__(self, ide, parent=None):
        super().__init__(parent)
        self.ide = ide
        self.setWindowTitle("导出 IPA — Xcode AI Studio")
        self.resize(760, 720)
        root = QVBoxLayout(self)
        root.setSpacing(10)

        p = ide.p
        # ---------------- 应用信息
        g1 = QGroupBox("应用信息")
        f1 = QFormLayout(g1)
        self.name_edit = QLineEdit(p.app_display_name)
        self.bundle_edit = QLineEdit(p.bundle_id)
        self.version_edit = QLineEdit(p.marketing_version)
        self.build_edit = QLineEdit(p.build_number)
        self.ios_combo = QComboBox()
        self.ios_combo.addItems(["15.0", "16.0", "17.0", "18.0"])
        self.ios_combo.setCurrentText(p.deployment_target if p.deployment_target in ["15.0", "16.0", "17.0", "18.0"] else "16.0")
        self.family_combo = QComboBox()
        self.family_combo.addItems(["iPhone + iPad (1,2)", "iPhone (1)", "iPad (2)"])
        fam_map = {"1,2": 0, "1": 1, "2": 2}
        self.family_combo.setCurrentIndex(fam_map.get(p.device_family, 0))
        f1.addRow("应用名称", self.name_edit)
        f1.addRow("Bundle Identifier", self.bundle_edit)
        f1.addRow("版本号 (CFBundleShortVersionString)", self.version_edit)
        f1.addRow("Build Number", self.build_edit)
        f1.addRow("Deployment Target", self.ios_combo)
        f1.addRow("设备支持", self.family_combo)
        root.addWidget(g1)

        # ---------------- 图标与启动屏
        g2 = QGroupBox("图标与启动屏")
        v2 = QVBoxLayout(g2)
        row = QHBoxLayout()
        self.icon_label = QLabel("当前 AppIcon: 未设置")
        self.icon_label.setObjectName("dim")
        row.addWidget(self.icon_label, 1)
        btn_icon = QPushButton("选择 1024×1024 图标…")
        btn_icon.clicked.connect(self._pick_icon)
        row.addWidget(btn_icon)
        v2.addLayout(row)
        self.launch_edit = QLineEdit((p.extra_plist.get("UILaunchScreen") or {}).get("UIColorName", "LaunchBackground"))
        f2 = QFormLayout()
        f2.addRow("启动屏背景色 (Assets 颜色名)", self.launch_edit)
        v2.addLayout(f2)
        root.addWidget(g2)

        # ---------------- 签名
        g3 = QGroupBox("代码签名")
        v3 = QVBoxLayout(g3)
        vault = ide.vault_status().data or {}
        note = QLabel("签名材料加密存放在本机保险库（~/.xcode-ai-studio/vault），"
                      "构建时才解密，日志中永不出现私钥或密码。")
        note.setObjectName("dim")
        note.setWordWrap(True)
        v3.addWidget(note)
        f3 = QFormLayout()
        self.cert_combo = QComboBox()
        self.cert_combo.addItem("（不签名，仅验证编译）", "")
        for name in vault.get("certificates", []):
            self.cert_combo.addItem(name, name)
        self.profile_combo = QComboBox()
        self.profile_combo.addItem("（不提供描述文件）", "")
        for name in vault.get("profiles", []):
            self.profile_combo.addItem(name, name)
        self.method_combo = QComboBox()
        self.method_combo.addItems(["ad-hoc", "app-store", "development", "enterprise"])
        f3.addRow("签名证书 (.p12)", self.cert_combo)
        f3.addRow("Provisioning Profile", self.profile_combo)
        f3.addRow("导出方式", self.method_combo)
        v3.addLayout(f3)
        row3 = QHBoxLayout()
        btn_vault = QPushButton("导入证书 / 描述文件…")
        btn_vault.clicked.connect(self._import_vault)
        btn_ent = QPushButton("编辑 Entitlements…")
        btn_ent.clicked.connect(self._edit_entitlements)
        row3.addWidget(btn_vault)
        row3.addWidget(btn_ent)
        v3.addLayout(row3)
        root.addWidget(g3)

        # ---------------- 构建节点状态
        g4 = QGroupBox("构建节点状态")
        v4 = QVBoxLayout(g4)
        st = ide.node_status().data or {}
        mac_ok = (st.get("mac_node") or {}).get("configured")
        gha_ok = (st.get("github_actions") or {}).get("configured")
        self.node_label = QLabel(
            f"macOS 节点：{'已配置 ' + str(st['mac_node'].get('host')) if mac_ok else '未配置'}\n"
            f"GitHub Actions：{'已配置 ' + str(st['github_actions'].get('repo')) if gha_ok else '未配置'}")
        self.node_label.setStyleSheet(f"color: {theme.C['green'] if (mac_ok or gha_ok) else theme.C['yellow']};")
        v4.addWidget(self.node_label)
        if not (mac_ok or gha_ok):
            warn = QLabel("⚠ 没有 macOS 构建节点：Ubuntu 无法执行 xcodebuild archive / 签名导出。"
                          "本机可以完成工程生成与全部校验，但不会生成可安装的 .ipa —— IDE 会如实返回 blocked，"
                          "不会伪造成功。")
            warn.setWordWrap(True)
            warn.setStyleSheet(f"color: {theme.C['yellow']};")
            v4.addWidget(warn)
        root.addWidget(g4)

        # ---------------- 结果
        self.result_box = QPlainTextEdit()
        self.result_box.setReadOnly(True)
        self.result_box.setFont(theme.mono_font(12))
        self.result_box.setPlaceholderText("构建与导出结果会显示在这里…")
        self.result_box.setMaximumHeight(150)
        root.addWidget(self.result_box)

        # ---------------- 按钮
        btns = QHBoxLayout()
        self.btn_config = QPushButton("仅写入配置")
        self.btn_config.clicked.connect(self._apply_config)
        self.btn_build = QPushButton("构建并导出")
        self.btn_build.setObjectName("primary")
        self.btn_build.clicked.connect(self._start)
        self.btn_bundle = QPushButton("导出交付包（源码+日志+报告）")
        self.btn_bundle.clicked.connect(self._bundle)
        btn_close = QPushButton("关闭")
        btn_close.clicked.connect(self.reject)
        btns.addWidget(self.btn_config)
        btns.addWidget(self.btn_bundle)
        btns.addStretch(1)
        btns.addWidget(self.btn_build)
        btns.addWidget(btn_close)
        root.addLayout(btns)
        self.icon_path: Optional[str] = None

    # ------------------------------------------------------------ 操作
    def _pick_icon(self):
        path, _ = QFileDialog.getOpenFileName(self, "选择应用图标", "", "图片 (*.png *.jpg *.jpeg)")
        if not path:
            return
        self.icon_path = path
        self.icon_label.setText(f"已选择: {Path(path).name}（将生成全尺寸 AppIcon）")

    def _import_vault(self):
        path, _ = QFileDialog.getOpenFileName(self, "选择证书或描述文件", "",
                                              "签名材料 (*.p12 *.mobileprovision *.cer)")
        if not path:
            return
        kind = "profile" if path.endswith(".mobileprovision") else "certificate"
        from PySide6.QtWidgets import QInputDialog
        password, ok = (QInputDialog.getText(self, "证书密码", "p12 密码（没有可留空）:", QLineEdit.Password)
                        if kind == "certificate" else ("", True))
        if not ok:
            return
        name, ok2 = QInputDialog.getText(self, "命名", "在保险库中的名称:", text=Path(path).stem)
        if not ok2 or not name.strip():
            return
        r = self.ide.add_signing_material(name.strip(), kind, path, password)
        if not r.ok:
            QMessageBox.warning(self, "导入失败", (r.error or {}).get("message", ""))
            return
        combo = self.cert_combo if kind == "certificate" else self.profile_combo
        combo.addItem(name.strip(), name.strip())
        combo.setCurrentIndex(combo.count() - 1)
        self.result_box.appendPlainText(f"✓ 已加密导入 {kind}: {name}")

    def _edit_entitlements(self):
        """直接编辑 entitlements plist（保存前做语法校验）。"""
        import plistlib
        from PySide6.QtWidgets import QPlainTextEdit
        p = self.ide.p
        dlg = QDialog(self)
        dlg.setWindowTitle(f"Entitlements — {p.target}.entitlements")
        dlg.resize(640, 480)
        v = QVBoxLayout(dlg)
        te = QPlainTextEdit()
        te.setFont(theme.mono_font(12))
        try:
            with open(p.entitlements, "rb") as fh:
                raw = plistlib.load(fh)
            te.setPlainText(plistlib.dumps(raw, fmt=plistlib.FMT_XML).decode())
        except Exception:
            te.setPlainText(plistlib.dumps({}, fmt=plistlib.FMT_XML).decode())
        v.addWidget(te, 1)
        info = QLabel("常用键：aps-environment / get-task-allow / com.apple.developer.icloud-container-identifiers")
        info.setObjectName("dim")
        v.addWidget(info)
        row = QHBoxLayout()
        btn_save = QPushButton("保存")
        btn_save.setObjectName("primary")
        btn_close = QPushButton("取消")
        row.addStretch(1); row.addWidget(btn_save); row.addWidget(btn_close)
        v.addLayout(row)

        def save():
            try:
                data = plistlib.loads(te.toPlainText().encode())
            except Exception as exc:
                QMessageBox.warning(dlg, "plist 语法错误", str(exc))
                return
            r = self.ide.configure_app(entitlements=data)
            if r.ok:
                self.result_box.appendPlainText(f"✓ Entitlements 已保存（{len(data)} 个键）")
                dlg.accept()
            else:
                QMessageBox.warning(dlg, "保存失败", (r.error or {}).get("message", ""))

        btn_save.clicked.connect(save)
        btn_close.clicked.connect(dlg.reject)
        dlg.exec()

    def _config_payload(self) -> Dict[str, Any]:
        fam = {0: "1,2", 1: "1", 2: "2"}[self.family_combo.currentIndex()]
        return {
            "display_name": self.name_edit.text().strip(),
            "bundle_id": self.bundle_edit.text().strip(),
            "version": self.version_edit.text().strip(),
            "build_number": self.build_edit.text().strip(),
            "deployment_target": self.ios_combo.currentText(),
            "device_family": fam,
        }

    def _apply_config(self) -> bool:
        r = self.ide.configure_app(**self._config_payload())
        if not r.ok:
            QMessageBox.warning(self, "配置失败", (r.error or {}).get("message", ""))
            return False
        if self.icon_path:
            ai = self.ide.add_asset(self.icon_path, as_icon=True)
            if not ai.ok:
                QMessageBox.warning(self, "图标生成失败", (ai.error or {}).get("message", ""))
                return False
            self.result_box.appendPlainText(f"✓ 已生成 {len(ai.data.get('generated', []))} 张图标")
        self.result_box.appendPlainText("✓ 配置已写入 project.xas.json / Info.plist / pbxproj")
        return True

    def _start(self):
        if not self._apply_config():
            return
        cert = self.cert_combo.currentData()
        profile = self.profile_combo.currentData()
        payload = {"cert": cert, "profile": profile, "method": self.method_combo.currentText()}
        self.result_box.appendPlainText("→ 开始构建，请查看下方 Build Log…")
        self.run_requested.emit(payload)

    def _bundle(self):
        r = self.ide.export_ipa()
        if r.ok:
            d = r.data
            self.result_box.appendPlainText(f"✓ 交付包已导出到 {d.get('dir')}")
        else:
            reason = r.blocked_reason or (r.error or {}).get("message", "")
            self.result_box.appendPlainText(f"✗ 无法导出：{reason}")

    def set_result(self, text: str):
        self.result_box.appendPlainText(text)
