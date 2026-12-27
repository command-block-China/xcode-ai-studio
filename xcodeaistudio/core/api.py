"""IDE 结构化 API —— AI 的唯一操作入口。

所有方法签名即 ide.* 接口，返回 Result（真实结果 + 日志 id + 是否 blocked）。
任何写入都会先做 Git 快照；删除走回收站；覆盖需要显式覆盖标志。
"""
from __future__ import annotations

import json
import shutil
import time
import zipfile
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional

from . import secure
from .assets import add_image_asset, add_raw_resource, catalog_tree, ensure_catalog, set_app_icon
from .build import BuildRunner
from .pbxproj import PBXGenerator, validate_pbxproj
from .project import TEMPLATES, Project, find_projects, write_plist
from .remote import (GHABackend, MacNode, load_config, node_status, push_to_github,
                     save_config, write_workflow)
from .store import Store
from .swiftcheck import autofix, check_project, toolchain_info
from .templates import template_files, template_plist_overrides
from .util import (IDEAPIError, Result, atomic_write_text, is_text_file, read_json,
                   slugify_name, walk_files)
from .vcs import History

DEFAULT_ENTITLEMENTS = {}

PROJECT_TEMPLATE_DEVICE_FAMILY = {
    "iphone-app": "1",
    "ipad-app": "2",
    "universal-app": "1,2",
    "swiftui-blank": "1,2",
    "uikit-app": "1,2",
    "webview-app": "1,2",
    "local-tool": "1,2",
}


