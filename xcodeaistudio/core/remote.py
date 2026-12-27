"""远程构建后端：把需要 Apple 官方工具链的步骤交给真正的 macOS 节点执行。

两种后端：
  1. MacNode   —— 通过 SSH 把项目传到 mac，远端执行 xcodebuild archive/exportArchive，产物拉回。
  2. GHABackend —— 把项目推到 GitHub 仓库，用仓库里的 macOS runner workflow 构建，下载 artifact。

两者都只根据真实返回码/产物判定成功，未配置或不可达时返回 blocked，绝不伪造。
"""
from __future__ import annotations

import io
import json
import os
import re
import shlex
import shutil
import subprocess
import tarfile
import tempfile
import time
import urllib.error
import urllib.request
import zipfile
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from .project import Project
from .util import IDEAPIError, read_json, write_json

CONFIG_PATH = Path(os.environ.get("XAS_CONFIG", str(Path.home() / ".xcode-ai-studio" / "config.json")))


# ---------------------------------------------------------------- 配置


def load_config() -> Dict[str, Any]:
    return read_json(CONFIG_PATH, {}) or {}


def save_config(cfg: Dict[str, Any]) -> None:
    write_json(CONFIG_PATH, cfg)
    try:
        os.chmod(CONFIG_PATH, 0o600)
    except Exception:
        pass


def redact(text: str) -> str:
    """把 token / 密码类字符串打码后再进日志。"""
    text = re.sub(r"(x-access-token:|https://)[^@\s]*@", r"\1***@", text)
    text = re.sub(r"(ghp_|github_pat_)[A-Za-z0-9_]+", r"\1***", text)
    return text


def node_status() -> Dict[str, Any]:
    cfg = load_config()
    mac = cfg.get("mac_node") or {}
    gha = cfg.get("gha") or {}
    return {
        "mac_node": {
            "configured": bool(mac.get("host")),
            "host": mac.get("host"),
            "user": mac.get("user"),
            "workdir": mac.get("workdir", "~/xas-build"),
        },
        "github_actions": {
            "configured": bool(gha.get("repo") and gha.get("token")),
            "repo": gha.get("repo"),
            "workflow": gha.get("workflow", "xas-ios-build.yml"),
            "ref": gha.get("ref", "main"),
        },
        "config_path": str(CONFIG_PATH),
    }


# ---------------------------------------------------------------- SSH 基础


class MacNode:
    def __init__(self, cfg: Optional[Dict[str, Any]] = None):
        cfg = cfg or (load_config().get("mac_node") or {})
        self.host = cfg.get("host", "")
        self.user = cfg.get("user", "")
        self.port = int(cfg.get("port", 22) or 22)
        self.identity = cfg.get("identity", "")
        self.workdir = cfg.get("workdir", "~/xas-build")
        self.python = cfg.get("python", "python3")

    @property
    def configured(self) -> bool:
        return bool(self.host)

    def _ssh_base(self) -> List[str]:
        cmd = ["ssh", "-o", "BatchMode=yes", "-o", "StrictHostKeyChecking=accept-new",
               "-o", "ConnectTimeout=15", "-p", str(self.port)]
        if self.identity:
            cmd += ["-i", self.identity]
        target = f"{self.user}@{self.host}" if self.user else self.host
        cmd.append(target)
        return cmd

    def run(self, remote_cmd: str, timeout: int = 120) -> Tuple[int, str, str]:
        proc = subprocess.run(self._ssh_base() + [remote_cmd], capture_output=True, text=True, timeout=timeout)
        return proc.returncode, proc.stdout, proc.stderr

    def probe(self) -> Dict[str, Any]:
        """真实探测节点：系统版本 + Xcode 版本 + 可用 SDK。"""
        if not self.configured:
            return {"ok": False, "configured": False,
                    "reason": "未配置 macOS 构建节点（config.json 里 mac_node.host 为空）"}
        try:
            code, out, err = self.run("sw_vers; echo '---'; xcodebuild -version; echo '---'; "
                                      "xcodebuild -showsdks 2>/dev/null | grep -i iphoneos | tail -3", timeout=60)
        except FileNotFoundError:
            return {"ok": False, "configured": True, "reason": "本机没有 ssh 客户端"}
        except subprocess.TimeoutExpired:
            return {"ok": False, "configured": True, "reason": "SSH 连接超时"}
        return {"ok": code == 0, "configured": True, "exit_code": code,
                "output": redact(out.strip())[:4000], "stderr": redact(err.strip())[:2000]}


