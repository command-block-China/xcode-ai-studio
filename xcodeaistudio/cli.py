"""命令行入口 xas：同时是 AI 的 JSON API 客户端。

用法速查：
  xas create  --name "AI Studio Test" --dest ./examples/AIStudioTest --template universal-app
  xas check   [--deep]
  xas build   [--mode validate|device]
  xas export  [--dest DIR]
  xas api '{"op":"ide.check_project","params":{}}'
  xas serve                     # JSON Lines RPC，供 AI 长期会话使用
所有命令都支持 --json（默认），返回值即 ide.* 的结构化结果。
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

from .core.api import IDE
from .core.project import Project
from .core.util import IDEAPIError


def _print(result, as_json: bool = True, quiet: bool = False) -> int:
    payload = result.to_dict() if hasattr(result, "to_dict") else result
    if quiet:
        return 0 if payload.get("ok") else 1
    if as_json:
        print(json.dumps(payload, ensure_ascii=False, indent=2))
    else:
        ok = payload.get("ok")
        print(f"{'✓' if ok else '✗'} {payload.get('op')} ({payload.get('duration_ms')}ms)")
        if payload.get("blocked"):
            print(f"  BLOCKED: {payload.get('blocked_reason')}")
        if payload.get("error"):
            print(f"  错误: {payload['error']['code']} — {payload['error']['message']}")
        data = payload.get("data") or {}
        shown = False
        for k in ("status", "error_count", "warning_count", "ipa", "path"):
            if k in data:
                print(f"  {k}: {data[k]}")
                shown = True
        if not shown and data:
            print(json.dumps(data, ensure_ascii=False, indent=2))
    return 0 if payload.get("ok") else 1


def _ide_for(args) -> IDE:
    ide = IDE(actor="cli")
    proj = getattr(args, "project", None) or os.environ.get("XAS_PROJECT")
    if proj:
        ide.open(proj)
    else:
        cur = Path.cwd()
        for cand in [cur, *cur.parents]:
            if (cand / "project.xas.json").exists():
                ide.open(cand)
                break
    return ide


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(prog="xas", description="Xcode AI Studio CLI / AI API")
    ap.add_argument("--project", help="项目目录（默认自动向上查找 project.xas.json）")
    ap.add_argument("--human", action="store_true", help="人类可读输出（默认 JSON）")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("create", help="创建项目")
    p.add_argument("--name", required=True)
    p.add_argument("--dest", required=True)
    p.add_argument("--bundle-id", default="")
    p.add_argument("--template", default="swiftui-blank")
    p.add_argument("--ios", default="16.0")
    p.add_argument("--family", default=None)
    p.add_argument("--version", default="1.0.0")
    p.add_argument("--build-number", default="1")
    p.add_argument("--overwrite", action="store_true")

    p = sub.add_parser("info", help="项目信息")
    p = sub.add_parser("tree", help="文件树")
    p = sub.add_parser("check", help="静态检查")
    p.add_argument("--shallow", action="store_true")
    p = sub.add_parser("fix", help="自动修复")
    p.add_argument("--dry-run", action="store_true")
    p = sub.add_parser("build", help="构建")
    p.add_argument("--mode", default="validate", choices=["validate", "device", "simulator"])
    p.add_argument("--configuration", default="Release")
    p.add_argument("--cert", help="保险库里的证书名")
    p.add_argument("--profile", help="保险库里的描述文件名")
    p.add_argument("--method", default="ad-hoc", choices=["app-store", "ad-hoc", "development", "enterprise"])
    p = sub.add_parser("export", help="导出 IPA 包")
    p.add_argument("--dest", default=None)
    p.add_argument("--ipa", default=None)

    p = sub.add_parser("read", help="读文件")
    p.add_argument("path")
    p = sub.add_parser("write", help="写文件（--content 或 --file）")
    p.add_argument("path")
    p.add_argument("--content", default=None)
    p.add_argument("--file", default=None)
    p.add_argument("--overwrite", action="store_true")
    p = sub.add_parser("delete", help="删除（进回收站）")
    p.add_argument("path")
    p = sub.add_parser("search", help="跨文件搜索")
    p.add_argument("query")
    p.add_argument("--regex", action="store_true")
    p.add_argument("--glob", default="")

    p = sub.add_parser("node", help="远程构建节点")
    p.add_argument("action", choices=["status", "test", "config"])
    p.add_argument("--kind", default="mac", choices=["mac", "gha"])
    p.add_argument("--host", default="")
    p.add_argument("--user", default="")
    p.add_argument("--port", type=int, default=22)
    p.add_argument("--identity", default="")
    p.add_argument("--workdir", default="~/xas-build")
    p.add_argument("--repo", default="")
    p.add_argument("--token", default="")
    p.add_argument("--workflow", default="")
    p.add_argument("--ref", default="main")

    p = sub.add_parser("vault", help="签名材料保险库")
    p.add_argument("action", choices=["status", "list", "add"])
    p.add_argument("--name", default="")
    p.add_argument("--kind", default="certificate", choices=["certificate", "profile"])
    p.add_argument("--source", default="")
    p.add_argument("--password", default="")

    p = sub.add_parser("history", help="版本历史")
    p.add_argument("--limit", type=int, default=20)
    p = sub.add_parser("rollback", help="回滚")
    p.add_argument("rev")
    p.add_argument("--paths", nargs="*", default=None)
    p = sub.add_parser("logs", help="操作日志")
    p.add_argument("--limit", type=int, default=20)
    p = sub.add_parser("builds", help="构建记录")
    p.add_argument("--limit", type=int, default=10)

    p = sub.add_parser("doctor", help="检查运行环境与依赖")
    p = sub.add_parser("api", help="直接调用 ide.* 接口（JSON）")
    p.add_argument("payload")
    p = sub.add_parser("serve", help="JSON Lines RPC 服务")
    p.add_argument("--project", default=None)
    return ap


def _normalize_argv(argv):
    """允许 --human / --project 出现在子命令之后（argparse 默认只吃全局位置）。"""
    argv = list(argv)
    head, rest = [], []
    i = 0
    while i < len(argv):
        tok = argv[i]
        if tok == "--human":
            head.append(tok)
        elif tok == "--project" and i + 1 < len(argv):
            head.extend([tok, argv[i + 1]])
            i += 1
        elif tok.startswith("--project="):
            head.append(tok)
        else:
            rest.append(tok)
        i += 1
    return head + rest


def main(argv=None) -> int:
    import sys as _sys
    args = build_parser().parse_args(_normalize_argv(argv if argv is not None else _sys.argv[1:]))
    as_json = not args.human

    if args.cmd == "doctor":
        from .doctor import run_doctor
        return run_doctor(as_json)

    if args.cmd == "serve":
        from .server import serve
        return serve(args.project)

    if args.cmd == "create":
        ide = IDE(actor="cli")
        r = ide.create_project(args.name, args.dest, bundle_id=args.bundle_id,
                               template=args.template, deployment_target=args.ios,
                               device_family=args.family, version=args.version,
                               build_number=args.build_number, overwrite=args.overwrite)
        return _print(r, as_json)

    if args.cmd == "node" and args.action == "config":
        ide = IDE(actor="cli")
        r = ide.node_configure(mac_host=args.host, mac_user=args.user, mac_port=args.port,
                               identity=args.identity, workdir=args.workdir,
                               gha_repo=args.repo, gha_token=args.token,
                               gha_workflow=args.workflow, gha_ref=args.ref)
        return _print(r, as_json)

    if args.cmd == "vault" and args.action == "add":
        ide = IDE(actor="cli")
        r = ide.add_signing_material(args.name, args.kind, args.source, args.password)
        return _print(r, as_json)

    ide = _ide_for(args)
    # 这些 ide.* 方法本身不需要已打开的工程（建工程/开工程/节点与保险库配置/自检）
    projectless = {
        "create_project", "open_project", "project_info", "node_status", "node_test",
        "node_configure", "vault_status", "vault_list", "add_signing_material", "help",
    }
    api_op = ""
    if args.cmd == "api":
        try:
            payload_probe = json.loads(args.payload)
            api_op = (payload_probe.get("op") or payload_probe.get("method", "")).replace("ide.", "")
        except Exception:
            api_op = ""
    if (args.cmd not in {"create", "node", "vault"} and ide.p is None
            and api_op not in projectless):
        print(json.dumps({"ok": False, "error": {"code": "NO_PROJECT",
                                                 "message": "未找到项目，请用 --project 指定或进入项目目录"}},
                         ensure_ascii=False, indent=2))
        return 2

    if args.cmd == "info":
        return _print(ide.project_info(), as_json)
    if args.cmd == "tree":
        return _print(ide.list_tree(), as_json)
    if args.cmd == "check":
        r = ide.check_project(deep=not args.shallow)
        if not as_json and r.data:
            for it in r.data["issues"]:
                print(f"{it['file']}:{it['line']}:{it['column']} {it['severity']} {it['code']} {it['message']}")
            print(f"— {r.data['error_count']} errors, {r.data['warning_count']} warnings ({r.data['engine']})")
        return _print(r, as_json)
    if args.cmd == "fix":
        return _print(ide.fix_errors(apply=not args.dry_run), as_json)
    if args.cmd == "build":
        signing = None
        if args.cert and args.profile:
            signing = {"certificate": args.cert, "profile": args.profile, "method": args.method}
        if signing:
            r = ide.sign_app(signing["certificate"], signing["profile"], signing["method"])
        else:
            r = ide.build_project(mode=args.mode, configuration=args.configuration)
        return _print(r, as_json)
    if args.cmd == "export":
        return _print(ide.export_ipa(dest=args.dest, ipa_path=args.ipa), as_json)
    if args.cmd == "read":
        return _print(ide.read_file(args.path), as_json)
    if args.cmd == "write":
        content = args.content
        if args.file:
            content = Path(args.file).read_text(encoding="utf-8")
        if content is None:
            print("需要 --content 或 --file")
            return 2
        return _print(ide.create_file(args.path, content, overwrite=args.overwrite), as_json)
    if args.cmd == "delete":
        return _print(ide.delete_file(args.path, confirm=True), as_json)
    if args.cmd == "search":
        return _print(ide.search_project(args.query, regex=args.regex, glob=args.glob), as_json)
    if args.cmd == "node":
        if args.action == "status":
            return _print(ide.node_status(), as_json)
        return _print(ide.node_test(args.kind), as_json)
    if args.cmd == "vault":
        if args.action == "status":
            return _print(ide.vault_status(), as_json)
        r = ide.vault_status()
        print(json.dumps(r.data, ensure_ascii=False, indent=2))
        return 0
    if args.cmd == "history":
        return _print(ide.history_log(args.limit), as_json)
    if args.cmd == "rollback":
        return _print(ide.rollback(args.rev, args.paths), as_json)
    if args.cmd == "logs":
        return _print(ide.op_log(args.limit), as_json)
    if args.cmd == "builds":
        return _print(ide.list_builds(args.limit), as_json)
    if args.cmd == "api":
        try:
            payload = json.loads(args.payload)
        except json.JSONDecodeError as exc:
            print(json.dumps({"ok": False, "error": {"code": "BAD_JSON", "message": str(exc)}}))
            return 2
        op = payload.get("op") or payload.get("method", "")
        r = ide.call(op, payload.get("params", {}))
        return _print(r, as_json)
    return 2


if __name__ == "__main__":
    sys.exit(main())
