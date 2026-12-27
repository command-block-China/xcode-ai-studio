"""端到端测试：真实跑一遍 ide.* 全部关键接口（不需要 macOS）。

运行：python3 -m unittest discover -s tests -v   或   python3 tests/test_all.py
"""
from __future__ import annotations

import json
import os
import plistlib
import shutil
import sys
import tempfile
import time
import unittest
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from xcodeaistudio.core.api import IDE                      # noqa: E402
from xcodeaistudio.core.build import BuildRunner            # noqa: E402
from xcodeaistudio.core.pbxproj import validate_pbxproj     # noqa: E402
from xcodeaistudio.core.swiftcheck import toolchain_info    # noqa: E402


class BaseCase(unittest.TestCase):
    """每个用例都用一个全新的项目目录，避免用例之间互相污染。"""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="xas-test-"))
        self.ide = IDE(actor="test")
        r = self.ide.create_project("Test App", self.tmp / "TestApp",
                                    bundle_id="com.xas.testapp", template="universal-app")
        assert r.ok, r.error

    def tearDown(self):
        self.ide.close()
        shutil.rmtree(self.tmp, ignore_errors=True)


class TestProject(BaseCase):
    def test_project_structure(self):
        p = self.ide.p
        self.assertTrue(p.meta_path.exists())
        self.assertTrue(p.pbxproj.exists())
        self.assertTrue(p.scheme.exists())
        self.assertTrue(p.info_plist.exists())
        self.assertTrue(p.entitlements.exists())
        self.assertTrue((p.assets / "Contents.json").exists())
        ok, problems = validate_pbxproj(p.pbxproj)
        self.assertTrue(ok, problems)

    def test_info_plist_content(self):
        info = self.ide.read_info_plist().data["plist"]
        self.assertEqual(info["CFBundleIdentifier"], "$(PRODUCT_BUNDLE_IDENTIFIER)")
        self.assertIn("UILaunchScreen", info)
        self.assertEqual(info["CFBundleDisplayName"], "Test App")

    def test_templates_all_create(self):
        for tpl in ("swiftui-blank", "uikit-app", "ipad-app", "iphone-app",
                    "universal-app", "webview-app", "local-tool"):
            dest = self.tmp / "tpl" / tpl
            r = self.ide.create_project(f"Tpl {tpl}", dest, bundle_id=f"com.xas.{tpl.replace('-', '')}",
                                        template=tpl)
            self.assertTrue(r.ok, f"{tpl}: {r.error}")
            swifts = list((dest / self.ide.p.target).glob("*.swift"))
            self.assertGreaterEqual(len(swifts), 1)
            check = self.ide.check_project(deep=False)
            self.assertEqual(check.data["error_count"], 0, f"{tpl} 有语法错误: {check.data['issues'][:3]}")
        self.ide.open(str(self.tmp / "TestApp"))


class TestFiles(BaseCase):
    def test_write_read_patch(self):
        r = self.ide.create_file("Test_App/Extra.swift", "import SwiftUI\n\nstruct Extra: View {\n    var body: some View { Text(\"A\") }\n}\n")
        self.assertTrue(r.ok)
        read = self.ide.read_file("Test_App/Extra.swift")
        self.assertIn("struct Extra", read.data["content"])
        patch = self.ide.edit_file("Test_App/Extra.swift",
                                   patches=[{"find": 'Text("A")', "replace": 'Text("B")'}])
        self.assertTrue(patch.ok)
        self.assertIn('Text("B")', self.ide.read_file("Test_App/Extra.swift").data["content"])
        self.assertEqual(patch.data["patches_applied"], 1)

    def test_patch_miss_is_reported(self):
        self.ide.create_file("Test_App/Extra.swift", "import SwiftUI\n")
        r = self.ide.edit_file("Test_App/Extra.swift", patches=[{"find": "不存在的锚点", "replace": "x"}])
        self.assertFalse(r.ok)
        self.assertEqual(r.error["code"], "PATCH_MISS")

    def test_path_escape_blocked(self):
        r = self.ide.create_file("../../evil.swift", "x")
        self.assertFalse(r.ok)
        self.assertIn(r.error["code"], {"PATH_ESCAPE", "RESERVED_PATH"})

    def test_delete_requires_confirm_and_restores(self):
        self.ide.create_file("Test_App/Temp.swift", "import SwiftUI\n")
        r = self.ide.delete_file("Test_App/Temp.swift")
        self.assertFalse(r.ok)
        self.assertEqual(r.error["code"], "NEED_CONFIRM")
        r = self.ide.delete_file("Test_App/Temp.swift", confirm=True)
        self.assertTrue(r.ok)
        self.assertFalse((self.tmp / "TestApp/Test_App/Temp.swift").exists())
        back = self.ide.restore(r.data["trash_path"], "Test_App/Temp.swift")
        self.assertTrue(back.ok)
        self.assertTrue((self.tmp / "TestApp/Test_App/Temp.swift").exists())

    def test_search(self):
        self.ide.write_files([{"path": "Test_App/SearchA.swift", "content": "// NEEDLE_ALPHA\nimport SwiftUI\n"},
                              {"path": "Test_App/SearchB.swift", "content": "let x = 1 // NEEDLE_ALPHA\n"}])
        r = self.ide.search_project("NEEDLE_ALPHA")
        self.assertGreaterEqual(r.data["count"], 2)