class IDE:
    """一个 IDE 实例持有一个已打开的项目（GUI / CLI / RPC 共用）。"""

    def __init__(self, project: Optional[Project] = None, actor: str = "ai"):
        self.p: Optional[Project] = None
        self.actor = actor
        self.store: Optional[Store] = None
        self.history: Optional[History] = None
        self.builder: Optional[BuildRunner] = None
        if project:
            self.open_project(project.root, quiet=True)

    # ------------------------------------------------------------ 生命周期
    def open_project(self, path: str | Path, quiet: bool = False) -> Result:
        r = Result("ide.open_project")
        path = Path(path)
        try:
            project = Project.load(path)
        except IDEAPIError as exc:
            return r.fail(exc.code, exc.message)
        self.p = project
        self.store = Store(project.ws_dir / "studio.db")
        self.history = History(project)
        self.builder = BuildRunner(project)
        r.data = project.summary()
        if not quiet:
            self._log("ide.open_project", {"path": str(path)}, r)
        return r

    def close(self) -> None:
        if self.store:
            self.store.close()
        self.p = None
        self.store = None

    def _require(self) -> Project:
        if self.p is None:
            raise IDEAPIError("NO_PROJECT", "还没有打开项目，先调用 ide.open_project()")
        return self.p

    # ------------------------------------------------------------ 日志/快照
    def _log(self, op: str, params: Dict[str, Any], r: Result) -> None:
        if not self.store:
            return
        r.log_id = self.store.log_op(op, params, r.ok,
                                     (r.error or {}).get("message", "") or r.blocked_reason,
                                     r.to_dict().get("duration_ms", 0), self.actor)

    def _snapshot(self, message: str, paths: Optional[List[str]] = None) -> Optional[str]:
        if not self.history:
            return None
        try:
            return self.history.commit(message, paths)
        except IDEAPIError:
            return None

    # ------------------------------------------------------------ 项目
    def create_project(self, name: str, dest: str | Path, bundle_id: str = "",
                       template: str = "swiftui-blank", deployment_target: str = "16.0",
                       device_family: Optional[str] = None,
                       version: str = "1.0.0", build_number: str = "1",
                       overwrite: bool = False) -> Result:
        r = Result("ide.create_project")
        params = {"name": name, "dest": str(dest), "bundle_id": bundle_id, "template": template}
        try:
            if template not in TEMPLATES:
                return self._fail(r, "BAD_TEMPLATE", f"未知模板 {template}，可用: {list(TEMPLATES)}", params)
            dest = Path(dest).expanduser().resolve()
            target = slugify_name(name)
            bid = bundle_id or f"com.xas.{target.lower()}"
            if not _valid_bundle_id(bid):
                return self._fail(r, "BAD_BUNDLE_ID", f"Bundle Identifier 不合法: {bid}", params)
            if dest.exists() and any(dest.iterdir()):
                if not overwrite:
                    return self._fail(r, "DIR_NOT_EMPTY",
                                      f"目标目录非空，已拒绝写入（保护现有文件）: {dest}", params)
                backup = dest.parent / f"{dest.name}.backup-{time.strftime('%Y%m%d-%H%M%S')}"
                shutil.move(str(dest), str(backup))
                r.warn(f"已把原目录备份到 {backup}")
            dest.mkdir(parents=True, exist_ok=True)

            project = Project(
                root=dest, name=name, target=target, bundle_id=bid, template=template,
                deployment_target=deployment_target,
                device_family=device_family or PROJECT_TEMPLATE_DEVICE_FAMILY.get(template, "1,2"),
                marketing_version=version, build_number=build_number,
                created_at=time.strftime("%Y-%m-%d %H:%M:%S"),
            )
            project.extra_plist.update(template_plist_overrides(project))
            project.save()

            project.source_dir.mkdir(parents=True, exist_ok=True)
            written: List[str] = []
            for rel, content in template_files(project):
                path = project.resolve(f"{project.target}/{rel}")
                atomic_write_text(path, content)
                written.append(project.rel(path))

            project.refresh_info_plist()
            write_plist(project.entitlements, DEFAULT_ENTITLEMENTS)
            ensure_catalog(project)
            PBXGenerator(project).write()

            self.open_project(dest, quiet=True)
            rev = self._snapshot(f"create project {name} ({template})")
            r.data = {**project.summary(), "files": written,
                      "templates": list(TEMPLATES), "revision": rev}
            r.data["next_steps"] = ["ide.configure_app", "ide.add_asset(as_icon=true)",
                                    "ide.check_project", "ide.build_project"]
        except IDEAPIError as exc:
            return self._fail(r, exc.code, exc.message, params)
        except Exception as exc:  # pragma: no cover
            return self._fail(r, "CREATE_FAILED", f"{type(exc).__name__}: {exc}", params)
        self._log("ide.create_project", params, r)
        return r

    def open(self, path: str | Path) -> Result:
        r = self.open_project(path)
        self._log("ide.open_project", {"path": str(path)}, r)
        return r

    def list_projects(self, base: str | Path = ".") -> Result:
        r = Result("ide.list_projects")
        roots = find_projects(Path(base).expanduser().resolve())
        r.data = {"count": len(roots), "projects": [str(p) for p in roots]}
        self._log("ide.list_projects", {"base": str(base)}, r)
        return r

    def project_info(self) -> Result:
        r = Result("ide.project_info")
        p = self._require()
        cat = catalog_tree(p)
        r.data = {
            **p.summary(),
            "files": len(list(walk_files(p.root))),
            "swift_files": [p.rel(f) for f in sorted(p.source_dir.rglob("*.swift"))],
            "assets": cat,
            "info_plist": str(p.info_plist),
            "entitlements": str(p.entitlements),
            "history_rev": self.history.last_rev() if self.history else None,
            "swift_toolchain": toolchain_info(),
            "builds": self.store.builds(5) if self.store else [],
            "node": node_status(),
        }
        self._log("ide.project_info", {}, r)
        return r

    # ------------------------------------------------------------ 文件
    def list_tree(self) -> Result:
        r = Result("ide.list_tree")
        p = self._require()
        r.data = {"tree": _tree(p.root, p)}
        self._log("ide.list_tree", {}, r)
        return r

    def read_file(self, path: str, max_bytes: int = 2_000_000) -> Result:
        r = Result("ide.read_file")
        p = self._require()
        try:
            f = p.resolve(path, must_exist=True)
            if not is_text_file(f) and f.suffix.lower() not in {".swift", ".plist", ".json", ".entitlements"}:
                r.data = {"path": p.rel(f), "binary": True, "size": f.stat().st_size}
            else:
                text = f.read_text(encoding="utf-8", errors="replace")
                if len(text.encode()) > max_bytes:
                    return self._fail(r, "TOO_LARGE", f"文件超过 {max_bytes} 字节", {"path": path})
                r.data = {"path": p.rel(f), "content": text,
                          "lines": text.count("\n") + 1, "size": f.stat().st_size}
        except IDEAPIError as exc:
            return self._fail(r, exc.code, exc.message, {"path": path})
        self._log("ide.read_file", {"path": path}, r)
        return r

    def create_file(self, path: str, content: str = "", overwrite: bool = False) -> Result:
        r = Result("ide.create_file")
        p = self._require()
        try:
            f = p.resolve(path)
            if f.exists() and not overwrite:
                return self._fail(r, "EXISTS", f"文件已存在，未覆盖: {path}", {"path": path})
            if f.exists() and overwrite:
                self._snapshot(f"before overwrite {path}", [p.rel(f)])
            atomic_write_text(f, content)
            rev = self._snapshot(f"create {path}")
            r.data = {"path": p.rel(f), "size": f.stat().st_size, "revision": rev}
        except IDEAPIError as exc:
            return self._fail(r, exc.code, exc.message, {"path": path})
        self._log("ide.create_file", {"path": path, "overwrite": overwrite}, r)
        return r

    def edit_file(self, path: str, content: Optional[str] = None,
                  patches: Optional[List[Dict[str, str]]] = None,
                  create_if_missing: bool = False) -> Result:
        """整文件写入或按 {find, replace} 打补丁（按顺序应用，find 不存在即为错误）。"""
        r = Result("ide.edit_file")
        p = self._require()
        try:
            f = p.resolve(path)
            exists = f.exists()
            if not exists and not create_if_missing:
                return self._fail(r, "NOT_FOUND", f"文件不存在: {path}", {"path": path})
            original = f.read_text(encoding="utf-8") if exists else ""
            if exists:
                self._snapshot(f"before edit {path}", [p.rel(f)])
            new_text = original if content is None else content
            applied = 0
            for patch in (patches or []):
                find, repl = patch.get("find", ""), patch.get("replace", "")
                if not find:
                    r.warn("补丁缺少 find 字段，已跳过")
                    continue
                if find not in new_text:
                    return self._fail(r, "PATCH_MISS", f"补丁锚点未找到于 {path}: {find[:60]!r}",
                                      {"path": path, "find": find[:200]})
                new_text = new_text.replace(find, repl, 1)
                applied += 1
            atomic_write_text(f, new_text)
            rev = self._snapshot(f"edit {path}")
            r.data = {"path": p.rel(f), "bytes_before": len(original.encode()),
                      "bytes_after": len(new_text.encode()), "patches_applied": applied,
                      "revision": rev}
        except IDEAPIError as exc:
            return self._fail(r, exc.code, exc.message, {"path": path})
        self._log("ide.edit_file", {"path": path, "patches": len(patches or [])}, r)
        return r

    def delete_file(self, path: str, confirm: bool = False) -> Result:
        """删除 = 移入 .xas/trash（可恢复）；必须显式 confirm。"""
        r = Result("ide.delete_file")
        p = self._require()
        try:
            if not confirm:
                return self._fail(r, "NEED_CONFIRM",
                                  "删除需要显式确认（confirm=true）。文件会被移入回收站而非永久删除。",
                                  {"path": path})
            f = p.resolve(path, must_exist=True)
            if f.is_dir() and f in {p.source_dir, p.xcodeproj, p.assets}:
                return self._fail(r, "PROTECTED", f"关键目录受保护，禁止删除: {path}", {"path": path})
            trash = p.ws_dir / "trash" / time.strftime("%Y%m%d-%H%M%S")
            trash.mkdir(parents=True, exist_ok=True)
            dest = trash / Path(path).name
            shutil.move(str(f), str(dest))
            rev = self._snapshot(f"delete {path}")
            r.data = {"deleted": path, "trash_path": str(dest), "revision": rev,
                      "restore_hint": f"ide.restore('{dest}')"}
        except IDEAPIError as exc:
            return self._fail(r, exc.code, exc.message, {"path": path})
        self._log("ide.delete_file", {"path": path}, r)
        return r

    def restore(self, trash_path: str, to: Optional[str] = None) -> Result:
        r = Result("ide.restore")
        p = self._require()
        src = Path(trash_path)
        if not src.exists():
            return self._fail(r, "NOT_FOUND", f"回收站文件不存在: {trash_path}", {})
        dest = p.resolve(to) if to else (p.source_dir / src.name)
        if dest.exists():
            return self._fail(r, "EXISTS", f"恢复目标已存在: {dest}", {})
        shutil.move(str(src), str(dest))
        rev = self._snapshot(f"restore {src.name}")
        r.data = {"restored_to": p.rel(dest), "revision": rev}
        self._log("ide.restore", {"trash_path": trash_path}, r)
        return r

    def rename(self, path: str, new_name: str) -> Result:
        r = Result("ide.rename")
        p = self._require()
        try:
            src = p.resolve(path, must_exist=True)
            if "/" in new_name:
                return self._fail(r, "BAD_NAME", "new_name 只能是名字，不含路径", {})
            dest = src.parent / new_name
            if dest.exists():
                return self._fail(r, "EXISTS", f"目标已存在: {new_name}", {})
            self._snapshot(f"before rename {path}", [p.rel(src)])
            src.rename(dest)
            rev = self._snapshot(f"rename {path} -> {new_name}")
            r.data = {"from": path, "to": p.rel(dest), "revision": rev}
        except IDEAPIError as exc:
            return self._fail(r, exc.code, exc.message, {"path": path})
        self._log("ide.rename", {"path": path, "new_name": new_name}, r)
        return r

    def create_folder(self, path: str) -> Result:
        r = Result("ide.create_folder")
        p = self._require()
        try:
            d = p.resolve(path)
            if d.exists():
                return self._fail(r, "EXISTS", f"目录已存在: {path}", {})
            d.mkdir(parents=True)
            r.data = {"path": p.rel(d)}
            self._snapshot(f"mkdir {path}")
        except IDEAPIError as exc:
            return self._fail(r, exc.code, exc.message, {"path": path})
        self._log("ide.create_folder", {"path": path}, r)
        return r

    def write_files(self, files: List[Dict[str, str]], overwrite: bool = True) -> Result:
        """批量写入：先校验全部路径，再一次性写入并打一个快照。"""
        r = Result("ide.write_files")
        p = self._require()
        try:
            planned = []
            for item in files:
                f = p.resolve(item["path"])
                if f.exists() and not overwrite:
                    return self._fail(r, "EXISTS", f"文件已存在: {item['path']}", {})
                planned.append((f, item.get("content", "")))
            self._snapshot("before batch write")
            for f, content in planned:
                atomic_write_text(f, content)
            rev = self._snapshot(f"batch write {len(planned)} files")
            r.data = {"written": [p.rel(f) for f, _ in planned], "count": len(planned), "revision": rev}
        except IDEAPIError as exc:
            return self._fail(r, exc.code, exc.message, {})
        self._log("ide.write_files", {"count": len(files)}, r)
        return r

    def search_project(self, query: str, regex: bool = False, glob: str = "",
                       case_sensitive: bool = False, limit: int = 200) -> Result:
        r = Result("ide.search_project")
        p = self._require()
        import fnmatch
        import re as _re
        results = []
        flags = 0 if case_sensitive else _re.IGNORECASE
        try:
            matcher = _re.compile(query if regex else _re.escape(query), flags) if query else None
        except _re.error as exc:
            return self._fail(r, "BAD_REGEX", f"正则表达式错误: {exc}", {})
        for f in walk_files(p.root):
            if glob and not fnmatch.fnmatch(f.name, glob):
                continue
            if not is_text_file(f):
                continue
            try:
                text = f.read_text(encoding="utf-8", errors="replace")
            except Exception:
                continue
            for lineno, line in enumerate(text.splitlines(), start=1):
                if matcher and matcher.search(line):
                    results.append({"file": p.rel(f), "line": lineno,
                                    "text": line.strip()[:300]})
                    if len(results) >= limit:
                        break
            if len(results) >= limit:
                break
        r.data = {"query": query, "count": len(results), "results": results,
                  "truncated": len(results) >= limit}
        self._log("ide.search_project", {"query": query, "regex": regex}, r)
        return r

    # ------------------------------------------------------------ 资源
    def add_asset(self, image: str, name: str = "", as_icon: bool = False,
                  as_resource: bool = False) -> Result:
        r = Result("ide.add_asset")
        p = self._require()
        try:
            src = Path(image).expanduser()
            if not src.is_absolute():
                src = p.root / image
            if as_icon:
                info = set_app_icon(p, src)
                r.data = {"kind": "appicon", **info}
            elif as_resource:
                dest = f"{p.target}/{Path(name or src.name).name}"
                info = add_raw_resource(p, src, dest)
                r.data = {"kind": "resource", **info}
            else:
                info = add_image_asset(p, src, name or src.name)
                r.data = {"kind": "imageset", **info}
            rev = self._snapshot(f"add asset {src.name}")
            r.data["revision"] = rev
        except IDEAPIError as exc:
            return self._fail(r, exc.code, exc.message, {"image": image})
        except Exception as exc:
            return self._fail(r, "ASSET_FAILED", f"{type(exc).__name__}: {exc}", {"image": image})
        self._log("ide.add_asset", {"image": image, "as_icon": as_icon}, r)
        return r

    def list_assets(self) -> Result:
        r = Result("ide.list_assets")
        p = self._require()
        r.data = {"items": catalog_tree(p)}
        self._log("ide.list_assets", {}, r)
        return r

    # ------------------------------------------------------------ 配置
    def configure_app(self, display_name: Optional[str] = None, bundle_id: Optional[str] = None,
                      version: Optional[str] = None, build_number: Optional[str] = None,
                      deployment_target: Optional[str] = None,
                      device_family: Optional[str] = None,
                      orientations: Optional[List[str]] = None,
                      launch_screen_color: Optional[str] = None,
                      entitlements: Optional[Dict[str, Any]] = None,
                      info_extras: Optional[Dict[str, Any]] = None,
                      extra_settings: Optional[Dict[str, str]] = None) -> Result:
        r = Result("ide.configure_app")
        p = self._require()
        try:
            self._snapshot("before configure_app")
            if bundle_id is not None:
                if not _valid_bundle_id(bundle_id):
                    return self._fail(r, "BAD_BUNDLE_ID", f"Bundle Identifier 不合法: {bundle_id}", {})
                p.bundle_id = bundle_id
            if display_name is not None:
                p.display_name = display_name
                p.name = display_name
            if version is not None:
                p.marketing_version = str(version)
            if build_number is not None:
                p.build_number = str(build_number)
            if deployment_target is not None:
                p.deployment_target = str(deployment_target)
            if device_family is not None:
                if not set(device_family.split(",")) <= {"1", "2"}:
                    return self._fail(r, "BAD_FAMILY", "device_family 只能是 1、2 或 1,2", {})
                p.device_family = device_family
            if orientations:
                p.orientations = orientations
            if launch_screen_color:
                p.extra_plist.setdefault("UILaunchScreen", {})["UIColorName"] = launch_screen_color
            if info_extras:
                p.extra_plist.update(info_extras)
            if extra_settings:
                p.extra_settings.update({str(k): str(v) for k, v in extra_settings.items()})
            p.save()
            p.refresh_info_plist()
            if entitlements is not None:
                write_plist(p.entitlements, entitlements)
            PBXGenerator(p).write()
            rev = self._snapshot("configure_app")
            r.data = {**p.summary(), "revision": rev,
                      "info_plist": str(p.info_plist), "entitlements": str(p.entitlements)}
        except IDEAPIError as exc:
            return self._fail(r, exc.code, exc.message, {})
        self._log("ide.configure_app", {"bundle_id": bundle_id, "version": version}, r)
        return r

    def read_info_plist(self) -> Result:
        r = Result("ide.read_info_plist")
        p = self._require()
        from .project import read_plist
        r.data = {"path": p.rel(p.info_plist), "plist": read_plist(p.info_plist)}
        self._log("ide.read_info_plist", {}, r)
        return r

    def read_entitlements(self) -> Result:
        r = Result("ide.read_entitlements")
        p = self._require()
        from .project import read_plist
        r.data = {"path": p.rel(p.entitlements), "entitlements": read_plist(p.entitlements)}
        self._log("ide.read_entitlements", {}, r)
        return r

    # ------------------------------------------------------------ 检查/修复
    def check_project(self, deep: bool = True) -> Result:
        r = Result("ide.check_project")
        p = self._require()
        res = check_project(p, deep=deep)
        r.data = res
        r.ok = res["ok"]
        if not r.ok:
            r.error = {"code": "CHECK_FAILED",
                       "message": f"{res['error_count']} 个错误",
                       "detail": {"errors": [i for i in res["issues"] if i["severity"] == "error"][:20]}}
        self._log("ide.check_project", {"deep": deep}, r)
        return r

    def get_build_errors(self) -> Result:
        r = Result("ide.get_build_errors")
        p = self._require()
        res = check_project(p, deep=False)
        r.data = {"errors": [i for i in res["issues"] if i["severity"] == "error"],
                  "count": res["error_count"]}
        self._log("ide.get_build_errors", {}, r)
        return r

    def fix_errors(self, apply: bool = True) -> Result:
        r = Result("ide.fix_errors")
        p = self._require()
        before = check_project(p, deep=False)
        errors = [i for i in before["issues"] if i["severity"] == "error"]
        if not errors:
            r.data = {"before": 0, "after": 0, "fixed": [], "message": "没有需要修复的错误"}
            self._log("ide.fix_errors", {"apply": apply}, r)
            return r
        if apply:
            self._snapshot("before auto fix")
        outcome = autofix(p, errors)
        after = check_project(p, deep=False) if apply else before
        if apply:
            rev = self._snapshot("auto fix errors")
            r.data = {"before": len(errors), "after": after["error_count"],
                      "fixed": outcome["fixed"], "skipped": outcome["skipped"],
                      "revision": rev, "remaining": [i for i in after["issues"]
                                                     if i["severity"] == "error"]}
            r.ok = after["error_count"] == 0
            if not r.ok:
                r.error = {"code": "PARTIAL_FIX",
                           "message": f"仍有 {after['error_count']} 个错误需要人工处理", "detail": {}}
        else:
            r.data = {"before": len(errors), "fixable": [i for i in errors if i["fixable"]],
                      "message": "dry-run，未修改文件"}
        self._log("ide.fix_errors", {"apply": apply}, r)
        return r

    # ------------------------------------------------------------ 构建
    def build_project(self, mode: str = "device", configuration: str = "Release",
                      signing: Optional[Dict[str, Any]] = None, remote: str = "auto") -> Result:
        r = Result("ide.build_project")
        p = self._require()
        if self.builder is None:
            self.builder = BuildRunner(p)
        res = self.builder.build(mode=mode, signing=signing, configuration=configuration, remote=remote)
        if self.store:
            self.store.log_build(mode, res["status"], res, res.get("log_path"), res.get("ipa"))
        r.data = res
        r.ok = bool(res.get("ok"))
        if res["status"] == "blocked":
            r.set_blocked(res.get("blocked_reason", "缺少 macOS 构建节点"))
        elif not r.ok:
            r.error = {"code": "BUILD_FAILED", "message": res.get("reason", "构建失败"), "detail": {}}
        self._log("ide.build_project", {"mode": mode, "configuration": configuration}, r)
        return r

    def get_build_log(self, build_id: Optional[int] = None) -> Result:
        r = Result("ide.get_build_log")
        p = self._require()
        builds = self.store.builds(20) if self.store else []
        target = None
        if build_id:
            target = next((b for b in builds if b["id"] == build_id), None)
        else:
            target = builds[0] if builds else None
        if not target:
            return self._fail(r, "NO_BUILD", "还没有构建记录", {})
        log_path = target.get("log_path")
        text = Path(log_path).read_text(encoding="utf-8", errors="replace") if log_path and Path(log_path).exists() else ""
        r.data = {**target, "log": text, "log_tail": "\n".join(text.splitlines()[-80:])}
        self._log("ide.get_build_log", {"build_id": build_id}, r)
        return r

    def list_builds(self, limit: int = 20) -> Result:
        r = Result("ide.list_builds")
        self._require()
        r.data = {"builds": self.store.builds(limit) if self.store else []}
        return r

    # ------------------------------------------------------------ 签名 / 导出
    def vault_status(self) -> Result:
        r = Result("ide.vault_status")
        r.data = secure.vault_status()
        self._log("ide.vault_status", {}, r)
        return r

    def add_signing_material(self, name: str, kind: str, source: str, password: str = "") -> Result:
        r = Result("ide.add_signing_material")
        try:
            info = secure.add_item(name, kind, Path(source).expanduser(), password)
            r.data = info
            r.warn("密码已加密保存，不会出现在日志或 API 返回里")
        except IDEAPIError as exc:
            return self._fail(r, exc.code, exc.message, {})
        self._log("ide.add_signing_material", {"name": name, "kind": kind}, r)
        return r

    def prepare_signing(self, certificate: str, profile: str,
                        method: str = "ad-hoc") -> Dict[str, Any]:
        """把证书/描述文件解密到临时目录并做一致性检查（bundle id / 团队 / 有效期）。"""
        p = self._require()
        cert = secure.materialize(certificate, Path(tempfile_dir()) / "cert")
        prof = secure.materialize(profile, Path(tempfile_dir()) / "profile")
        meta = prof.get("meta", {})
        problems: List[str] = []
        if not meta.get("valid_plist"):
            problems.append("描述文件无法解析（可能不是合法的 .mobileprovision）")
        app_id = (meta.get("app_id") or "")
        if app_id and not app_id.endswith("*") and app_id.split(".")[-1] != p.bundle_id:
            wildcard_ok = app_id.rstrip("*").rstrip(".") == ".".join(p.bundle_id.split(".")[:2])
            if not wildcard_ok and not p.bundle_id.startswith(app_id.rstrip("*")):
                problems.append(f"描述文件 App ID ({app_id}) 与项目 Bundle ID ({p.bundle_id}) 不匹配")
        if meta.get("team_id") is None:
            problems.append("描述文件缺少 TeamIdentifier")
        cert_meta = (cert.get("meta", {}).get("certificate") or {})
        if cert_meta.get("error"):
            problems.append(f"证书读取失败: {cert_meta['error']}")
        identity = "Apple Distribution" if method in {"app-store", "ad-hoc"} else "Apple Development"
        return {
            "ok": not problems, "problems": problems,
            "cert_path": cert["path"], "cert_password": cert["password"],
            "profile_path": prof["path"], "profile_name": meta.get("name") or Path(prof["path"]).stem,
            "profile_uuid": meta.get("uuid"), "team_id": meta.get("team_id") or "",
            "identity": identity, "method": method,
            "cleanup": [str(Path(cert["path"]).parent.parent), str(Path(prof["path"]).parent.parent)],
        }

    def sign_app(self, certificate: str, profile: str, method: str = "ad-hoc") -> Result:
        r = Result("ide.sign_app")
        p = self._require()
        plan = self.prepare_signing(certificate, profile, method)
        if not plan["ok"]:
            for path in plan["cleanup"]:
                secure.cleanup_dir(Path(path))
            return self._fail(r, "SIGNING_MISMATCH", "; ".join(plan["problems"]), {"problems": plan["problems"]})
        try:
            signing = {
                "cert_path": plan["cert_path"], "cert_password": plan["cert_password"],
                "profile_path": plan["profile_path"], "profile_name": plan["profile_name"],
                "team_id": plan["team_id"], "identity": plan["identity"], "method": method,
            }
            res = self.builder.build(mode="device", signing=signing, configuration="Release")
            if self.store:
                self.store.log_build("sign+archive", res["status"], res, res.get("log_path"), res.get("ipa"))
            r.data = {"plan": {k: v for k, v in plan.items() if k not in {"cert_path", "cert_password", "profile_path", "cleanup"}},
                      "build": res}
            r.ok = bool(res.get("ok"))
            if res["status"] == "blocked":
                r.set_blocked(res.get("blocked_reason", ""))
            elif not r.ok:
                r.error = {"code": "SIGN_BUILD_FAILED", "message": res.get("reason", ""), "detail": {}}
        finally:
            for path in plan["cleanup"]:
                secure.cleanup_dir(Path(path))
        self._log("ide.sign_app", {"method": method}, r)
        return r

    def export_ipa(self, dest: Optional[str] = None, ipa_path: Optional[str] = None,
                   include: Optional[List[str]] = None) -> Result:
        """导出 IPA + 源码 + 构建日志 + 构建配置 + 错误报告（真实产物，逐个校验）。"""
        r = Result("ide.export_ipa")
        p = self._require()
        try:
            dest_dir = Path(dest).expanduser() if dest else (p.build_dir / f"export-{time.strftime('%Y%m%d-%H%M%S')}")
            dest_dir.mkdir(parents=True, exist_ok=True)
            src_ipa = Path(ipa_path) if ipa_path else None
            if src_ipa is None:
                latest = next((b for b in (self.store.builds(10) if self.store else [])
                               if b.get("artifact")), None)
                if latest:
                    src_ipa = Path(latest["artifact"])
            if src_ipa is None or not src_ipa.exists():
                reason = ("没有可导出的 IPA：尚未在 macOS 节点上完成 archive/export。"
                          "Ubuntu 本地无法生成真正的 iOS 可执行产物，因此不会伪造 .ipa。")
                if self.store:
                    self.store.log_export("blocked", None, p.bundle_id, {"reason": reason})
                r.data = {"exported": False, "reason": reason}
                r.set_blocked(reason)
                r.ok = False
                self._log("ide.export_ipa", {"dest": str(dest_dir)}, r)
                return r

            info = BuildRunner.inspect_ipa(src_ipa)
            final_ipa = dest_dir / ("%s-%s.ipa" % (p.target, info.get("version") or p.marketing_version))
            if src_ipa.resolve() != final_ipa.resolve():
                shutil.copy2(src_ipa, final_ipa)

            # 源码包
            src_zip = dest_dir / f"{p.target}-source.zip"
            with zipfile.ZipFile(src_zip, "w", zipfile.ZIP_DEFLATED) as zf:
                for f in walk_files(p.root):
                    if f == src_zip:
                        continue
                    zf.write(f, p.rel(f))
            # 配置 + 日志 + 错误报告
            (dest_dir / "build-config.json").write_text(json.dumps({
                **p.summary(), "build_settings": p.build_settings(),
                "info_plist": json.loads(json.dumps(p.info_plist_dict(), default=str)),
                "ipa_info": info,
            }, ensure_ascii=False, indent=2), encoding="utf-8")
            latest_build = self.store.last_build() if self.store else None
            if latest_build and latest_build.get("log_path") and Path(latest_build["log_path"]).exists():
                shutil.copy2(latest_build["log_path"], dest_dir / "build.log")
            report = check_project(p, deep=True)
            (dest_dir / "error-report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2),
                                                       encoding="utf-8")
            if self.store:
                self.store.log_export("succeeded", str(final_ipa), p.bundle_id, info)
            r.data = {"exported": True, "ipa": str(final_ipa), "ipa_info": info,
                      "source_zip": str(src_zip),
                      "config": str(dest_dir / "build-config.json"),
                      "log": str(dest_dir / "build.log") if (dest_dir / "build.log").exists() else None,
                      "error_report": str(dest_dir / "error-report.json"),
                      "dir": str(dest_dir)}
            if not info.get("signed"):
                r.warn("该 IPA 未签名（CODE_SIGNING_ALLOWED=NO 构建），不能直接安装到真机")
        except IDEAPIError as exc:
            return self._fail(r, exc.code, exc.message, {})
        self._log("ide.export_ipa", {"dest": dest}, r)
        return r

    # ------------------------------------------------------------ 历史
    def history_log(self, limit: int = 50) -> Result:
        r = Result("ide.history_log")
        self._require()
        r.data = {"entries": self.history.log(limit) if self.history else []}
        self._log("ide.history_log", {"limit": limit}, r)
        return r

    def rollback(self, rev: str, paths: Optional[List[str]] = None) -> Result:
        r = Result("ide.rollback")
        self._require()
        try:
            r.data = self.history.rollback(rev, paths)
        except IDEAPIError as exc:
            return self._fail(r, exc.code, exc.message, {"rev": rev})
        self._log("ide.rollback", {"rev": rev, "paths": paths}, r)
        return r

    def op_log(self, limit: int = 50) -> Result:
        r = Result("ide.op_log")
        self._require()
        r.data = {"ops": self.store.ops(limit) if self.store else []}
        return r

    # ------------------------------------------------------------ 远程节点
    def node_status(self) -> Result:
        r = Result("ide.node_status")
        r.data = node_status()
        self._log("ide.node_status", {}, r)
        return r

    def node_test(self, kind: str = "mac") -> Result:
        r = Result("ide.node_test")
        if kind == "mac":
            r.data = MacNode().probe()
        else:
            r.data = GHABackend().probe()
        r.ok = bool(r.data.get("ok"))
        if not r.ok:
            r.error = {"code": "NODE_UNREACHABLE", "message": r.data.get("reason", ""), "detail": {}}
        self._log("ide.node_test", {"kind": kind}, r)
        return r

    def node_configure(self, mac_host: str = "", mac_user: str = "", mac_port: int = 22,
                       identity: str = "", workdir: str = "~/xas-build",
                       gha_repo: str = "", gha_token: str = "", gha_workflow: str = "",
                       gha_ref: str = "main") -> Result:
        r = Result("ide.node_configure")
        cfg = load_config()
        if mac_host or mac_user:
            cfg["mac_node"] = {"host": mac_host, "user": mac_user, "port": mac_port,
                               "identity": identity, "workdir": workdir}
        if gha_repo or gha_token:
            cfg["gha"] = {**cfg.get("gha", {}), "repo": gha_repo or cfg.get("gha", {}).get("repo", ""),
                          "token": gha_token or cfg.get("gha", {}).get("token", ""),
                          "workflow": gha_workflow or cfg.get("gha", {}).get("workflow", "xas-ios-build.yml"),
                          "ref": gha_ref}
        save_config(cfg)
        r.data = node_status()
        if gha_token:
            r.warn("GitHub token 保存在 ~/.xcode-ai-studio/config.json（0600），不会写入任何日志")
        self._log("ide.node_configure", {"mac_host": mac_host, "gha_repo": gha_repo}, r)
        return r

    def gha_build(self, push: bool = True) -> Result:
        r = Result("ide.gha_build")
        p = self._require()
        cfg = load_config().get("gha") or {}
        backend = GHABackend(cfg)
        if not backend.configured:
            return self._fail(r, "NO_GHA", "未配置 GitHub Actions 后端（repo + token）", {})
        try:
            if push:
                pushed = push_to_github(p, backend.repo, backend.token, branch="xas-build")
                r.data["push"] = pushed
            dispatch = backend.dispatch(p)
            wait = backend.wait_run()
            r.data.update({"dispatch": dispatch, "run": wait})
            if not wait.get("ok"):
                if self.store:
                    self.store.log_build("gha", "failed", r.data)
                return self._fail(r, "GHA_FAILED", wait.get("reason") or f"run 结论: {wait.get('conclusion')}", {})
            ipa = backend.download_artifact(wait["run_id"], p.build_dir / f"gha-{wait['run_id']}")
            if not ipa:
                return self._fail(r, "NO_ARTIFACT", "workflow 成功但没上传 ipa artifact", {})
            r.data["ipa"] = str(ipa)
            if self.store:
                self.store.log_build("gha", "succeeded", r.data, None, str(ipa))
        except IDEAPIError as exc:
            return self._fail(r, exc.code, exc.message, {})
        self._log("ide.gha_build", {"push": push}, r)
        return r

    def write_gha_workflow(self, dest: Optional[str] = None) -> Result:
        r = Result("ide.write_gha_workflow")
        p = self._require()
        if dest:
            target = Path(dest)
            if not target.is_absolute():          # 相对路径按工程根解析，而不是进程 cwd
                target = p.root / target
        else:
            target = p.root / ".github" / "workflows" / "xas-ios-build.yml"
        write_workflow(target, default_target=p.target)
        r.data = {"path": str(target), "default_target": p.target}
        self._log("ide.write_gha_workflow", {}, r)
        return r

    # ------------------------------------------------------------ 通用
    def _fail(self, r: Result, code: str, message: str, params: Dict[str, Any]) -> Result:
        r.fail(code, message)
        if self.store and not r.log_id:
            self._log("", params, r)
        return r

    def call(self, op: str, params: Dict[str, Any]) -> Result:
        """按名字分发 ide.* 调用（RPC/CLI 使用）。"""
        method = op[4:] if op.startswith("ide.") else op
        fn = getattr(self, method, None)
        if fn is None or not callable(fn):
            return Result(op).fail("UNKNOWN_OP", f"未知操作: {op}")
        try:
            return fn(**params)
        except TypeError as exc:
            return Result(op).fail("BAD_PARAMS", f"参数不匹配: {exc}")
        except IDEAPIError as exc:
            return Result(op).fail(exc.code, exc.message)


