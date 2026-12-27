#!/usr/bin/env bash
# 启动 Xcode AI Studio 桌面 IDE
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
export PYTHONPATH="$ROOT${PYTHONPATH:+:$PYTHONPATH}"

if [ -n "${DISPLAY:-}" ] || [ -n "${WAYLAND_DISPLAY:-}" ]; then
  # 探测 Qt 平台插件是否真的能起来（缺 libxcb-cursor0 时 xcb 会直接 abort）
  if ! QT_QPA_PLATFORM="${QT_QPA_PLATFORM:-xcb}" python3 -c \
      "from PySide6.QtWidgets import QApplication;QApplication([])" >/dev/null 2>&1; then
    echo "⚠ 图形平台插件不可用，常见原因：缺少 libxcb-cursor0。"
    echo "  修复: sudo apt install -y libxcb-cursor0   （或以 sudo ./install.sh --apt 安装）"
    echo "  本次退到 offscreen 模式（可截图/冒烟，但不显示窗口）。"
    export QT_QPA_PLATFORM=offscreen
  fi
else
  echo "未检测到显示环境，使用 offscreen 模式。桌面环境请直接运行 ./run.sh"
  export QT_QPA_PLATFORM=offscreen
fi
exec python3 -m xcodeaistudio "$@"