class TestCheckAndFix(BaseCase):
    def test_detect_and_fix_missing_import(self):
        self.ide.create_file("Test_App/BadImport.swift",
                             "struct BadImport: View {\n    var body: some View { Text(\"x\") }\n}\n")
        res = self.ide.check_project()
        codes = {i["code"] for i in res.data["issues"]}
        self.assertIn("SWIFT_MISSING_IMPORT_SWIFTUI", codes)
        fixed = self.ide.fix_errors()
        self.assertTrue(fixed.ok, fixed.data.get("remaining"))
        content = self.ide.read_file("Test_App/BadImport.swift").data["content"]
        self.assertTrue(content.startswith("import SwiftUI"))

    def test_swiftc_reports_real_syntax_error(self):
        if not toolchain_info()["available"]:
            self.skipTest("swift 工具链不可用")
        self.ide.create_file("Test_App/SyntaxErr.swift", "import SwiftUI\nstruct S: View {\n  var body: some View { Text(\"x\" \n}\n")
        res = self.ide.check_project()
        self.assertGreater(res.data["error_count"], 0)
        self.assertTrue(any(i["code"] == "SWIFTC_PARSE" for i in res.data["issues"]))
        self.ide.delete_file("Test_App/SyntaxErr.swift", confirm=True)
        self.ide.check_project()


class TestAssets(BaseCase):
    def test_icon_generation(self):
        from PIL import Image
        src = self.tmp / "icon.png"
        Image.new("RGB", (1400, 1200), (10, 80, 200)).save(src)
        r = self.ide.add_asset(str(src), as_icon=True)
        self.assertTrue(r.ok)
        icon_dir = self.ide.p.assets / "AppIcon.appiconset"
        files = sorted(p.name for p in icon_dir.glob("*.png"))
        self.assertGreaterEqual(len(files), 10)
        with Image.open(icon_dir / files[-1]) as im:
            self.assertEqual(im.size[0], im.size[1])  # 正方形裁切 + 缩放


class TestBuild(BaseCase):
    def test_validate_build_passes(self):
        r = self.ide.build_project(mode="validate")
        self.assertTrue(r.ok, r.data.get("reason"))
        self.assertEqual(r.data["status"], "validated")
        self.assertTrue(Path(r.data["log_path"]).exists())

    def test_device_build_blocked_without_node(self):
        r = self.ide.build_project(mode="device")
        self.assertFalse(r.ok)
        self.assertTrue(r.blocked)
        self.assertEqual(r.data["status"], "blocked")
        self.assertIn("macOS", r.blocked_reason)

    def test_export_blocked_without_ipa(self):
        r = self.ide.export_ipa()
        self.assertFalse(r.ok)
        self.assertTrue(r.blocked)

    def test_ipa_inspection(self):
        """用真实 zip 结构验证 IPA 解析器（不伪造签名结论）。"""
        ipa = self.tmp / "fake-structure.ipa"
        info = {"CFBundleIdentifier": "com.xas.testapp", "CFBundleShortVersionString": "1.0.0",
                "CFBundleVersion": "1", "CFBundleDisplayName": "Test App"}
        import io
        buf = io.BytesIO()
        plistlib.dump(info, buf)
        with zipfile.ZipFile(ipa, "w") as zf:
            zf.writestr("Payload/TestApp.app/Info.plist", buf.getvalue())
            zf.writestr("Payload/TestApp.app/TestApp", b"\xcf\xfa\xed\xfe")
            zf.writestr("Payload/TestApp.app/_CodeSignature/CodeResources", b"<plist/>")
        out = BuildRunner.inspect_ipa(ipa)
        self.assertTrue(out["is_zip"])
        self.assertEqual(out["bundle_id"], "com.xas.testapp")
        self.assertTrue(out["signed"])
        ipa.unlink()
        out2 = BuildRunner.inspect_ipa(self.tmp / "empty.txt") if (self.tmp / "empty.txt").write_text("x") else None
        self.assertFalse(out2["is_zip"])


class TestHistory(BaseCase):
    def test_snapshot_and_rollback(self):
        path = "Test_App/Versioned.swift"
        self.ide.create_file(path, "import SwiftUI\n// v1\n")
        rev1 = self.ide.history_log(5).data["entries"][0]["rev"]
        self.ide.create_file(path, "import SwiftUI\n// v2\n", overwrite=True)
        self.assertIn("v2", self.ide.read_file(path).data["content"])
        r = self.ide.rollback(rev1, [path])
        self.assertTrue(r.ok)
        self.assertIn("v1", self.ide.read_file(path).data["content"])

    def test_op_log_written(self):
        logs = self.ide.op_log(20).data["ops"]
        self.assertTrue(any(o["op"] == "ide.create_project" for o in logs))


