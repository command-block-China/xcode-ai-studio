"""操作日志与构建记录（SQLite）：所有 ide.* 调用、构建、导出都可追踪。"""
from __future__ import annotations

import json
import sqlite3
import time
from pathlib import Path
from typing import Any, Dict, List, Optional

SCHEMA = """
CREATE TABLE IF NOT EXISTS ops (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ts REAL NOT NULL,
    op TEXT NOT NULL,
    params TEXT,
    ok INTEGER NOT NULL,
    message TEXT,
    duration_ms INTEGER DEFAULT 0,
    actor TEXT DEFAULT 'ai'
);
CREATE TABLE IF NOT EXISTS builds (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ts REAL NOT NULL,
    mode TEXT NOT NULL,
    status TEXT NOT NULL,
    detail TEXT,
    log_path TEXT,
    artifact TEXT
);
CREATE TABLE IF NOT EXISTS exports (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ts REAL NOT NULL,
    status TEXT NOT NULL,
    ipa_path TEXT,
    bundle_id TEXT,
    detail TEXT
);
CREATE TABLE IF NOT EXISTS notes (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ts REAL NOT NULL,
    kind TEXT,
    text TEXT
);
"""


class Store:
    def __init__(self, db_path: Path):
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._conn = sqlite3.connect(str(self.db_path), check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._conn.executescript(SCHEMA)
        self._conn.commit()

    def close(self) -> None:
        try:
            self._conn.close()
        except Exception:
            pass

    # ------------------------------------------------------------ 写
    def log_op(self, op: str, params: Dict[str, Any], ok: bool, message: str = "",
               duration_ms: int = 0, actor: str = "ai") -> int:
        cur = self._conn.execute(
            "INSERT INTO ops(ts, op, params, ok, message, duration_ms, actor) VALUES (?,?,?,?,?,?,?)",
            (time.time(), op, json.dumps(params, ensure_ascii=False)[:8000], 1 if ok else 0,
             message[:4000], duration_ms, actor))
        self._conn.commit()
        return int(cur.lastrowid)

    def log_build(self, mode: str, status: str, detail: Dict[str, Any],
                  log_path: Optional[str] = None, artifact: Optional[str] = None) -> int:
        cur = self._conn.execute(
            "INSERT INTO builds(ts, mode, status, detail, log_path, artifact) VALUES (?,?,?,?,?,?)",
            (time.time(), mode, status, json.dumps(detail, ensure_ascii=False)[:20000], log_path, artifact))
        self._conn.commit()
        return int(cur.lastrowid)

    def log_export(self, status: str, ipa_path: Optional[str], bundle_id: str, detail: Dict[str, Any]) -> int:
        cur = self._conn.execute(
            "INSERT INTO exports(ts, status, ipa_path, bundle_id, detail) VALUES (?,?,?,?,?)",
            (time.time(), status, ipa_path, bundle_id, json.dumps(detail, ensure_ascii=False)[:8000]))
        self._conn.commit()
        return int(cur.lastrowid)

    def note(self, kind: str, text: str) -> None:
        self._conn.execute("INSERT INTO notes(ts, kind, text) VALUES (?,?,?)", (time.time(), kind, text))
        self._conn.commit()

    # ------------------------------------------------------------ 读
    def ops(self, limit: int = 100, op_like: Optional[str] = None) -> List[Dict]:
        sql = "SELECT * FROM ops"
        args: List[Any] = []
        if op_like:
            sql += " WHERE op LIKE ?"
            args.append(f"%{op_like}%")
        sql += " ORDER BY id DESC LIMIT ?"
        args.append(limit)
        return [dict(r) for r in self._conn.execute(sql, args)]

    def builds(self, limit: int = 50) -> List[Dict]:
        return [dict(r) for r in self._conn.execute(
            "SELECT * FROM builds ORDER BY id DESC LIMIT ?", (limit,))]

    def exports(self, limit: int = 50) -> List[Dict]:
        return [dict(r) for r in self._conn.execute(
            "SELECT * FROM exports ORDER BY id DESC LIMIT ?", (limit,))]

    def last_build(self) -> Optional[Dict]:
        rows = self.builds(1)
        return rows[0] if rows else None

    def stats(self) -> Dict[str, Any]:
        c = self._conn
        return {
            "ops": c.execute("SELECT COUNT(*) FROM ops").fetchone()[0],
            "builds": c.execute("SELECT COUNT(*) FROM builds").fetchone()[0],
            "exports": c.execute("SELECT COUNT(*) FROM exports").fetchone()[0],
        }
