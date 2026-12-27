"""签名材料保险库：证书(.p12)、描述文件(.mobileprovision) 加密存储。

- AES-256-GCM 加密，主密钥存于 ~/.xcode-ai-studio/vault/master.key（0600）
- 私钥/密码绝不写入日志、绝不进入 API 返回体（只返回掩码与元信息）
- 构建时才解密到 0700 临时目录，构建结束立即删除
"""
from __future__ import annotations

import base64
import json
import os
import re
import shutil
import stat
import tempfile
from pathlib import Path
from typing import Any, Dict, List, Optional

from .util import IDEAPIError, atomic_write, read_json, write_json

VAULT_DIR = Path(os.environ.get("XAS_VAULT", str(Path.home() / ".xcode-ai-studio" / "vault")))
INDEX = "index.json"


def _ensure_dir() -> Path:
    VAULT_DIR.mkdir(parents=True, exist_ok=True)
    os.chmod(VAULT_DIR, stat.S_IRWXU)
    return VAULT_DIR


def _master_key() -> bytes:
    _ensure_dir()
    key_path = VAULT_DIR / "master.key"
    if key_path.exists():
        return key_path.read_bytes()
    key = os.urandom(32)
    fd = os.open(key_path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "wb") as fh:
        fh.write(key)
    return key


def _aes():
    try:
        from cryptography.hazmat.primitives.ciphers.aead import AESGCM
        return AESGCM
    except Exception as exc:  # pragma: no cover
        raise IDEAPIError("NO_CRYPTO", f"缺少 cryptography 库，无法安全存储签名材料: {exc}")


def encrypt(data: bytes) -> bytes:
    AESGCM = _aes()
    nonce = os.urandom(12)
    blob = AESGCM(_master_key()).encrypt(nonce, data, b"xas-vault-v1")
    return b"XAS1" + nonce + blob


def decrypt(blob: bytes) -> bytes:
    if not blob.startswith(b"XAS1"):
        raise IDEAPIError("BAD_VAULT", "保险库文件格式不正确")
    AESGCM = _aes()
    return AESGCM(_master_key()).decrypt(blob[4:16], blob[16:], b"xas-vault-v1")


def mask(secret: str) -> str:
    if not secret:
        return ""
    if len(secret) <= 4:
        return "*" * len(secret)
    return secret[:2] + "*" * (len(secret) - 4) + secret[-2:]


# ---------------------------------------------------------------- 描述文件解析


def parse_mobileprovision(path: Path) -> Dict[str, Any]:
    """从 .mobileprovision（CMS 容器）里抽取内嵌 plist 的关键信息。"""
    raw = Path(path).read_bytes()
    info: Dict[str, Any] = {"path": str(path), "valid_plist": False}
    start = raw.find(b"<?xml")
    end = raw.find(b"</plist>")
    if start < 0 or end < 0:
        return info
    import plistlib
    try:
        plist = plistlib.loads(raw[start:end + len(b"</plist>")])
    except Exception:
        return info
    ent = plist.get("Entitlements", {}) or {}
    info.update({
        "valid_plist": True,
        "name": plist.get("Name"),
        "uuid": plist.get("UUID"),
        "team_id": (plist.get("TeamIdentifier") or [None])[0],
        "team_name": plist.get("TeamName"),
        "app_id": ent.get("application-identifier") or ent.get("com.apple.application-identifier"),
        "expiration": str(plist.get("ExpirationDate")),
        "creation": str(plist.get("CreationDate")),
        "platform": plist.get("Platform"),
        "provisions_all_devices": plist.get("ProvisionsAllDevices", False),
        "get_task_allow": ent.get("get-task-allow", False),
        "aps_environment": ent.get("aps-environment"),
        "entitlements_keys": sorted(ent.keys()),
    })
    return info


def cert_fingerprint(p12_path: Path, password: str) -> Optional[Dict[str, Any]]:
    """用 openssl 读取 p12 的证书主体与有效期（只读元信息，不导出私钥）。"""
    if not shutil.which("openssl"):
        return None
    cmd = ["openssl", "pkcs12", "-in", str(p12_path), "-nokeys", "-clcerts", "-passin", f"pass:{password}"]
    try:
        import subprocess
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=60)
        if proc.returncode != 0:
            return {"error": (proc.stderr or "").strip()[:300]}
        pem = proc.stdout
        subj = re.search(r"subject=.*", pem)
        dates = re.findall(r"notBefore=(.*)", pem), re.findall(r"notAfter=(.*)", pem)
        return {
            "subject": subj.group(0).replace("subject=", "").strip() if subj else None,
            "not_before": dates[0][0].strip() if dates[0] else None,
            "not_after": dates[1][0].strip() if dates[1] else None,
        }
    except Exception as exc:  # pragma: no cover
        return {"error": str(exc)[:200]}