class TestSecurity(BaseCase):
    def test_vault_roundtrip_and_no_secret_leak(self):
        from xcodeaistudio.core import secure
        vault = self.tmp / "vault"
        os.environ["XAS_VAULT"] = str(vault)
        import importlib
        importlib.reload(secure)
        src = self.tmp / "cert.p12"
        src.write_bytes(b"not-a-real-p12-but-secret-bytes")
        item = secure.add_item("demo-cert", "certificate", src, password="p@ssw0rd")
        self.assertEqual(item["password_masked"][:1], "p")
        self.assertNotIn("password_enc", item)
        self.assertNotIn("file", item)
        # 磁盘上必须是密文，不得出现明文口令
        blobs = b"".join(p.read_bytes() for p in vault.glob("*.enc"))
        self.assertNotIn(b"p@ssw0rd", blobs)
        self.assertNotIn(b"secret-bytes", blobs)
        mat = secure.materialize("demo-cert", self.tmp / "materialize")
        self.assertEqual(Path(mat["path"]).read_bytes(), b"not-a-real-p12-but-secret-bytes")
        self.assertEqual(mat["password"], "p@ssw0rd")
        secure.cleanup_dir(self.tmp / "materialize")


class TestServerProtocol(unittest.TestCase):
    def test_rpc_batch(self):
        from xcodeaistudio.server import Server
        tmp = Path(tempfile.mkdtemp(prefix="xas-rpc-"))
        srv = Server()
        r = srv.handle({"id": 1, "method": "ide.create_project",
                        "params": {"name": "RPC App", "dest": str(tmp / "RpcApp"),
                                   "bundle_id": "com.xas.rpcapp"}})
        self.assertTrue(r["result"]["ok"], r)
        r = srv.handle({"id": 2, "method": "ide.batch", "params": {"calls": [
            {"method": "ide.check_project", "params": {"deep": False}},
            {"method": "ide.build_project", "params": {"mode": "validate"}},
        ]}})
        self.assertTrue(all(x["ok"] for x in r["result"]["data"]["results"]))
        srv.ide.close()
        shutil.rmtree(tmp, ignore_errors=True)


class TestGuiWorkerQueue(unittest.TestCase):
    """构建线程尚未退出时再提交分析任务，不能丢任务（曾导致 AI 面板永久卡在「分析中…」）。"""

    def test_pending_worker_runs(self):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        from PySide6.QtWidgets import QApplication
        from xcodeaistudio.gui.mainwindow import MainWindow
        app = QApplication.instance() or QApplication([])
        win = MainWindow()
        done = []
        win._run_worker(lambda: (time.sleep(0.3), 1)[1], lambda r: done.append("a"))
        win._run_worker(lambda: 2, lambda r: done.append("b"))   # 排队
        end = time.time() + 20
        while time.time() < end and len(done) < 2:
            app.processEvents()
            time.sleep(0.02)
        self.assertEqual(done, ["a", "b"])
        win.deleteLater()



class TestReportedNits(unittest.TestCase):
    """两个已记录瑕疵的回归：CLI api 建工程免 --project；GHA 工作流相对路径落工程根。"""

    def test_cli_api_create_project_without_project_flag(self):
        import subprocess
        dest = Path(tempfile.mkdtemp(prefix="xas-cli-")) / "CliApp"
        payload = json.dumps({"op": "ide.create_project",
                              "params": {"name": "Cli App", "dest": str(dest),
                                         "bundle_id": "com.xas.cliapp"}}, ensure_ascii=False)
        out = subprocess.run([str(ROOT / "xas"), "api", payload], capture_output=True, text=True, cwd="/tmp")
        self.assertEqual(out.returncode, 0, out.stderr or out.stdout)
        data = json.loads(out.stdout)
        self.assertTrue(data["ok"], data)
        self.assertTrue((dest / "Cli_App.xcodeproj" / "project.pbxproj").exists())

    def test_gha_workflow_relative_dest_uses_project_root(self):
        ide = IDE(actor="test")
        tmp = Path(tempfile.mkdtemp(prefix="xas-gha-"))
        ide.create_project("Gha App", str(tmp / "GhaApp"), bundle_id="com.xas.ghaapp")
        r = ide.write_gha_workflow("ci/build.yml")
        self.assertTrue(r.ok, r.to_dict())
        path = Path(r.data["path"])
        self.assertTrue(path.is_absolute())
        self.assertEqual(path.parent, ide.p.root / "ci")
        self.assertTrue(path.exists())
        self.assertIn(f"default: {ide.p.target}", path.read_text())


if __name__ == "__main__":
    unittest.main(verbosity=2)
