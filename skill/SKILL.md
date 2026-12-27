---
name: xcode-ai-studio
display_name: "iOS 应用工坊"
description: 在 Linux/Ubuntu（无 macOS、无官方 Xcode）环境里完成 iOS/iPadOS 应用工程的全流程：生成可被 Xcode 打开的 .xcodeproj、写 Swift/SwiftUI/UIKit 代码、管理 Assets 与 Info.plist/entitlements、静态检错与自动修复、本地校验构建，并在接上 macOS 节点或 GitHub Actions 后 archive 签名导出真 IPA。当用户要求做 iOS/iPadOS App、生成 Xcode 工程或 project.pbxproj、写 SwiftUI 界面、加 App 图标、打包 IPA、签名排障时使用；也用于在纯 Linux 容器/CI 里校验一个 iOS 工程结构是否完整。
---

# iOS 应用工坊

用 `scripts/xas`（内置引擎，纯 Python + 可选 swiftc，无需安装）把「用户需求」变成可交付的 Xcode 工程与 IPA。所有操作返回真实 JSON，失败带 `error.code`。

## 铁律（先看这三条）

1. **不伪造**：Linux 没有 iOS SDK 与 `xcodebuild`，`build --mode device` / `export` 在无节点时返回 `blocked`。禁止把 `validate` 说成"构建成功"，禁止改后缀冒充 IPA，禁止用 ldid/自签冒充合法签名。
2. **不覆盖用户文件**：写文件需 `overwrite=true`；删除进 `.xas/trash/`，可 `ide.restore` 还原；每次写入前自动 Git 快照，可 `ide.rollback`。
3. **私钥不入日志**：证书/描述文件进本机保险库（AES-256-GCM，目录 0700/文件 0600），只在远端构建时临时解密。

## 标准工作流

```bash
XAS=skill/scripts/xas

# 1. 建工程（模板：swiftui-blank uikit-app ipad-app iphone-app universal-app webview-app local-tool）
$XAS create --name "My App" --dest ./MyApp --bundle-id com.me.myapp --template universal-app

# 2. 批量写代码（多文件/跨文件改动优先用它，一次提交便于回滚）
$XAS --project ./MyApp api '{"op":"ide.write_files","params":{"files":[
  {"path":"My_App/HomeView.swift","content":"import SwiftUI\nstruct HomeView: View { var body: some View { Text(\"Hi\") } }\n"}]}}'

# 3. 配置应用（版本/Build/部署目标/设备族/启动屏/方向/权限）
$XAS --project ./MyApp api '{"op":"ide.configure_app","params":{"version":"1.1.0","build_number":"2","deployment_target":"16.0","device_family":"1,2"}}'

# 4. 图标（1024×1024 母图 → 18 个规格 / 15 张 PNG，真实重采样）
$XAS --project ./MyApp api '{"op":"ide.add_asset","params":{"image":"./icon.png","as_icon":true}}'

# 5. 检查 → 修复 → 本地校验构建
$XAS --project ./MyApp check --human                    # 0 errors 才算过
$XAS --project ./MyApp fix --human                      # 补 import / 补括号，改前自动快照
$XAS --project ./MyApp build --mode validate --human    # 11 项结构校验

# 6. 真机构建（必须有 macOS 节点或 GHA 后端；无节点时 blocked 是正确结果）
$XAS --project ./MyApp build --mode device --cert 证书名 --profile 描述文件名 --method ad-hoc
$XAS --project ./MyApp export --dest ./out              # 源码+日志+配置+错误报告
```

长会话用 RPC（一个进程多轮调用）：`skill/scripts/xasd ./MyApp`，然后按行发 `{"op":"ide.check_project","params":{}}`。

## 关键约定

- 工程结构与 Xcode 一致：`<Target>/`（源码）、`Assets.xcassets/`、`Info.plist`、`<Target>.entitlements`、`<Name>.xcodeproj/`（含共享 scheme 与 `project.xcworkspace`）、`.xas/`（历史库、日志、trash、studio.db）。
- `check` = `swiftc -parse`（Linux 可跑，纯语法）+ 内置跨文件分析（括号、import、`@main` 唯一性、重复类型、未知符号）；**不做 typecheck**，与 Apple 编译器有差距，向用户说明这一点。
- 多文件改动一次性 `ide.write_files` 提交；改完必跑 `check`，改了 SwiftUI 根视图要保证 `@main` 只有一个。
- 用户给证书/描述文件时走 `vault add`（`ide.vault_add`），口令从 stdin/环境读，绝不放进命令行明文或日志。
- 环境自检：`$XAS doctor --human`（Python / cryptography / Pillow / swiftc / ssh / 节点状态）。

## 更多细节

- 全部 `ide.*` 方法、参数、返回字段：读 [references/api.md](references/api.md)。
- 接 macOS 构建节点 / GitHub Actions 后端：读 [references/mac-node.md](references/mac-node.md)。
- 还有 PySide6 桌面版（导航器 / Swift 编辑器 / AI 面板 / 构建面板 / 导出面板），需要在 Ubuntu 上给人看界面时用仓库里的 `run.sh`；纯自动化不需要。

## 交付前自检

```bash
$XAS --project ./MyApp info --human     # bundle id / 版本 / 设备族
$XAS --project ./MyApp check --human    # 必须 0 errors
$XAS --project ./MyApp builds --human   # 可追踪的构建记录
```
