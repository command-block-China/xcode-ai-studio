#!/usr/bin/env bash
# 在 macOS 构建节点上执行：环境检查 + 打印 SSH 接入指引
# 用法: bash mac_setup.sh
set -euo pipefail
echo "=== Xcode AI Studio macOS 构建节点自检 ==="
sw_vers
echo "---"
if ! command -v xcodebuild >/dev/null 2>&1; then
  echo "✗ 未安装 Xcode（xcodebuild 不存在）。请从 App Store 安装 Xcode 后运行:"
  echo "    sudo xcode-select -s /Applications/Xcode.app/Contents/Developer"
  echo "    sudo xcodebuild -license accept"
  exit 1
fi
xcodebuild -version
echo "--- 可用 iOS SDK ---"
xcodebuild -showsdks | grep -i iphoneos || true
echo "--- 已安装的签名身份 ---"
security find-identity -v -p codesigning || true
echo "--- 本机 python3 ---"
python3 -V || echo "没有 python3（macOS 可通过 xcode-select --install 获得）"
echo "--- SSH 服务 ---"
sudo systemsetup -getremotelogin 2>/dev/null || echo "无法读取远程登录状态（可手动: 系统设置 → 通用 → 共享 → 远程登录）"
echo
cat <<'MSG'
接入 Ubuntu 侧 Xcode AI Studio：
1) 在 Ubuntu 生成密钥（如还没有）:
     ssh-keygen -t ed25519 -N "" -f ~/.ssh/id_ed25519
     cat ~/.ssh/id_ed25519.pub
2) 把公钥追加到 mac 的 ~/.ssh/authorized_keys
3) 在 Ubuntu 上配置:
     ./xas node config --host <mac-ip> --user <mac用户名> --identity ~/.ssh/id_ed25519
     ./xas node test --kind mac
4) 之后 ide.build_project(mode="device") / ide.sign_app(...) 会把工程推送到
   ~/xas-build/ 下用 xcodebuild archive & -exportArchive 构建，并把 .ipa 拉回。
MSG