# ---------------------------------------------------------------- 打包/传输


def make_tarball(project: Project) -> bytes:
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as tar:
        for path in sorted(project.root.rglob("*")):
            rel = path.relative_to(project.root)
            if rel.parts[0] == ".xas":
                continue
            if any(p.startswith(".git") for p in rel.parts):
                continue
            tar.add(str(path), arcname=str(rel))
    return buf.getvalue()


def export_options_plist(method: str, team_id: str = "", bundle_id: str = "",
                         profile_name: str = "", signing_cert: str = "") -> str:
    """生成 exportOptions.plist（XML）。method: app-store / ad-hoc / development / enterprise。"""
    entries = [f"\t<key>method</key>\n\t<string>{method}</string>",
               "\t<key>signingStyle</key>\n\t<string>manual</string>",
               "\t<key>stripSwiftSymbols</key>\n\t<true/>",
               "\t<key>compileBitcode</key>\n\t<false/>",
               "\t<key>destination</key>\n\t<string>export</string>"]
    if team_id:
        entries.insert(0, f"\t<key>teamID</key>\n\t<string>{team_id}</string>")
    if profile_name:
        entries.append(f"\t<key>provisioningProfiles</key>\n\t<dict>\n\t\t<key>{bundle_id}</key>\n"
                       f"\t\t<string>{profile_name}</string>\n\t</dict>")
    body = "\n".join(entries)
    return f"""<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
{body}
</dict>
</plist>
"""


def signing_commands() -> str:
    """远端辅助脚本：把 p12 导入临时 keychain 并安装描述文件（构建结束清理）。"""
    return r"""
set -e
WORK="$1"
KEYCHAIN="$WORK/xas-signing.keychain-db"
KEYCHAIN_PASS="$(openssl rand -hex 16)"
security delete-keychain "$KEYCHAIN" 2>/dev/null || true
security create-keychain -p "$KEYCHAIN_PASS" "$KEYCHAIN"
security set-keychain-settings -lut 3600 "$KEYCHAIN"
security unlock-keychain -p "$KEYCHAIN_PASS" "$KEYCHAIN"
if [ -f "$WORK/cert.p12" ]; then
  security import "$WORK/cert.p12" -k "$KEYCHAIN" -P "$XAS_P12_PASSWORD" -T /usr/bin/codesign -T /usr/bin/xcodebuild
  security set-key-partition-list -S apple-tool:,apple:,codesign: -s -k "$KEYCHAIN_PASS" "$KEYCHAIN" >/dev/null
  security list-keychains -d user -s "$KEYCHAIN" $(security list-keychains -d user | tr -d '"')
fi
if [ -f "$WORK/profile.mobileprovision" ]; then
  mkdir -p "$HOME/Library/MobileDevice/Provisioning Profiles"
  UUID=$(/usr/libexec/PlistBuddy -c 'Print UUID' /dev/stdin <<< "$(security cms -D -i "$WORK/profile.mobileprovision")")
  cp "$WORK/profile.mobileprovision" "$HOME/Library/MobileDevice/Provisioning Profiles/$UUID.mobileprovision"
  echo "PROFILE_UUID=$UUID"
fi
echo "SIGNING_READY"
"""


# ---------------------------------------------------------------- 构建执行


