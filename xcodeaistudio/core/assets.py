"""资源管理：Assets.xcassets、AppIcon（从 1024 母图生成全尺寸）、图片导入。"""
from __future__ import annotations

import json
import shutil
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from .project import Project
from .util import IDEAPIError, atomic_write_text, write_json

CATALOG_CONTENTS = {"info": {"author": "xcode", "version": 1}}

# iOS App Icon 全尺寸规格：(idiom, size, scale)
ICON_SPECS: List[Tuple[str, str, str]] = [
    ("iphone", "20x20", "2x"), ("iphone", "20x20", "3x"),
    ("iphone", "29x29", "2x"), ("iphone", "29x29", "3x"),
    ("iphone", "40x40", "2x"), ("iphone", "40x40", "3x"),
    ("iphone", "60x60", "2x"), ("iphone", "60x60", "3x"),
    ("ipad", "20x20", "1x"), ("ipad", "20x20", "2x"),
    ("ipad", "29x29", "1x"), ("ipad", "29x29", "2x"),
    ("ipad", "40x40", "1x"), ("ipad", "40x40", "2x"),
    ("ipad", "76x76", "1x"), ("ipad", "76x76", "2x"),
    ("ipad", "83.5x83.5", "2x"),
    ("ios-marketing", "1024x1024", "1x"),
]


def ensure_catalog(project: Project) -> Path:
    """创建标准 Assets.xcassets 目录树（幂等）。"""
    cat = project.assets
    cat.mkdir(parents=True, exist_ok=True)
    write_json(cat / "Contents.json", CATALOG_CONTENTS)

    accent = cat / "AccentColor.colorset"
    accent.mkdir(exist_ok=True)
    write_json(accent / "Contents.json", {
        "colors": [{
            "color": {
                "color-space": "srgb",
                "components": {"alpha": "1.000", "blue": "0.925", "green": "0.478", "red": "0.000"},
            },
            "idiom": "universal",
        }],
        "info": {"author": "xcode", "version": 1},
    })

    launch_bg = cat / "LaunchBackground.colorset"
    launch_bg.mkdir(exist_ok=True)
    write_json(launch_bg / "Contents.json", {
        "colors": [
            {"color": {"color-space": "srgb",
                       "components": {"alpha": "1.000", "blue": "0.110", "green": "0.090", "red": "0.080"}},
             "idiom": "universal"},
            {"appearances": [{"appearance": "luminosity", "value": "light"}],
             "color": {"color-space": "srgb",
                       "components": {"alpha": "1.000", "blue": "0.980", "green": "0.976", "red": "0.972"}},
             "idiom": "universal"},
        ],
        "info": {"author": "xcode", "version": 1},
    })

    icon_dir = cat / "AppIcon.appiconset"
    icon_dir.mkdir(exist_ok=True)
    return cat


def _icon_contents(existing: Dict[str, str]) -> Dict:
    images = []
    for idiom, size, scale in ICON_SPECS:
        key = f"{size}@{scale}"
        entry = {"idiom": idiom, "scale": scale, "size": size}
        if key in existing:
            entry["filename"] = existing[key]
        images.append(entry)
    return {"images": images, "info": {"author": "xcode", "version": 1}}


def set_app_icon(project: Project, source: Path, overwrite: bool = True) -> Dict:
    """把 1024x1024 母图生成为 AppIcon 全尺寸 PNG。真实重采样，不是复制改名。"""
    from PIL import Image

    source = Path(source)
    if not source.exists():
        raise IDEAPIError("NOT_FOUND", f"图标源文件不存在: {source}")
    ensure_catalog(project)
    icon_dir = project.assets / "AppIcon.appiconset"

    with Image.open(source) as im:
        if im.width != im.height:
            side = min(im.width, im.height)
            left = (im.width - side) // 2
            top = (im.height - side) // 2
            im = im.crop((left, top, left + side, top + side))
        im = im.convert("RGBA")
        master = im.resize((1024, 1024), Image.LANCZOS)
        mapping: Dict[str, str] = {}
        generated = []
        for idiom, size, scale in ICON_SPECS:
            side = int(float(size.split("x")[0]) * float(scale.rstrip("x")))
            name = f"AppIcon-{size}@{scale}.png"
            target = icon_dir / name
            if target.exists() and not overwrite:
                mapping[f"{size}@{scale}"] = name
                continue
            out = master.resize((side, side), Image.LANCZOS)
            out.save(target, "PNG")
            mapping[f"{size}@{scale}"] = name
            generated.append({"file": name, "px": side})
    write_json(icon_dir / "Contents.json", _icon_contents(mapping))
    return {"icon_dir": str(icon_dir), "generated": generated, "count": len(generated)}


def add_image_asset(project: Project, source: Path, name: str, imageset: Optional[str] = None) -> Dict:
    """把图片导入为 assets 里的 imageset（支持 1x/2x/3x 单图）。"""
    source = Path(source)
    if not source.exists():
        raise IDEAPIError("NOT_FOUND", f"图片不存在: {source}")
    ensure_catalog(project)
    stem = imageset or Path(name).stem
    dest_dir = project.assets / f"{stem}.imageset"
    dest_dir.mkdir(parents=True, exist_ok=True)
    filename = Path(name).name
    shutil.copy2(source, dest_dir / filename)
    write_json(dest_dir / "Contents.json", {
        "images": [{"filename": filename, "idiom": "universal", "scale": "1x"}],
        "info": {"author": "xcode", "version": 1},
    })
    return {"imageset": str(dest_dir), "filename": filename}


def add_raw_resource(project: Project, source: Path, dest_rel: str) -> Dict:
    """把图片/文件作为普通资源复制进源码目录（参与 Resources 构建阶段）。"""
    source = Path(source)
    if not source.exists():
        raise IDEAPIError("NOT_FOUND", f"资源不存在: {source}")
    dest = project.resolve(dest_rel)
    dest.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(source, dest)
    return {"path": project.rel(dest), "size": dest.stat().st_size}


def catalog_tree(project: Project) -> List[Dict]:
    cat = project.assets
    if not cat.exists():
        return []
    items: List[Dict] = []
    for p in sorted(cat.rglob("*.imageset")) + sorted(cat.rglob("*.colorset")) + sorted(cat.rglob("*.appiconset")):
        kind = p.suffix.lstrip(".")
        files = sorted(f.name for f in p.iterdir() if f.is_file() and f.name != "Contents.json")
        items.append({"name": p.name, "kind": kind, "files": files, "path": project.rel(p)})
    return items
