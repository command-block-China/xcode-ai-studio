"""环境自检：xas doctor —— 依赖、工具链、显示环境、字体、节点配置。"""
from __future__ import annotations

import json
import os
import platform
import shutil
import sys
from pathlib import Path
from typing import Dict, List

from .core.swiftcheck import toolchain_info


def collect() -> Dict:
    items: List[Dict] = []

    def add(name: str, ok: bool, detail: str, level: str = "required") -> None:
        items.append({"name": name, "ok": ok, "detail": detail, "level": level})

    add("Python", sys.version_info >= (3, 10), platform.python_version() + " (" + platform.system() + ")")
    add("Ubuntu/Debian", "Ubuntu" in platform.platform() or Path("/etc/os-release").exists(),
        platform.platform())
    try:
        import PySide6
        add("PySide6", True, PySide6.__version__)
    except Exception as exc:
        add("PySide6", False, f"未安装: {exc}")
    try:
        import cryptography
        add("cryptography（签名材料加密）", True, cryptography.__version__)
    except Exception as exc:
        add("cryptography", False, f"未安装: {exc}")
    try:
        import PIL
        add("Pillow（图标缩放）", True, PIL.__version__)
    except Exception as exc:
        add("Pillow", False, f"未安装: {exc}")
    add("git（版本历史）", bool(shutil.which("git")), shutil.which("git") or "未安装")
    add("ssh（远程节点）", bool(shutil.which("ssh")), shutil.which("ssh") or "未安装")
    ti = toolchain_info()
    add("Swift 工具链（语法检查）", bool(ti["available"]),
        ti.get("version") or "未安装（IDE 会退化到内置解析器）", level="optional")
    add("zip/unzip", bool(shutil.which("zip")), shutil.which("zip") or "未安装", level="optional")
    has_display = bool(os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY"))
    add("图形显示环境", has_display, "DISPLAY=" + str(os.environ.get("DISPLAY")),
        level="optional")
    # Qt 平台插件在无法初始化时会直接 abort 进程，因此用子进程探测
    probe = ("import sys;from PySide6.QtWidgets import QApplication;"
             "a=QApplication([]);print(a.platformName())")
    try:
        import subprocess
        env = dict(os.environ)
        if not has_display:
            env["QT_QPA_PLATFORM"] = "offscreen"
        proc = subprocess.run([sys.executable, "-c", probe], capture_output=True, text=True,
                              timeout=40, env=env)
        if proc.returncode == 0:
            add("Qt 平台插件", True, proc.stdout.strip())
        else:
            tip = "（GUI 需要 libxcb-cursor0；无显示环境可用 offscreen 出图）"
            add("Qt 平台插件", False, (proc.stderr.strip().splitlines() or ["未知错误"])[-1][:160] + tip,
                level="optional")
    except Exception as exc:
        add("Qt 平台插件", False, f"{type(exc).__name__}: {exc}", level="optional")
    from .core.remote import node_status
    st = node_status()
    add("macOS 构建节点", st["mac_node"]["configured"],
        st["mac_node"].get("host") or "未配置（无法产出真正 IPA）", level="optional")
    add("GitHub Actions 后端", st["github_actions"]["configured"],
        st["github_actions"].get("repo") or "未配置", level="optional")
    hard_fail = [i for i in items if not i["ok"] and i["level"] == "required"]
    return {"ok": not hard_fail, "items": items,
            "blocking": [i["name"] for i in hard_fail]}


def run_doctor(as_json: bool = True) -> int:
    data = collect()
    if as_json:
        print(json.dumps(data, ensure_ascii=False, indent=2))
    else:
        for it in data["items"]:
            mark = "✓" if it["ok"] else ("✗" if it["level"] == "required" else "·")
            print(f"{mark} {it['name']}: {it['detail']}")
        print("\n" + ("全部必需依赖就绪" if data["ok"] else "缺少: " + ", ".join(data["blocking"])))
    return 0 if data["ok"] else 1
