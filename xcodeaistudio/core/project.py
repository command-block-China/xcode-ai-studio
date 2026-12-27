"""项目模型：磁盘上的真实 iOS 项目（源码 + .xcodeproj + Info.plist + .xas 元数据）。"""
from __future__ import annotations

import os
import plistlib
import shutil
from dataclasses import dataclass, field, asdict
from pathlib import Path
from typing import Any, Dict, List, Optional

from .util import IDEAPIError, read_json, write_json, slugify_name

META_FILE = "project.xas.json"
WS_DIR = ".xas"

TEMPLATES = {
    "swiftui-blank": "空白 SwiftUI 项目",
    "uikit-app": "UIKit 项目",
    "ipad-app": "iPad 专用应用",
    "iphone-app": "iPhone 专用应用",
    "universal-app": "通用 iOS/iPadOS 应用",
    "webview-app": "WebView 应用",
    "local-tool": "本地工具应用",
}


@dataclass
class Project:
    root: Path
    name: str                              # 显示名，如 "AI Studio Test"
    target: str                            # target / 目录名，如 "AIStudioTest"
    bundle_id: str                         # 如 com.aistudio.test
    template: str = "swiftui-blank"
    deployment_target: str = "16.0"
    marketing_version: str = "1.0.0"
    build_number: str = "1"
    device_family: str = "1,2"             # 1=iPhone 2=iPad
    orientations: List[str] = field(default_factory=lambda: ["UIInterfaceOrientationPortrait"])
    swift_version: str = "5.0"
    display_name: Optional[str] = None     # CFBundleDisplayName
    extra_settings: Dict[str, str] = field(default_factory=dict)
    extra_plist: Dict[str, Any] = field(default_factory=dict)
    created_at: str = ""

    # ------------------------------------------------------------ 路径
    @property
    def source_dir(self) -> Path:
        return self.root / self.target

    @property
    def xcodeproj(self) -> Path:
        return self.root / f"{self.target}.xcodeproj"

    @property
    def pbxproj(self) -> Path:
        return self.xcodeproj / "project.pbxproj"

    @property
    def scheme(self) -> Path:
        return self.xcodeproj / "xcshareddata" / "xcschemes" / f"{self.target}.xcscheme"

    @property
    def info_plist(self) -> Path:
        return self.source_dir / "Info.plist"

    @property
    def entitlements(self) -> Path:
        return self.source_dir / f"{self.target}.entitlements"

    @property
    def assets(self) -> Path:
        return self.source_dir / "Assets.xcassets"

    @property
    def meta_path(self) -> Path:
        return self.root / META_FILE

    @property
    def ws_dir(self) -> Path:
        return self.root / WS_DIR

    @property
    def build_dir(self) -> Path:
        return self.ws_dir / "build"

    @property
    def app_display_name(self) -> str:
        return self.display_name or self.name

    # ------------------------------------------------------------ 安全路径
    def resolve(self, rel: str, must_exist: bool = False) -> Path:
        """把项目内相对路径解析为绝对路径，拒绝逃逸出项目目录。"""
        rel = (rel or "").strip().lstrip("/")
        if not rel:
            raise IDEAPIError("BAD_PATH", "路径不能为空")
        target = (self.root / rel).resolve()
        root = self.root.resolve()
        if target != root and root not in target.parents:
            raise IDEAPIError("PATH_ESCAPE", f"路径越界，禁止访问项目外文件: {rel}")
        if any(part == WS_DIR for part in target.relative_to(root).parts):
            raise IDEAPIError("RESERVED_PATH", f"{WS_DIR} 是 IDE 内部目录，禁止直接写入")
        if must_exist and not target.exists():
            raise IDEAPIError("NOT_FOUND", f"文件不存在: {rel}")
        return target

    def rel(self, path: Path) -> str:
        return str(Path(path).resolve().relative_to(self.root.resolve()))

    # ------------------------------------------------------------ 读写
    def save(self) -> None:
        data = asdict(self)
        data.pop("root", None)
        data["root"] = "."
        write_json(self.meta_path, data)

    @classmethod
    def load(cls, root: Path) -> "Project":
        root = Path(root).resolve()
        meta_file = root / META_FILE
        if not meta_file.exists():
            raise IDEAPIError("NO_PROJECT", f"目录不是 Xcode AI Studio 项目（缺少 {META_FILE}）: {root}")
        data = read_json(meta_file, {}) or {}
        data.pop("root", None)
        known = {f for f in cls.__dataclass_fields__ if f != "root"}
        clean = {k: v for k, v in data.items() if k in known}
        proj = cls(root=root, **clean)
        if not proj.created_at:
            proj.created_at = ""
        return proj

    # ------------------------------------------------------------ 构建配置
    def build_settings(self) -> Dict[str, str]:
        s = {
            "PRODUCT_NAME": self.target,
            "PRODUCT_BUNDLE_IDENTIFIER": self.bundle_id,
            "MARKETING_VERSION": self.marketing_version,
            "CURRENT_PROJECT_VERSION": self.build_number,
            "IPHONEOS_DEPLOYMENT_TARGET": self.deployment_target,
            "TARGETED_DEVICE_FAMILY": self.device_family,
            "SWIFT_VERSION": self.swift_version,
            "INFOPLIST_FILE": f"{self.target}/Info.plist",
            "CODE_SIGN_ENTITLEMENTS": f"{self.target}/{self.target}.entitlements",
            "ASSETCATALOG_COMPILER_APPICON_NAME": "AppIcon",
            "GENERATE_INFOPLIST_FILE": "NO",
            "ENABLE_USER_SCRIPT_SANDBOXING": "NO",
        }
        s.update({str(k): str(v) for k, v in (self.extra_settings or {}).items()})
        return s

    def info_plist_dict(self) -> Dict[str, Any]:
        """由项目配置派生标准 Info.plist（也可被磁盘上的 Info.plist 覆盖）。"""
        plist: Dict[str, Any] = {
            "CFBundleDevelopmentRegion": "zh_CN",
            "CFBundleDisplayName": self.app_display_name,
            "CFBundleExecutable": "$(EXECUTABLE_NAME)",
            "CFBundleIdentifier": "$(PRODUCT_BUNDLE_IDENTIFIER)",
            "CFBundleInfoDictionaryVersion": "6.0",
            "CFBundleName": "$(PRODUCT_NAME)",
            "CFBundlePackageType": "APPL",
            "CFBundleShortVersionString": "$(MARKETING_VERSION)",
            "CFBundleVersion": "$(CURRENT_PROJECT_VERSION)",
            "LSRequiresIPhoneOS": True,
            "UILaunchScreen": self._launch_screen(),
            "UIRequiredDeviceCapabilities": ["armv7"] if self.device_family == "1" else ["arm64"],
            "UISupportedInterfaceOrientations": self.orientations,
            "UIApplicationSceneManifest": {
                "UIApplicationSupportsMultipleScenes": True,
                "UISceneConfigurations": {},
            },
        }
        if "2" in self.device_family.split(","):
            plist["UISupportedInterfaceOrientations~ipad"] = self.orientations + [
                "UIInterfaceOrientationPortraitUpsideDown"
            ]
        plist.update(self.extra_plist or {})
        return plist

    def _launch_screen(self) -> Dict[str, Any]:
        # iOS 14+ 推荐方式：UILaunchScreen 字典，避免依赖 storyboard
        return {"UIColorName": "LaunchBackground"}

    def refresh_info_plist(self) -> None:
        data = self.info_plist_dict()
        write_plist(self.info_plist, data)

    def entitlements_dict(self) -> Dict[str, Any]:
        p = self.entitlements
        if p.exists():
            try:
                with open(p, "rb") as fh:
                    return plistlib.load(fh)
            except Exception:
                return {}
        return {}

    def summary(self) -> Dict[str, Any]:
        return {
            "root": str(self.root),
            "name": self.name,
            "target": self.target,
            "bundle_id": self.bundle_id,
            "template": self.template,
            "deployment_target": self.deployment_target,
            "marketing_version": self.marketing_version,
            "build_number": self.build_number,
            "device_family": self.device_family,
            "xcodeproj": str(self.xcodeproj),
            "source_dir": str(self.source_dir),
            "exists": self.pbxproj.exists(),
        }


def write_plist(path: Path, data: Dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "wb") as fh:
        plistlib.dump(data, fh, fmt=plistlib.FMT_XML, sort_keys=False)


def read_plist(path: Path) -> Dict[str, Any]:
    with open(path, "rb") as fh:
        return plistlib.load(fh)


def find_projects(base: Path) -> List[Path]:
    """在 base 下发现所有 XAS 项目根目录。"""
    out: List[Path] = []
    if not base.exists():
        return out
    for p in base.rglob(META_FILE):
        if WS_DIR in p.parts:
            continue
        out.append(p.parent)
    return sorted(out)
