"""通用工具：路径安全、原子写入、ID 生成、结果封装。"""
from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import tempfile
import time
import uuid
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional

# ---------------------------------------------------------------- 结果封装


class IDEAPIError(Exception):
    """结构化 API 错误。code 用于 AI 侧分支判断。"""

    def __init__(self, code: str, message: str, detail: Optional[Dict[str, Any]] = None):
        super().__init__(message)
        self.code = code
        self.message = message
        self.detail = detail or {}

    def to_dict(self) -> Dict[str, Any]:
        return {"code": self.code, "message": self.message, "detail": self.detail}


class Result:
    """所有 ide.* 操作的统一返回体（真实结果，不伪造）。"""

    def __init__(self, op: str = ""):
        self.op = op
        self.ok = True
        self.data: Dict[str, Any] = {}
        self.error: Optional[Dict[str, Any]] = None
        self.warnings: List[str] = []
        self.blocked = False          # 需要外部条件（如 macOS 节点）才能继续
        self.blocked_reason = ""
        self.started = time.time()
        self.log_id: Optional[int] = None

    def warn(self, msg: str) -> "Result":
        self.warnings.append(msg)
        return self

    def set_blocked(self, reason: str) -> "Result":
        self.blocked = True
        self.blocked_reason = reason
        return self

    def fail(self, code: str, message: str, **detail: Any) -> "Result":
        self.ok = False
        self.error = {"code": code, "message": message, "detail": detail}
        return self

    def to_dict(self) -> Dict[str, Any]:
        out: Dict[str, Any] = {
            "ok": self.ok,
            "op": self.op,
            "data": self.data,
            "warnings": self.warnings,
            "blocked": self.blocked,
            "duration_ms": int((time.time() - self.started) * 1000),
        }
        if self.blocked:
            out["blocked_reason"] = self.blocked_reason
        if self.error:
            out["error"] = self.error
        if self.log_id is not None:
            out["log_id"] = self.log_id
        return out


# ---------------------------------------------------------------- 路径安全

TEXT_SUFFIXES = {
    ".swift", ".h", ".m", ".mm", ".c", ".cpp", ".plist", ".entitlements",
    ".json", ".md", ".txt", ".xml", ".storyboard", ".xib", ".pbxproj",
    ".xcconfig", ".strings", ".metal", ".js", ".html", ".css", ".yml", ".yaml",
}

BINARY_SUFFIXES = {".png", ".jpg", ".jpeg", ".pdf", ".heic", ".gif", ".ttf", ".otf", ".mp4", ".mov"}


def atomic_write(path: Path, data: bytes) -> None:
    """原子写入，避免中断造成半截文件。"""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=str(path.parent), prefix=".xas-", suffix=".tmp")
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(data)
        if path.exists():
            shutil.copymode(str(path), tmp)
        os.replace(tmp, str(path))
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)


def atomic_write_text(path: Path, text: str) -> None:
    atomic_write(path, text.encode("utf-8"))


def sha1_text(text: str) -> str:
    return hashlib.sha1(text.encode("utf-8")).hexdigest()


def stable_id(*parts: str, length: int = 24) -> str:
    """由路径派生稳定 24 位十六进制 ID（PBX 对象使用）。"""
    h = hashlib.sha1("::".join(parts).encode("utf-8")).hexdigest().upper()
    return h[:length]


def new_uuid() -> str:
    return uuid.uuid4().hex[:12].upper()


def slugify_name(name: str) -> str:
    """App 名 → 合法的 target / 目录名。"""
    cleaned = re.sub(r"[^A-Za-z0-9_]+", "_", name.strip())
    cleaned = re.sub(r"_+", "_", cleaned).strip("_")
    return cleaned or "App"


def is_text_file(path: Path) -> bool:
    return path.suffix.lower() in TEXT_SUFFIXES


def human_size(n: int) -> str:
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024 or unit == "GB":
            return f"{n:.0f} {unit}" if unit == "B" else f"{n/1:.1f} {unit}"
        n /= 1024.0
    return f"{n:.1f} GB"


def walk_files(root: Path, skip_hidden: bool = True) -> Iterable[Path]:
    for p in sorted(root.rglob("*")):
        if p.is_dir():
            continue
        rel = p.relative_to(root)
        if skip_hidden and any(part.startswith(".") for part in rel.parts):
            if rel.parts[0] not in {".xas"}:
                continue
            continue
        yield p


def read_json(path: Path, default: Any = None) -> Any:
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except Exception:
        return default


def write_json(path: Path, obj: Any) -> None:
    atomic_write_text(Path(path), json.dumps(obj, ensure_ascii=False, indent=2))