def build_on_mac_node(project: Project, mode: str, log_path: Path,
                      signing: Optional[Dict[str, Any]] = None,
                      configuration: str = "Release") -> Dict[str, Any]:
    """在真实 macOS 节点上执行 archive + exportArchive，返回真实结果。"""
    node = MacNode()
    if not node.configured:
        raise IDEAPIError("NO_MAC_NODE",
                          "未配置 macOS 构建节点：Ubuntu 上没有 iOS SDK 与 xcodebuild，无法产出真正的 IPA")
    logs: List[str] = []

    def log(line: str) -> None:
        logs.append(line)

    log(f"[xas] 目标节点: {node.user}@{node.host}:{node.port}  workdir={node.workdir}")
    log_path.parent.mkdir(parents=True, exist_ok=True)
    started = time.time()
    work = f"{node.workdir}/xas-{project.target}-{int(time.time())}"

    # 1. 传源码
    tarball = make_tarball(project)
    log(f"[xas] 源码包 {len(tarball)/1024:.1f} KB → 远端 {work}")
    code, out, err = node.run(f"mkdir -p {shlex.quote(work)}/src", timeout=60)
    if code != 0:
        raise IDEAPIError("SSH_FAIL", f"无法在节点创建工作目录: {err.strip()[:300]}")
    push = subprocess.run(node._ssh_base() + [f"tar -xzf - -C {shlex.quote(work)}/src"],
                          input=tarball, capture_output=True)
    if push.returncode != 0:
        raise IDEAPIError("TRANSFER_FAIL", "源码传输到节点失败")

    # 2. 签名材料
    signing = signing or {}
    if signing.get("cert_path") or signing.get("profile_path"):
        log("[xas] 上传签名材料到临时目录（不落日志）")
        mk = f"{work}/signing"
        node.run(f"mkdir -p {shlex.quote(mk)}")
        for local_key, remote_name in (("cert_path", "cert.p12"), ("profile_path", "profile.mobileprovision")):
            src = signing.get(local_key)
            if src and Path(src).exists():
                subprocess.run(node._ssh_base() + [f"cat > {shlex.quote(mk + '/' + remote_name)}"],
                               input=Path(src).read_bytes(), capture_output=True)

    # 3. archive
    proj_arg = f"-project {shlex.quote(project.target + '.xcodeproj')}"
    archive = f"{work}/build/{project.target}.xcarchive"
    sign_args = ""
    if signing.get("cert_path"):
        sign_args = ("CODE_SIGN_STYLE=Manual "
                     f"CODE_SIGN_IDENTITY={shlex.quote(signing.get('identity', 'Apple Distribution'))} ")
        if signing.get("team_id"):
            sign_args += f"DEVELOPMENT_TEAM={shlex.quote(signing['team_id'])} "
        if signing.get("profile_name"):
            sign_args += f"PROVISIONING_PROFILE_SPECIFIER={shlex.quote(signing['profile_name'])} "
    else:
        sign_args = "CODE_SIGNING_ALLOWED=NO CODE_SIGNING_REQUIRED=NO "
        log("[xas] 未提供证书 → 以未签名方式构建（产物不可直接安装，仅供验证编译）")

    archive_cmd = (
        f"cd {shlex.quote(work)}/src && "
        f"xcodebuild {proj_arg} -scheme {shlex.quote(project.target)} -configuration {configuration} "
        f"-sdk iphoneos -destination 'generic/platform=iOS' -archivePath {shlex.quote(archive)} "
        f"{sign_args}archive"
    )
    log(f"[xas] xcodebuild archive ...")
    env_prefix = ""
    if signing.get("cert_path"):
        setup = f"{work}/xas-setup.sh"
        node.run(f"cat > {shlex.quote(setup)} <<'XAS_EOF'\n{signing_commands()}\nXAS_EOF\nchmod +x {shlex.quote(setup)}")
        env_prefix = (f"XAS_P12_PASSWORD={shlex.quote(signing.get('cert_password', ''))} "
                      f"bash {shlex.quote(setup)} {shlex.quote(work + '/signing')} && ")
    code, out, err = node.run(env_prefix + archive_cmd, timeout=2400)
    combined = redact(out + "\n" + err)
    log(combined)
    if code != 0 or "** ARCHIVE SUCCEEDED **" not in out:
        log_path.write_text("\n".join(logs), encoding="utf-8")
        return {"ok": False, "stage": "archive", "exit_code": code,
                "reason": "xcodebuild archive 失败，详见构建日志", "log_path": str(log_path),
                "duration_s": round(time.time() - started, 1)}

    # 4. exportArchive → ipa
    method = (signing or {}).get("method", "ad-hoc")
    eo = export_options_plist(method, signing.get("team_id", ""), project.bundle_id,
                              signing.get("profile_name", ""), signing.get("identity", ""))
    eo_path = f"{work}/ExportOptions.plist"
    subprocess.run(node._ssh_base() + [f"cat > {shlex.quote(eo_path)}"], input=eo.encode(),
                   capture_output=True)
    export_dir = f"{work}/build/export"
    code, out, err = node.run(
        f"cd {shlex.quote(work)}/src && xcodebuild -exportArchive -archivePath {shlex.quote(archive)} "
        f"-exportOptionsPlist {shlex.quote(eo_path)} -exportPath {shlex.quote(export_dir)} "
        f"-allowProvisioningUpdates", timeout=1800)
    combined = redact(out + "\n" + err)
    log(combined)
    log_path.write_text("\n".join(logs), encoding="utf-8")
    if code != 0 or "** EXPORT SUCCEEDED **" not in out:
        return {"ok": False, "stage": "export", "exit_code": code,
                "reason": "xcodebuild -exportArchive 失败（多为证书/描述文件不匹配）",
                "log_path": str(log_path), "duration_s": round(time.time() - started, 1)}

    # 5. 取回产物
    local_out = project.build_dir / f"{project.target}-{time.strftime('%Y%m%d-%H%M%S')}"
    local_out.mkdir(parents=True, exist_ok=True)
    remote_list, _, _ = node.run(f"ls -1 {shlex.quote(export_dir)}")
    ipa_remote = None
    for line in remote_list.splitlines():
        if line.strip().endswith(".ipa"):
            ipa_remote = f"{export_dir}/{line.strip()}"
            break
    if not ipa_remote:
        return {"ok": False, "stage": "collect", "reason": "远端没有找到 .ipa 产物", "log_path": str(log_path)}

    local_ipa = local_out / Path(ipa_remote).name
    fetch = subprocess.run(node._ssh_base() + [f"cat {shlex.quote(ipa_remote)}"], capture_output=True)
    if fetch.returncode != 0 or not fetch.stdout[:4] == b"PK\x03\x04":
        return {"ok": False, "stage": "collect", "reason": "IPA 下载失败或文件损坏", "log_path": str(log_path)}
    local_ipa.write_bytes(fetch.stdout)
    log(f"[xas] IPA 已取回: {local_ipa} ({local_ipa.stat().st_size} bytes)")
    log_path.write_text("\n".join(logs), encoding="utf-8")
    node.run(f"rm -rf {shlex.quote(work)}")
    return {"ok": True, "stage": "done", "ipa": str(local_ipa), "mode": mode,
            "configuration": configuration, "node": f"{node.user}@{node.host}",
            "log_path": str(log_path), "duration_s": round(time.time() - started, 1),
            "verified": {"ipa_zip_header": True, "archive_succeeded": True, "export_succeeded": True}}