# ---------------------------------------------------------------- 保险库操作


def _index() -> Dict[str, Any]:
    _ensure_dir()
    return read_json(VAULT_DIR / INDEX, {"items": {}}) or {"items": {}}


def _save_index(idx: Dict[str, Any]) -> None:
    write_json(VAULT_DIR / INDEX, idx)
    os.chmod(VAULT_DIR / INDEX, 0o600)


def add_item(name: str, kind: str, source: Path, password: str = "", meta: Optional[Dict] = None) -> Dict:
    import time
    source = Path(source)
    if not source.exists():
        raise IDEAPIError("NOT_FOUND", f"签名材料不存在: {source}")
    if kind not in {"certificate", "profile"}:
        raise IDEAPIError("BAD_KIND", "kind 必须是 certificate 或 profile")
    _ensure_dir()
    payload = encrypt(source.read_bytes())
    stored = VAULT_DIR / f"{kind}-{int(time.time())}-{re.sub(r'[^A-Za-z0-9_.-]', '_', name)}.enc"
    atomic_write(stored, payload)
    os.chmod(stored, 0o600)

    entry: Dict[str, Any] = {
        "name": name,
        "kind": kind,
        "file": stored.name,
        "source_name": source.name,
        "size": source.stat().st_size,
        "added_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        "password_masked": mask(password),
        "password_enc": base64.b64encode(encrypt(password.encode())).decode() if password else "",
        "meta": meta or {},
    }
    if kind == "profile":
        entry["meta"].update(parse_mobileprovision(source))
    elif kind == "certificate":
        fp = cert_fingerprint(source, password) if password else None
        if fp:
            entry["meta"]["certificate"] = fp
    idx = _index()
    idx["items"][name] = entry
    _save_index(idx)
    return public_view(entry)


def public_view(entry: Dict[str, Any]) -> Dict[str, Any]:
    """对外返回：剔除密文与密码。"""
    safe = {k: v for k, v in entry.items() if k not in {"password_enc", "file"}}
    return safe


def list_items() -> List[Dict]:
    idx = _index()
    return [public_view(v) for v in idx["items"].values()]


def get_item(name: str) -> Dict:
    idx = _index()
    if name not in idx["items"]:
        raise IDEAPIError("NOT_FOUND", f"保险库里没有名为 {name} 的签名材料")
    return idx["items"][name]


def item_password(name: str) -> str:
    entry = get_item(name)
    enc = entry.get("password_enc")
    return decrypt(base64.b64decode(enc)).decode() if enc else ""


def materialize(name: str, dest_dir: Path) -> Dict[str, Any]:
    """把材料解密到临时目录供构建使用；调用方负责清理。"""
    entry = get_item(name)
    src = VAULT_DIR / entry["file"]
    if not src.exists():
        raise IDEAPIError("VAULT_MISSING", f"保险库文件丢失: {entry['file']}")
    dest_dir = Path(dest_dir)
    dest_dir.mkdir(parents=True, exist_ok=True)
    os.chmod(dest_dir, stat.S_IRWXU)
    out = dest_dir / entry["source_name"]
    atomic_write(out, decrypt(src.read_bytes()))
    os.chmod(out, 0o600)
    return {"path": str(out), "kind": entry["kind"], "name": name,
            "password": item_password(name) if entry["kind"] == "certificate" else "",
            "meta": entry.get("meta", {})}


def cleanup_dir(path: Path) -> None:
    shutil.rmtree(str(path), ignore_errors=True)


def vault_status() -> Dict[str, Any]:
    idx = _index()
    items = list(idx["items"].values())
    return {
        "vault_dir": str(VAULT_DIR),
        "encrypted": True,
        "certificates": [public_view(i)["name"] for i in items if i["kind"] == "certificate"],
        "profiles": [public_view(i)["name"] for i in items if i["kind"] == "profile"],
        "count": len(items),
    }