# ---------------------------------------------------------------- 辅助


def _valid_bundle_id(bid: str) -> bool:
    if not bid or bid.count(".") < 1:
        return False
    return all(part and all(ch.isalnum() or ch in "-_" for ch in part) for part in bid.split("."))


def tempfile_dir() -> Path:
    import tempfile
    return Path(tempfile.mkdtemp(prefix="xas-sign-"))


def _tree(root: Path, project: Project) -> List[Dict[str, Any]]:
    """构造文件树（供 GUI 导航器/AI 使用），跳过 .xas 与隐藏目录。"""
    def walk(d: Path) -> List[Dict[str, Any]]:
        items: List[Dict[str, Any]] = []
        try:
            entries = sorted(d.iterdir(), key=lambda x: (not x.is_dir(), x.name.lower()))
        except PermissionError:
            return items
        for e in entries:
            if e.name.startswith("."):
                continue
            if e.name.endswith(".xcuserdatad"):
                continue
            node: Dict[str, Any] = {"name": e.name, "path": project.rel(e),
                                    "type": "dir" if e.is_dir() else "file"}
            if e.is_dir():
                node["children"] = walk(e)
            else:
                node["size"] = e.stat().st_size
                node["ext"] = e.suffix.lower()
            items.append(node)
        return items
    return walk(root)