# ---------------------------------------------------------------- GitHub Actions


class GHABackend:
    API = "https://api.github.com"

    def __init__(self, cfg: Optional[Dict[str, Any]] = None):
        cfg = cfg or (load_config().get("gha") or {})
        self.repo = cfg.get("repo", "")
        self.token = cfg.get("token", "") or os.environ.get("GITHUB_TOKEN", "")
        self.workflow = cfg.get("workflow", "xas-ios-build.yml")
        self.ref = cfg.get("ref", "main")

    @property
    def configured(self) -> bool:
        return bool(self.repo and self.token)

    def _req(self, method: str, path: str, payload: Optional[Dict] = None,
             raw: bool = False) -> Any:
        url = path if path.startswith("http") else f"{self.API}{path}"
        data = json.dumps(payload).encode() if payload is not None else None
        req = urllib.request.Request(url, data=data, method=method)
        req.add_header("Authorization", f"Bearer {self.token}")
        req.add_header("Accept", "application/vnd.github+json")
        req.add_header("X-GitHub-Api-Version", "2022-11-28")
        if data:
            req.add_header("Content-Type", "application/json")
        with urllib.request.urlopen(req, timeout=60) as resp:
            body = resp.read()
            return body if raw else json.loads(body or b"{}")

    def probe(self) -> Dict[str, Any]:
        if not self.configured:
            return {"ok": False, "configured": False,
                    "reason": "未配置 GitHub Actions 后端（repo/token 缺失）"}
        try:
            info = self._req("GET", f"/repos/{self.repo}")
            wf = self._req("GET", f"/repos/{self.repo}/actions/workflows")
            names = [w.get("path", "") for w in wf.get("workflows", [])]
            has = any(self.workflow in n for n in names)
            return {"ok": True, "configured": True, "repo": info.get("full_name"),
                    "private": info.get("private"), "workflow_present": has,
                    "workflows": names[:10]}
        except urllib.error.HTTPError as exc:
            return {"ok": False, "configured": True,
                    "reason": f"GitHub API {exc.code}: {redact(exc.read().decode(errors='replace'))[:300]}"}
        except Exception as exc:
            return {"ok": False, "configured": True, "reason": f"网络错误: {exc}"}

    def dispatch(self, project: Project, inputs: Optional[Dict[str, str]] = None) -> Dict[str, Any]:
        if not self.configured:
            raise IDEAPIError("NO_GHA", "未配置 GitHub Actions 后端")
        payload = {"ref": self.ref,
                   "inputs": {"target": project.target, "bundle_id": project.bundle_id,
                              **(inputs or {})}}
        self._req("POST", f"/repos/{self.repo}/actions/workflows/{self.workflow}/dispatches", payload)
        return {"dispatched": True, "workflow": self.workflow, "ref": self.ref}

    def wait_run(self, timeout_s: int = 2400, poll: int = 15) -> Dict[str, Any]:
        """找到刚触发的 run 并轮询到结束，返回真实状态。"""
        if not self.configured:
            raise IDEAPIError("NO_GHA", "未配置 GitHub Actions 后端")
        started = time.time()
        run_id = None
        while time.time() - started < 120 and run_id is None:
            runs = self._req("GET", f"/repos/{self.repo}/actions/workflows/{self.workflow}/runs?per_page=5")
            for r in runs.get("workflow_runs", []):
                if r.get("event") == "workflow_dispatch":
                    run_id = r["id"]
                    break
            if run_id is None:
                time.sleep(poll)
        if run_id is None:
            return {"ok": False, "reason": "未能定位到 workflow run（可能没有触发成功）"}
        while time.time() - started < timeout_s:
            run = self._req("GET", f"/repos/{self.repo}/actions/runs/{run_id}")
            if run.get("status") == "completed":
                return {"ok": run.get("conclusion") == "success", "run_id": run_id,
                        "conclusion": run.get("conclusion"), "html_url": run.get("html_url"),
                        "duration_s": round(time.time() - started, 1)}
            time.sleep(poll)
        return {"ok": False, "run_id": run_id, "reason": "等待超时", "html_url": None}

    def download_artifact(self, run_id: int, dest_dir: Path) -> Optional[Path]:
        arts = self._req("GET", f"/repos/{self.repo}/actions/runs/{run_id}/artifacts")
        for art in arts.get("artifacts", []):
            if not art.get("name", "").lower().startswith("ipa"):
                continue
            blob = self._req("GET", f"/repos/{self.repo}/actions/artifacts/{art['id']}/zip", raw=True)
            dest_dir.mkdir(parents=True, exist_ok=True)
            zpath = dest_dir / "artifact.zip"
            zpath.write_bytes(blob)
            with zipfile.ZipFile(zpath) as zf:
                for name in zf.namelist():
                    if name.endswith(".ipa"):
                        out = dest_dir / Path(name).name
                        out.write_bytes(zf.read(name))
                        return out
        return None


