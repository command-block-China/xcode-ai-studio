# 兼容性说明（Ubuntu 22.04.5 LTS / Jammy）

## 实测运行环境

| 项目 | 实测值 |
|---|---|
| 系统 | Ubuntu 22.04.5 LTS，内核 6.6.95 x86_64 |
| glibc | 2.35 |
| Python | 3.12.11（系统 3.10+ 均可） |
| PySide6 | 6.12.1（Qt 6.9 运行库由 wheel 自带） |
| cryptography | 51.0.1 |
| Pillow | 10.4.0 |
| git | 2.34.1 |
| sqlite3 | 3.49.1（Python 内置模块） |
| OpenSSL | 3.0.2（读 p12 元信息） |
| Swift | 6.0.3（swift.org ubuntu22.04 官方 tarball） |

## 依赖逐项结论

| 依赖 | 用途 | Ubuntu 22.04.5 是否兼容 | 安装方式 |
|---|---|---|---|
| Python 3.10+ | 全部逻辑 | ✅ 兼容（实测 3.12） | 系统自带 |
| PySide6-Essentials | 桌面 IDE | ✅ 兼容（manylinux wheel，要求 glibc ≥ 2.28） | `pip install` |
| Qt6 运行时库 | 显示 | ⚠️ 需系统库：`libgl1 libegl1 libxkbcommon0 libdbus-1-3 libxcb-cursor0` 等 | `sudo apt install`（`install.sh --apt`） |
| cryptography | 签名材料加密 | ✅ 兼容（wheel） | `pip install` |
| Pillow | AppIcon 缩放 | ✅ 兼容（wheel） | `pip install` |
| SQLite3 | 操作日志/构建记录 | ✅ 标准库自带 | – |
| Git | 版本历史/回滚 | ✅ 兼容 | `apt install git` |
| CMake | 可选（本项目核心不依赖，留作扩展） | ✅ 兼容 | `apt install cmake` |
| OpenSSL CLI | 读 p12 证书元信息 | ✅ 系统自带 3.0.2 | – |
| SSH client | 远程 mac 构建 | ✅ 系统自带 | `apt install openssh-client` |
| Swift toolchain | 真实 Swift 语法检查 | ✅ 兼容（官方 `ubuntu22.04` 构建，实测 `swiftc -parse` 正常） | `install.sh --with-swift` 自动下载 |
| zip/unzip | 源码包与 IPA 完整性 | ✅ | `apt install zip unzip` |
| Xcode / xcodebuild | archive、codesign | ❌ 不存在于 Linux（Apple 未发布 iOS SDK for Linux） | 只能跑在 macOS 节点 |
| 模拟器 / LLDB for iOS | 运行调试 | ❌ 同上 | macOS |

### 关于 Swift 工具链
- 官方提供 Ubuntu 22.04 版本，解压即用（IDE 自动在 `~/.local/swift/*/usr/bin/swiftc` 查找，无需改 PATH）。
- 在 Linux 上 `swiftc -parse` 可做纯语法解析（不需要 iOS SDK），因此能真实报出括号不匹配、
  意外符号、缺少声明等语法错误；但 `-typecheck` 需要 SwiftUI/UIKit 模块，Linux 上没有，
  所以**类型级错误由 macOS 节点在 archive 阶段暴露**，IDE 不会假装类型检查通过。

### 关于 Qt 显示
- 桌面环境：`./run.sh` 正常弹窗。
- 若报 `Could not load the Qt platform plugin "xcb"`：`sudo apt install -y libxcb-cursor0`
  （Qt ≥ 6.5 的硬依赖）。
- 无显示环境：`run.sh` 自动退到 `QT_QPA_PLATFORM=offscreen`，可截图与跑测试，无窗口。

## 不允许的做法（本项目明确不做）

| 做法 | 为什么不做 |
|---|---|
| 伪造 iOS SDK / 拷入 macOS 的 SDK | 违反 Apple 许可，且不可能产出可运行产物 |
| 把 zip 改后缀叫 `.ipa` 就宣称构建成功 | 假成功，装不上真机 |
| 用 ldid / 自签工具冒充合法签名 | 用户要求合法签名；签名能力由证书 + 描述文件决定 |
| 上传/收集你的私钥到第三方 | 私钥加密留在本机，只有构建时临时上传到**你自己的** mac 节点 |
| 在日志里打印 p12 口令 / GitHub token | 已统一打码 |

## 资源占用

| 指标 | 实测 |
|---|---|
| 源码规模 | 约 5.6k 行 Python |
| IDE 冷启动 | ~1.2 s（离屏实测） |
| 新建项目 | ~0.9 s（含 pbxproj、plist、Assets、Git 快照） |
| 全量静态检查（5 个 Swift 文件） | ~0.4 s |
| 示例工程体积（含 .xas 历史） | ~1.8 MB |

## 已验证的测试

`python3 -m unittest discover -s tests -v` → **19 passed**，覆盖：
项目结构、7 种模板全部生成 + 零语法错误、Info.plist 内容、文件读写补丁、路径逃逸拦截、
删除确认与回收站恢复、跨文件搜索、缺 import 检测与自动修复、swiftc 真实语法报错、
AppIcon 生成（正方形裁切 + 多尺寸）、validate 构建、无节点时 blocked、
IPA 结构解析、Git 快照与回滚、操作日志、保险库加密与不泄密、RPC 批量调用。
