"""构建系统：本地预处理 + 静态校验（真实可跑），device 构建交给 macOS 节点。

诚实原则：
- 本地能做的（工程文件生成、plist 校验、pbxproj 结构自检、Swift 语法检查）全部真实执行。
- 需要 Apple 工具链的阶段（archive/exportArchive）没有 macOS 节点就返回 blocked，
  绝不用「假存档 + 改后缀名」冒充成功。
"""
from __future__ import annotations

import os
import plistlib
import shutil
import subprocess
import tempfile
import time
import zipfile
from pathlib import Path
from typing import Any, Dict, List, Optional

from . import pbxproj as pbx
from .project import Project, read_plist
from .remote import MacNode, build_on_mac_node, node_status, redact
from .swiftcheck import check_project, toolchain_info
from .util import IDEAPIError


class BuildRunner:
    def __init__(self, project: Project):
        self.p = project

    # ------------------------------------------------------------ 日志
    def _log_path(self, mode: str) -> Path:
        d = self.p.build_dir
        d.mkdir(parents=True, exist_ok=True)
        return d / f"{time.strftime('%Y%m%d-%H%M%S')}-{mode}.log"

    # ------------------------------------------------------------ 本地校验
    def prepare(self, log: List[str]) -> Dict[str, Any]:
        """重新生成工程文件并做全部可在 Ubuntu 上完成的校验。"""
        checks: List[Dict[str, Any]] = []
        p = self.p

        def add(name: str, ok: bool, detail: str = "", severity: str = "error") -> None:
            checks.append({"name": name, "ok": ok, "detail": detail, "severity": severity})
            tag = "PASS" if ok else ("WARN" if severity == "warning" else "FAIL")
            log.append(f"[prepare] {tag}  {name}" + (f"  — {detail}" if detail else ""))

        # 1) 工程文件重新生成
        try:
            gen = pbx.PBXGenerator(p)
            gen.write()
            add("生成 project.pbxproj", True, str(p.pbxproj))
        except Exception as exc:
            add("生成 project.pbxproj", False, str(exc))
            return {"ok": False, "checks": checks}

        # 2) pbxproj 结构自检
        ok, problems = pbx.validate_pbxproj(p.pbxproj)
        add("pbxproj 结构自检", ok, "; ".join(problems))

        # 3) scheme 存在
        add("共享 scheme", p.scheme.exists(), str(p.scheme.name))

        # 4) Info.plist 合法性 + 关键键
        plist_ok = False
        try:
            info = read_plist(p.info_plist)
            plist_ok = True
            keys = ["CFBundleIdentifier", "CFBundleShortVersionString", "CFBundleVersion",
                    "CFBundleExecutable", "CFBundlePackageType", "UILaunchScreen"]
            missing = [k for k in keys if k not in info]
            add("Info.plist 可解析", True, f"{len(info)} 个键")
            add("Info.plist 必需键", not missing, f"缺少 {missing}" if missing else "齐全")
            add("Launch Screen 配置", "UILaunchScreen" in info, "UILaunchScreen")
        except Exception as exc:
            add("Info.plist 可解析", False, str(exc))

        # 5) entitlements
        try:
            if p.entitlements.exists():
                with open(p.entitlements, "rb") as fh:
                    plistlib.load(fh)
                add("Entitlements 可解析", True, "OK")
            else:
                add("Entitlements 可解析", False, "文件缺失")
        except Exception as exc:
            add("Entitlements 可解析", False, str(exc))

        # 6) AppIcon 完整性
        icon_dir = p.assets / "AppIcon.appiconset"
        icon_pngs = sorted(icon_dir.glob("*.png")) if icon_dir.exists() else []
        add("AppIcon 图标资源", len(icon_pngs) >= 1,
            f"{len(icon_pngs)} 张 PNG" if icon_pngs else "缺少 AppIcon png（仍可编译，但无法提交 App Store）",
            severity="warning")
        cat_ok = (p.assets / "Contents.json").exists()
        add("Assets.xcassets", cat_ok, "OK" if cat_ok else "缺少 Contents.json")

        # 7) Swift 检查
        res = check_project(p, deep=True)
        add("Swift 静态检查", res["ok"], f"{res['error_count']} errors / {res['warning_count']} warnings（{res['engine']}）")
        if not res["ok"]:
            for it in res["issues"]:
                if it["severity"] == "error":
                    log.append(f"    {it['file']}:{it['line']}:{it['column']} error {it['code']} {it['message']}")

        # 8) Bundle ID 合法性
        bid = p.bundle_id
        valid = bool(bid) and bid.count(".") >= 1 and all(
            part and all(ch.isalnum() or ch in "-_" for ch in part) for part in bid.split("."))
        add("Bundle Identifier 合法性", valid, bid)

        overall = all(c["ok"] for c in checks if c.get("severity") != "warning")
        return {"ok": overall, "checks": checks, "swift": res}

    # ------------------------------------------------------------ 主流程
    def build(self, mode: str = "device", signing: Optional[Dict[str, Any]] = None,
              configuration: str = "Release", allow_unsigned: bool = True,
              remote: str = "auto") -> Dict[str, Any]:
        log: List[str] = []
        log_path = self._log_path(mode)
        started = time.time()
        log.append(f"== Xcode AI Studio build ==")
        log.append(f"project : {self.p.name} ({self.p.target})")
        log.append(f"bundle  : {self.p.bundle_id}  version {self.p.marketing_version} ({self.p.build_number})")
        log.append(f"mode    : {mode}   configuration: {configuration}")
        log.append(f"host    : {os.uname().sysname} {os.uname().machine}  python {os.sys.version.split()[0]}")
        ti = toolchain_info()
        log.append(f"swift   : {ti.get('version') or '未安装工具链'}")
        log.append(f"node    : mac_node={'✓' if node_status()['mac_node']['configured'] else '✗'} "
                   f"gha={'✓' if node_status()['github_actions']['configured'] else '✗'}")
        log.append("")

        prep = self.prepare(log)
        log.append("")
        stages: List[Dict[str, Any]] = [{"stage": "prepare", "ok": prep["ok"],
                                         "checks": prep["checks"]}]

        if not prep["ok"]:
            log.append("[xas] 本地校验未通过，构建中止（未产生任何产物）")
            log_path.write_text("\n".join(log), encoding="utf-8")
            return {"ok": False, "status": "failed", "stage": "prepare", "stages": stages,
                    "log_path": str(log_path), "reason": "本地校验失败",
                    "duration_s": round(time.time() - started, 1),
                    "ipa": None, "signed": False}

        if mode == "validate":
            log.append("[xas] validate 模式：只做本地校验，不进入 Apple 工具链阶段")
            log_path.write_text("\n".join(log), encoding="utf-8")
            return {"ok": True, "status": "validated", "stage": "prepare", "stages": stages,
                    "log_path": str(log_path), "ipa": None, "signed": False,
                    "duration_s": round(time.time() - started, 1),
                    "note": "工程已通过全部本地校验；真机 .ipa 仍需 macOS 节点执行 archive"}

        # ---------- 需要 macOS 的阶段 ----------
        st = node_status()
        use_mac = st["mac_node"]["configured"] and remote in {"auto", "mac"}
        if not use_mac:
            reason = ("未配置 macOS 构建节点（也没有可用的 GitHub Actions 后端）："
                      "Ubuntu 22.04 没有 iOS SDK / xcodebuild，无法执行 archive 与签名导出。"
                      "本地已完成：工程生成、plist/entitlements 校验、pbxproj 结构自检、Swift 语法检查。")
            log.append("[xas] BLOCKED — " + reason)
            log_path.write_text("\n".join(log), encoding="utf-8")
            return {"ok": False, "status": "blocked", "stage": "archive", "stages": stages,
                    "log_path": str(log_path), "reason": reason, "ipa": None, "signed": False,
                    "blocked_reason": reason, "duration_s": round(time.time() - started, 1),
                    "next_steps": [
                        "在 ~/.xcode-ai-studio/config.json 配置 mac_node.host（真实 mac 或 mac 云主机）后重试",
                        "或用 `xas node test` 验证连通性；GHA 后端见 docs/MAC_NODE.md",
                    ]}

        log.append("[xas] 进入 macOS 节点构建阶段…")
        try:
            result = build_on_mac_node(self.p, mode, log_path, signing=signing,
                                       configuration=configuration)
        except IDEAPIError as exc:
            log.append(f"[xas] 远程构建错误: {exc.message}")
            log_path.write_text("\n".join(log), encoding="utf-8")
            stages.append({"stage": "archive", "ok": False, "reason": exc.message})
            return {"ok": False, "status": "failed", "stage": "archive", "stages": stages,
                    "log_path": str(log_path), "reason": exc.message, "ipa": None, "signed": False,
                    "duration_s": round(time.time() - started, 1)}

        stages.append({"stage": result.get("stage"), "ok": result.get("ok"),
                       "reason": result.get("reason", "")})
        if not result.get("ok"):
            gas = [l for l in open(log_path, encoding="utf-8").read().splitlines()]
            log.extend(gas[-40:])
            log_path.write_text("\n".join(log), encoding="utf-8")
            return {"ok": False, "status": "failed", "stage": result.get("stage"), "stages": stages,
                    "log_path": str(log_path), "reason": result.get("reason"), "ipa": None,
                    "signed": False, "duration_s": round(time.time() - started, 1)}

        ipa = result.get("ipa")
        signed = bool(signing and signing.get("cert_path"))
        log.append(f"[xas] 完成，IPA={ipa} signed={signed}")
        log_path.write_text("\n".join(log), encoding="utf-8")
        return {"ok": True, "status": "succeeded", "stage": "done", "stages": stages,
                "log_path": str(log_path), "ipa": ipa, "signed": signed,
                "configuration": configuration, "node": result.get("node"),
                "duration_s": round(time.time() - started, 1),
                "verified": result.get("verified", {})}

    # ------------------------------------------------------------ 产物检查
    @staticmethod
    def inspect_ipa(path: Path) -> Dict[str, Any]:
        """真实解析 .ipa（zip）：列出 Payload、读取 Info.plist、判断是否已签名。"""
        path = Path(path)
        if not path.exists():
            raise IDEAPIError("NOT_FOUND", f"IPA 不存在: {path}")
        out: Dict[str, Any] = {"path": str(path), "size": path.stat().st_size,
                               "is_zip": False, "app": None, "bundle_id": None, "version": None,
                               "signed": False, "entries": 0}
        with open(path, "rb") as fh:
            if fh.read(4) != b"PK\x03\x04":
                return out
        out["is_zip"] = True
        with zipfile.ZipFile(path) as zf:
            names = zf.namelist()
            out["entries"] = len(names)
            app = None
            for n in names:
                if not n.startswith("Payload/"):
                    continue
                parts = n.split("/")
                if len(parts) >= 3 and parts[1].endswith(".app"):
                    app = parts[1] + "/"
                    break
                if len(parts) == 2 and parts[1].endswith(".app/"):
                    app = parts[1]
                    break
            if app:
                out["app"] = app.rstrip("/").split("/")[-1]
                info_name = f"Payload/{app}Info.plist"
                if info_name in names:
                    with zf.open(info_name) as fh:
                        plist = plistlib.load(fh)
                    out["bundle_id"] = plist.get("CFBundleIdentifier")
                    out["version"] = plist.get("CFBundleShortVersionString")
                    out["build"] = plist.get("CFBundleVersion")
                    out["display_name"] = plist.get("CFBundleDisplayName")
                out["signed"] = any(n.startswith(f"Payload/{out['app']}/_CodeSignature/") for n in names)
                out["has_embedded_profile"] = f"Payload/{out['app']}/embedded.mobileprovision" in names
        return out