GHA_WORKFLOW = """name: XAS iOS Build
on:
  workflow_dispatch:
    inputs:
      target:
        description: Xcode target / scheme name
        required: true
        default: App
      bundle_id:
        description: Bundle Identifier
        required: false
jobs:
  build:
    runs-on: macos-14
    steps:
      - uses: actions/checkout@v4
      - name: Show Xcode
        run: xcodebuild -version
      - name: Build (unsigned)
        run: |
          set -o pipefail
          xcodebuild -project "${{ inputs.target }}.xcodeproj" \\
                     -scheme "${{ inputs.target }}" \\
                     -configuration Release \\
                     -sdk iphoneos \\
                     -destination 'generic/platform=iOS' \\
                     -archivePath "$RUNNER_TEMP/${{ inputs.target }}.xcarchive" \\
                     CODE_SIGNING_ALLOWED=NO CODE_SIGNING_REQUIRED=NO \\
                     CODE_SIGN_IDENTITY="" \\
                     archive | xcpretty || xcodebuild -project "${{ inputs.target }}.xcodeproj" \\
                     -scheme "${{ inputs.target }}" -configuration Release -sdk iphoneos \\
                     -archivePath "$RUNNER_TEMP/${{ inputs.target }}.xcarchive" \\
                     CODE_SIGNING_ALLOWED=NO archive
      - name: Package unsigned ipa
        run: |
          APP="$RUNNER_TEMP/${{ inputs.target }}.xcarchive/Products/Applications/${{ inputs.target }}.app"
          mkdir -p "$RUNNER_TEMP/Payload"
          cp -R "$APP" "$RUNNER_TEMP/Payload/"
          cd "$RUNNER_TEMP" && zip -qry "ipa-${{ inputs.target }}.ipa" Payload
      - uses: actions/upload-artifact@v4
        with:
          name: ipa
          path: ${{ runner.temp }}/ipa-*.ipa
"""


