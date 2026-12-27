#!/usr/bin/env bash
# Xcode AI Studio 安装脚本 —— 目标系统 Ubuntu 22.04.5 LTS (Jammy)
# 用法:
#   ./install.sh              # 只装 Python 依赖 + 校验
#   ./install.sh --apt        # 额外用 sudo 安装 Qt 系统库（桌面显示需要）
#   ./install.sh --with-swift # 额外下载 Swift 6.0.3 工具链（真实语法检查）
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$ROOT"

say() { printf '\033[1;34m==>\033[0m %s\n' "$*"; }
warn() { printf '\033[1;33m!!\033[0m %s\n' "$*"; }

WITH_APT=0
WITH_SWIFT=0
for a in "$@"; do
  case "$a" in
    --apt) WITH_APT=1 ;;
    --with-swift) WITH_SWIFT=1 ;;
    -h|--help) sed -n '2,8p' "$0"; exit 0 ;;
  esac
done

say "检查系统"
if [ -r /etc/os-release ]; then . /etc/os-release; echo "    $PRETTY_NAME"; fi
PY=$(command -v python3 || true)
[ -z "$PY" ] && { echo "缺少 python3"; exit 1; }
PYV=$("$PY" -c 'import sys;print("%d.%d"%sys.version_info[:2])')
say "Python $PYV"
"$PY" - <<'PYV' || { echo "需要 Python >= 3.10"; exit 1; }
import sys
raise SystemExit(0 if sys.version_info >= (3, 10) else 1)
PYV

if [ "$WITH_APT" = "1" ]; then
  say "安装 Qt / 字体系统库（需要 sudo）"
  sudo apt-get update
  sudo apt-get install -y --no-install-recommends \
    libgl1 libegl1 libxkbcommon0 libdbus-1-3 libxcb-cursor0 \
    libxcb-icccm4 libxcb-image0 libxcb-keysyms1 libxcb-render-util0 libxcb-shape0 \
    fonts-noto-cjk git openssh-client zip unzip curl
fi

say "安装 Python 依赖"
"$PY" -m pip install --upgrade pip >/dev/null 2>&1 || true
if ! "$PY" -m pip install -r requirements.txt; then
  warn "全局安装失败，改用 --user"
  "$PY" -m pip install --user -r requirements.txt
fi

if [ "$WITH_SWIFT" = "1" ]; then
  SWIFT_VER="6.0.3"
  DEST="$HOME/.local/swift"
  if [ -x "$DEST/swift-${SWIFT_VER}-RELEASE-ubuntu22.04/usr/bin/swiftc" ]; then
    say "Swift 工具链已存在，跳过下载"
  else
    say "下载 Swift ${SWIFT_VER} 工具链（约 750MB）"
    mkdir -p "$DEST"
    URL="https://download.swift.org/swift-${SWIFT_VER}-release/ubuntu2204/swift-${SWIFT_VER}-RELEASE/swift-${SWIFT_VER}-RELEASE-ubuntu22.04.tar.gz"
    curl -fL --retry 3 -o /tmp/swift-${SWIFT_VER}.tar.gz "$URL"
    tar -xzf /tmp/swift-${SWIFT_VER}.tar.gz -C "$DEST"
    rm -f /tmp/swift-${SWIFT_VER}.tar.gz
    say "Swift 已解压到 $DEST（IDE 会自动发现，无需改 PATH）"
  fi
fi

say "准备保险库目录（0700）"
mkdir -p "$HOME/.xcode-ai-studio/vault"
chmod 700 "$HOME/.xcode-ai-studio" "$HOME/.xcode-ai-studio/vault" 2>/dev/null || true

say "环境自检"
chmod +x xas xasd run.sh
./xas doctor --human || warn "有可选依赖缺失（不影响本地工程生成与检查）"

cat <<'MSG'

安装完成。常用命令：
  ./run.sh                        启动桌面 IDE
  ./run.sh examples/AIStudioTest  直接打开示例项目
  ./xas doctor                    环境自检
  ./xas create --name "My App" --dest ./MyApp --bundle-id com.me.myapp
  ./xasd examples/AIStudioTest    JSON Lines RPC 服务（给 AI 调用）
MSG
