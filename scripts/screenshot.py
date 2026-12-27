"""离屏驱动 GUI 生成文档截图（真实渲染，不是 PS 拼图）。

运行：QT_QPA_PLATFORM=offscreen python3 scripts/screenshot.py <project_dir> <out_dir>
"""
from __future__ import annotations

import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from PySide6.QtWidgets import QApplication, QMessageBox  # noqa: E402

from xcodeaistudio.gui import theme                     # noqa: E402
from xcodeaistudio.gui.mainwindow import MainWindow     # noqa: E402
from xcodeaistudio.gui.export_dialog import ExportDialog  # noqa: E402


def pump(app, seconds: float = 1.0):
    end = time.time() + seconds
    while time.time() < end:
        app.processEvents()
        time.sleep(0.01)


def wait_until(app, cond, timeout: float = 180.0):
    end = time.time() + timeout
    while time.time() < end:
        app.processEvents()
        if cond():
            return True
        time.sleep(0.02)
    return False


def main() -> int:
    project = sys.argv[1] if len(sys.argv) > 1 else str(ROOT / "examples/AIStudioTest")
    out = Path(sys.argv[2] if len(sys.argv) > 2 else ROOT / "docs/screenshots")
    out.mkdir(parents=True, exist_ok=True)

    # 截图时不要让模态框卡住
    QMessageBox.warning = staticmethod(lambda *a, **k: QMessageBox.StandardButton.Ok)
    QMessageBox.information = staticmethod(lambda *a, **k: QMessageBox.StandardButton.Ok)

    app = QApplication.instance() or QApplication([])
    theme.apply(app)
    win = MainWindow(project)
    win.resize(1500, 940)
    win.show()
    pump(app, 0.6)
    wait_until(app, lambda: win.ide.p is not None, 30)
    win.open_file("AI_Studio_Test/HomeView.swift")
    wait_until(app, lambda: win.ai.kv["errors"].text() not in ("—", ""), 60)
    pump(app, 0.8)
    win.grab().save(str(out / "01-main.png"))
    print("saved 01-main.png")

    # 构建（validate）
    win.start_build("validate")
    wait_until(app, lambda: win.build_panel.state.text() in ("校验通过", "校验失败", "本地校验通过"), 180)
    # 构建完成会紧接着触发一次异步「项目分析」，等它真正结束再截图
    pump(app, 1.2)
    wait_until(app, lambda: ("分析" not in win.ai.status.text()
                             and "构建中" not in win.ai.status.text()), 180)
    pump(app, 0.5)
    win.grab().save(str(out / "02-build.png"))
    print("saved 02-build.png")

    # 导出面板
    dlg = ExportDialog(win.ide, win)
    dlg.resize(760, 720)
    dlg.show()
    pump(app, 0.8)
    dlg.grab().save(str(out / "03-export.png"))
    print("saved 03-export.png")
    dlg.close()

    # 无节点 device 构建 → blocked
    win.start_build("device")
    wait_until(app, lambda: win.build_panel.state.text() in ("被阻塞", "构建失败"), 180)
    pump(app, 0.8)
    win.build_panel.tabs.setCurrentWidget(win.build_panel.console)
    pump(app, 0.4)
    win.grab().save(str(out / "04-blocked.png"))
    print("saved 04-blocked.png")
    return 0


if __name__ == "__main__":
    sys.exit(main())
