"""版本控制：项目内独立 Git 历史库（.xas/history.git），支持快照、历史、回滚、差异。

用户自己的 git 仓库不受影响：我们的 GIT_DIR 在 .xas 下，work-tree 指向项目根，
.xas 自身通过 info/exclude 排除，永远不会被提交。
"""
from __future__ import annotations

import os
import subprocess
from pathlib import Path
from typing import Dict, List, Optional

from .project import Project
from .util import IDEAPIError

GIT_ENV = {
    "GIT_AUTHOR_NAME": "Xcode AI Studio",
    "GIT_AUTHOR_EMAIL": "ide@xas.local",
    "GIT_COMMITTER_NAME": "Xcode AI Studio",
    "GIT_COMMITTER_EMAIL": "ide@xas.local",
}


class History:
    def __init__(self, project: Project):
        self.p = project
        self.git_dir = project.ws_dir / "history.git"

    # ------------------------------------------------------------ 基础设施
    def _run(self, *args: str, check: bool = False, input_text: Optional[str] = None) -> subprocess.CompletedProcess:
        env = dict(os.environ)
        env.update(GIT_ENV)
        env["GIT_DIR"] = str(self.git_dir)
        env["GIT_WORK_TREE"] = str(self.p.root)
        cmd = ["git", *args]
        proc = subprocess.run(cmd, capture_output=True, text=True, env=env,
                              cwd=str(self.p.root), input=input_text, timeout=120)
        if check and proc.returncode != 0:
            raise IDEAPIError("GIT_ERROR", f"git {' '.join(args)} 失败: {proc.stderr.strip()[:400]}")
        return proc

    def ensure(self) -> None:
        if not (self.git_dir / "HEAD").exists():
            self.git_dir.parent.mkdir(parents=True, exist_ok=True)
            subprocess.run(["git", "init", "--bare", str(self.git_dir)],
                           capture_output=True, text=True, check=True)
            (self.git_dir / "info").mkdir(exist_ok=True)
            (self.git_dir / "info" / "exclude").write_text(".xas/\n*.xcuserdatad\n", encoding="utf-8")
            self._run("config", "core.bare", "false")
            self._run("config", "core.worktree", str(self.p.root))
            self._run("config", "user.name", "Xcode AI Studio")
            self._run("config", "user.email", "ide@xas.local")
            self._run("symbolic-ref", "HEAD", "refs/heads/main")

    # ------------------------------------------------------------ 提交
    def commit(self, message: str, paths: Optional[List[str]] = None) -> Optional[str]:
        """把当前工作区（或指定路径）提交为一个快照，返回 rev；无变化返回 None。"""
        self.ensure()
        if paths:
            self._run("add", "-A", "--", *paths)
        else:
            self._run("add", "-A", ".")
        staged = self._run("diff", "--cached", "--name-only")
        if not staged.stdout.strip():
            return None
        self._run("commit", "-m", message, check=True)
        rev = self._run("rev-parse", "HEAD").stdout.strip()
        return rev

    def last_rev(self) -> Optional[str]:
        self.ensure()
        rev = self._run("rev-parse", "HEAD")
        return rev.stdout.strip() if rev.returncode == 0 else None

    # ------------------------------------------------------------ 查询
    def log(self, limit: int = 50) -> List[Dict]:
        self.ensure()
        if not self.last_rev():
            return []
        fmt = "%H%x1f%h%x1f%an%x1f%ad%x1f%s"
        proc = self._run("log", f"-{limit}", f"--pretty=format:{fmt}", "--date=format:%Y-%m-%d %H:%M:%S")
        out = []
        for line in proc.stdout.splitlines():
            parts = line.split("\x1f")
            if len(parts) == 5:
                out.append({"rev": parts[0], "short": parts[1], "author": parts[2],
                            "date": parts[3], "message": parts[4]})
        return out

    def files_in(self, rev: str) -> List[str]:
        self.ensure()
        proc = self._run("ls-tree", "-r", "--name-only", rev)
        return [l for l in proc.stdout.splitlines() if l.strip()]

    def show(self, rev: str, path: str) -> str:
        self.ensure()
        proc = self._run("show", f"{rev}:{path}")
        if proc.returncode != 0:
            raise IDEAPIError("NOT_IN_REV", f"{path} 在版本 {rev} 中不存在")
        return proc.stdout

    def diff(self, rev: str, path: Optional[str] = None) -> str:
        self.ensure()
        args = ["diff", rev, "--"]
        args.append(path or ".")
        proc = self._run(*args)
        return proc.stdout

    # ------------------------------------------------------------ 回滚
    def rollback(self, rev: str, paths: Optional[List[str]] = None) -> Dict:
        """把指定版本的文件内容恢复到工作区（先自动做一次安全快照）。"""
        self.ensure()
        check = self._run("rev-parse", "--verify", rev)
        if check.returncode != 0:
            raise IDEAPIError("BAD_REV", f"版本不存在: {rev}")
        safety = self.commit(f"rollback safety snapshot before restoring {rev[:8]}")
        self._run("restore", f"--source={rev}", "--worktree", "--", *(paths or ["."]), check=True)
        after = self.commit(f"rollback to {rev[:8]}")
        return {"restored_to": rev, "safety_rev": safety, "new_rev": after,
                "paths": paths or ["(全部)"]}
