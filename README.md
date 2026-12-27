# Xcode AI Studio

> 一款 **跑在 Ubuntu 22.04.5 LTS 上、专供 AI 自己使用** 的 iOS/iPadOS 开发环境。
> 仓库：https://github.com/command-block-China/xcode-ai-studio
> 界面参考 Xcode 深色布局，核心是一套结构化 `ide.*` API：AI 用它建工程、写 Swift、管资源、检错修复、构建、签名、导出 IPA。

![主界面](docs/screenshots/01-main.png)

## 安装

```bash
git clone https://github.com/command-block-China/xcode-ai-studio.git
cd xcode-ai-studio && ./install.sh     # 依赖自检 + 保险库初始化
./run.sh                               # 桌面 IDE（无显示环境自动 offscreen）
./xas doctor --human                   # CLI 自检
```

### 作为 Skill 安装（给 AI 用）

仓库里的 `skill/` 就是一份标准 Skill（含 `SKILL.md`、`agents/doubao.yaml`、`references/`、可直接跑的 `scripts/xas`）：

```bash
cp -r skill ~/.doubao/agent_mode/workspace/.user_skills/xcode-ai-studio
# 或已装过独立版（自带引擎，无需仓库）：
# cp -r /path/to/xcode-ai-studio-skill ~/.user_skills/xcode-ai-studio
```

装好后 AI 可直接读写工程、跑检查、构建、导出，用法见 `skill/SKILL.md`。

## 实测状态（2026-12-27）

- `python3 -m unittest discover -s tests` → **20 passed**
- 示例工程 `examples/AIStudioTest`：检查 0 错误 / 0 警告，`build --mode validate` 11 项全 PASS
- `build --mode device` / `export`：未配置 macOS 节点时如实返回 `blocked`，不伪造产物

## 一句话定位

不是“长得像 Xcode 的演示程序”，而是 AI 真正能拿来干活的工具链：

```
用户说需求 → AI 调 ide.* → 生成工程/Swift 代码 → 静态检查+自动修复
           → 本地校验（Ubuntu 全部可跑） → macOS 节点 archive/签名 → 真 .ipa
```

## 能力矩阵（诚实版）

| 能力 | 在 Ubuntu 本机 | 说明 |
|---|---|---|
| 创建 iOS/iPadOS 项目（7 种模板） | ✅ 真实可用 | 生成源码 + `project.pbxproj` + scheme + Info.plist + entitlements + Assets |
| 编写/编辑 Swift、SwiftUI、UIKit | ✅ | 编辑器 + `ide.write_files` / 批量补丁 |
| 文件树、增删改、重命名、搜索 | ✅ | 删除走回收站，可恢复 |
| 资源与 AppIcon 管理 | ✅ | 1024 母图 → 18 个尺寸真实重采样 |
| Swift 检查 | ✅ 真实 | `swiftc -parse` + 跨文件结构分析（括号/import/@main/重复类型/未知符号） |
| 自动修复 | ✅ | 补 import、补缺失括号；改前自动快照 |
| 工程文件生成（pbxproj） | ✅ | 手写 pbxproj 规范对象 + 结构自检（括号、引用、构建阶段） |
| 版本历史 / 回滚 | ✅ | 项目内独立 Git 库 `.xas/history.git` |
| IPA 导出 | ⚠️ 需 macOS 节点 | 本机没有 iOS SDK / xcodebuild，**不会伪造**；如实返回 `blocked` |
| 真机签名 | ⚠️ 需 macOS 节点 + 合法证书 | 证书/描述文件加密存本机保险库，构建时临时解密 |
| 模拟器运行 / LLDB 调试 | ❌ | 需要 macOS + Xcode，IDE 会明确提示 |

> 最后的 archive / `-exportArchive` / codesign 只能由 Apple 官方工具链完成。
> Xcode AI Studio 负责把工程做到“可以直接 archive”，并把远端构建、签名、产物回传全部自动化。

## 快速开始

```bash
cd xcode-ai-studio
./install.sh                 # 装 Python 依赖（桌面显示再加 --apt / 语法检查加 --with-swift）
./xas doctor                 # 环境自检

./run.sh                                # 启动 IDE（无项目）
./run.sh examples/AIStudioTest          # 直接打开示例工程
./xas --project examples/AIStudioTest check    # 命令行检查
./xasd examples/AIStudioTest                   # JSON Lines RPC 服务（AI 长连接）
```

## 目录结构

```
xcode-ai-studio/
├── run.sh / install.sh / xas / xasd    启动、安装、CLI、RPC 入口
├── xcodeaistudio/
│   ├── core/        引擎：项目、文件、资源、pbxproj、检查、构建、签名、远程、API
│   ├── gui/         界面：主题、编辑器、导航器、AI 面板、构建面板、导出面板
│   ├── cli.py       命令行（xas）
│   ├── server.py    JSON Lines RPC（xasd）
│   └── doctor.py    环境自检
├── remote/          macOS 节点自检脚本
├── examples/AIStudioTest/   用本 IDE 生成的验收示例（SwiftUI 首页+设置+图标）
├── tests/test_all.py        19 个端到端测试
└── docs/            使用说明、AI API、macOS 节点、兼容性
```

## 文档

- [docs/USAGE.md](docs/USAGE.md) —— 界面与命令行使用
- [docs/AI_API.md](docs/AI_API.md) —— `ide.*` 接口全集 + RPC 协议
- [docs/MAC_NODE.md](docs/MAC_NODE.md) —— macOS 节点 / GitHub Actions / 签名
- [docs/COMPATIBILITY.md](docs/COMPATIBILITY.md) —— 依赖在 Ubuntu 22.04.5 的兼容性说明

## 设计原则

1. **不伪造**：没有 macOS 节点就不产出 `.ipa`，返回 `blocked` + 具体原因 + 下一步。
2. **不越界**：所有路径进出都做沙箱校验，`..` 逃逸、`.xas` 内部目录写入一律拒绝。
3. **不丢文件**：删除进回收站；覆盖前先快照；自动修复前先快照；回滚也先快照。
4. **不泄密**：`.p12`、口令全部 AES-256-GCM 加密，日志与 API 返回只给掩码。
5. **可追踪**：每次操作落 SQLite（`ops`），每次构建落 `builds`，日志落 `.xas/build/`。