def write_workflow(dest: Path, default_target: str = "App") -> Path:
    """生成 GHA 工作流；default_target 用工程真实 target 名，省得手动填错。"""
    dest = Path(dest)
    dest.parent.mkdir(parents=True, exist_ok=True)
    text = GHA_WORKFLOW.replace("        default: App\n", f"        default: {default_target}\n")
    dest.write_text(text, encoding="utf-8")
    return dest


def push_to_github(project: Project, repo: str, token: str, branch: str = "xas-build") -> Dict[str, Any]:
    """把项目源码推到 GitHub 仓库的独立分支（token 只出现在命令参数里，日志已打码）。"""
    if not shutil.which("git"):
        raise IDEAPIError("NO_GIT", "缺少 git")
    tmp = Path(tempfile.mkdtemp(prefix="xas-push-"))
    try:
        for item in project.root.iterdir():
            if item.name == ".xas":
                continue
            target = tmp / item.name
            if item.is_dir():
                shutil.copytree(item, target)
            else:
                shutil.copy2(item, target)
        wf = tmp / ".github" / "workflows" / "xas-ios-build.yml"
        write_workflow(wf)
        env = dict(os.environ, GIT_AUTHOR_NAME="Xcode AI Studio", GIT_AUTHOR_EMAIL="ide@xas.local",
                   GIT_COMMITTER_NAME="Xcode AI Studio", GIT_COMMITTER_EMAIL="ide@xas.local")
        script = [
            ["git", "init", "-q", "-b", branch],
            ["git", "add", "-A"],
            ["git", "commit", "-q", "-m", f"XAS build: {project.target} {time.strftime('%F %T')}"],
            ["git", "push", "-q", "-f", f"https://x-access-token:{token}@github.com/{repo}.git", branch],
        ]
        for cmd in script:
            proc = subprocess.run(cmd, cwd=str(tmp), capture_output=True, text=True, env=env, timeout=300)
            if proc.returncode != 0:
                raise IDEAPIError("PUSH_FAIL", redact(proc.stderr.strip())[:500])
        return {"branch": branch, "repo": repo}
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
