"""JSON Lines RPC 服务：AI 通过 stdin/stdout 或 TCP 长期操作 IDE。

协议（每行一个 JSON）：
  请求  {"id": 1, "method": "ide.create_project", "params": {...}}
  响应  {"id": 1, "result": {...ide 结果...}}
  特殊  {"id": 2, "method": "ide.help"}          → 返回所有可用操作
        {"id": 3, "method": "ide.batch", "params": {"calls": [...]}} → 顺序批量调用
"""
from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any, Dict, Optional

from .core.api import IDE
from .core.project import TEMPLATES
from .core.util import IDEAPIError


HELP = {
    "operations": [
        "ide.create_project(name, dest, bundle_id, template, deployment_target, device_family, version, build_number, overwrite)",
        "ide.open(path)",
        "ide.project_info()",
        "ide.list_tree()",
        "ide.read_file(path)",
        "ide.create_file(path, content, overwrite)",
        "ide.edit_file(path, content | patches=[{find, replace}], create_if_missing)",
        "ide.write_files(files=[{path, content}], overwrite)",
        "ide.delete_file(path, confirm)",
        "ide.restore(trash_path, to)",
        "ide.rename(path, new_name)",
        "ide.create_folder(path)",
        "ide.search_project(query, regex, glob, case_sensitive, limit)",
        "ide.add_asset(image, name, as_icon, as_resource)",
        "ide.list_assets()",
        "ide.configure_app(display_name, bundle_id, version, build_number, deployment_target, device_family, orientations, entitlements, info_extras, extra_settings)",
        "ide.read_info_plist()",
        "ide.read_entitlements()",
        "ide.check_project(deep)",
        "ide.get_build_errors()",
        "ide.fix_errors(apply)",
        "ide.build_project(mode=validate|device, configuration)",
        "ide.get_build_log(build_id)",
        "ide.list_builds(limit)",
        "ide.vault_status()",
        "ide.add_signing_material(name, kind=certificate|profile, source, password)",
        "ide.sign_app(certificate, profile, method)",
        "ide.export_ipa(dest, ipa_path)",
        "ide.history_log(limit)",
        "ide.rollback(rev, paths)",
        "ide.op_log(limit)",
        "ide.node_status()",
        "ide.node_test(kind=mac|gha)",
        "ide.node_configure(mac_host, mac_user, mac_port, identity, workdir, gha_repo, gha_token, gha_workflow, gha_ref)",
        "ide.gha_build(push)",
        "ide.write_gha_workflow(dest)",
        "ide.batch(calls=[{method, params}])",
    ],
    "templates": TEMPLATES,
}


class Server:
    def __init__(self, project: Optional[str] = None):
        self.ide = IDE(actor="rpc")
        if project:
            self.ide.open(project)

    def handle(self, req: Dict[str, Any]) -> Dict[str, Any]:
        rid = req.get("id")
        method = req.get("method") or req.get("op") or ""
        params = req.get("params") or {}
        if not method:
            return {"id": rid, "result": {"ok": False,
                                          "error": {"code": "BAD_REQUEST", "message": "缺少 method"}}}
        if method in {"ide.help", "help"}:
            return {"id": rid, "result": {"ok": True, "data": HELP}}
        if method in {"ide.batch", "batch"}:
            calls = params.get("calls") or []
            results = []
            for call in calls:
                sub = {"id": None, "method": call.get("method", ""), "params": call.get("params", {})}
                results.append(self.handle(sub)["result"])
            ok = all(r.get("ok") for r in results)
            return {"id": rid, "result": {"ok": ok, "op": "ide.batch", "data": {"results": results}}}
        if method in {"ide.ping", "ping"}:
            return {"id": rid, "result": {"ok": True, "op": "ide.ping",
                                          "data": {"project": self.ide.p.target if self.ide.p else None}}}
        if method in {"ide.open", "open"}:
            path = params.get("path") or params.get("project")
            result = self.ide.open(path).to_dict()
            return {"id": rid, "result": result}
        if method == "ide.shutdown" or method == "shutdown":
            return {"id": rid, "result": {"ok": True, "op": "ide.shutdown", "data": {"bye": True}},
                    "_shutdown": True}
        no_project_needed = {
            "ide.create_project", "create_project", "ide.list_projects", "list_projects",
            "ide.node_status", "node_status", "ide.node_test", "node_test",
            "ide.node_configure", "node_configure", "ide.vault_status", "vault_status",
            "ide.add_signing_material", "add_signing_material",
        }
        if self.ide.p is None and method not in no_project_needed:
            return {"id": rid, "result": {"ok": False, "op": method,
                                          "error": {"code": "NO_PROJECT",
                                                    "message": "请先调用 ide.open 或 ide.create_project"}}}
        return {"id": rid, "result": self.ide.call(method, params).to_dict()}


def serve(project: Optional[str] = None, port: Optional[int] = None) -> int:
    srv = Server(project)
    if port:
        import socketserver
        class Handler(socketserver.StreamRequestHandler):
            def handle(self):
                for raw in self.rfile:
                    try:
                        req = json.loads(raw.decode("utf-8"))
                    except json.JSONDecodeError as exc:
                        self.wfile.write((json.dumps({"id": None, "result": {
                            "ok": False, "error": {"code": "BAD_JSON", "message": str(exc)}}}) + "\n").encode())
                        continue
                    out = srv.handle(req)
                    out.pop("_shutdown", None)
                    self.wfile.write((json.dumps(out, ensure_ascii=False) + "\n").encode())
                    self.wfile.flush()
        with socketserver.ThreadingTCPServer(("127.0.0.1", port), Handler) as httpd:
            print(json.dumps({"ok": True, "listening": f"127.0.0.1:{port}"}), flush=True)
            httpd.serve_forever()
        return 0

    print(json.dumps({"ok": True, "ready": True, "project": srv.ide.p.target if srv.ide.p else None,
                      "protocol": "json-lines", "hint": "调用 ide.help 查看全部操作"}), flush=True)
    for raw in sys.stdin:
        raw = raw.strip()
        if not raw:
            continue
        try:
            req = json.loads(raw)
        except json.JSONDecodeError as exc:
            print(json.dumps({"id": None, "result": {"ok": False,
                                                     "error": {"code": "BAD_JSON", "message": str(exc)}}}),
                  flush=True)
            continue
        out = srv.handle(req)
        stop = out.pop("_shutdown", False)
        print(json.dumps(out, ensure_ascii=False), flush=True)
        if stop:
            break
    return 0


if __name__ == "__main__":
    serve(sys.argv[1] if len(sys.argv) > 1 else None)
