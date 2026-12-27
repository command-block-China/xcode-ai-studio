# 使用说明（GUI + CLI）

## 1. 启动

```bash
./install.sh            # 首次
./run.sh                # 打开 IDE
./run.sh examples/AIStudioTest   # 打开指定工程
```

无显示环境（纯服务器/容器）下会自动切到 `QT_QPA_PLATFORM=offscreen`，此时可截图与做冒烟测试，
但不会弹出窗口。桌面环境若报 `xcb` 插件错误，执行 `sudo apt install -y libxcb-cursor0`。

## 2. 界面布局（Xcode 风格）

```
┌─ 菜单栏 ────────────────────────────────────────────────┐
├─ 工具栏：方案 / 设备 / 构建 清理 运行 调试 / 导出 IPA / 检查 修复 ─┤
├ 导航器 ┬ 编辑器（多标签、行号、折叠、补全、错误波浪线）┬ AI 控制面板 ┤
│ 文件  │                                                │ 任务状态   │
│ 资源  │                                                │ 当前文件   │
│ 配置  │                                                │ 项目分析   │
├───────┴────────────────────────────────────────────────┴──────────┤
│ 构建与调试：Build Log / Errors / Terminal / Console                 │
├─ 状态栏：项目 · 行列 · swift · 节点 · 构建 ─────────────────────────┤
```

### 导航器
- **文件**：整棵项目树；双击打开；右键 新建文件/新建文件夹/重命名/移到回收站/显示路径。
- **资源**：`Assets.xcassets` 里所有 imageset / colorset / appiconset 及文件清单。
- **配置**：`Info.plist`、`.entitlements`、`project.xas.json`、`project.pbxproj` 快捷入口。
- 顶部输入框按名称过滤（父节点自动保留）。

### 编辑器
- Swift 关键字/类型/字符串/数字/属性/`@attribute`/函数名高亮，多行注释跨行状态正确。
- 左侧行号 + 错误红点/警告黄点 + 折叠三角（`{ }` 区块，点击折叠/展开；菜单「折叠全部」）。
- 补全：输入 ≥2 字符或大写开头自动出提示，`Ctrl+Space` 强制唤出（内置 Swift 关键字 + SwiftUI/UIKit API + 当前文件词元）。
- 错误：检查后错误行显示红色波浪下划线，Errors 面板可双击跳转到行列。
- 自动保存：停止输入 0.9 秒后写盘，并自动生成一次 Git 快照（历史面板可双击回滚）。
- 多标签、跨文件搜索（`Ctrl+Shift+F`，支持正则）、保存全部（`Ctrl+S`）。

### AI 控制面板
- **任务状态**：空闲 / 分析中 / 构建中 / 失败，附一句说明。
- **当前文件**：路径 + 行数 + 是否已保存。
- **项目分析**：文件数、Swift 文件数、资源数、错误数、警告数、当前版本 rev。
- **错误分析**：最多 60 条，双击跳转；下方显示 `x 错误 / y 警告 · 检索引擎`。
- **AI 操作**：分析项目 / 自动修复 / 构建项目。
- **文件修改历史**：双击任意版本 → 回滚（回滚前自动存安全快照）。
- **构建记录**：✓ 成功 / ✕ 失败 / ⊘ 被阻塞 + 记录 id。

### 构建面板
- **Build Log**：完整构建日志（`.xas/build/*.log` 原文）。
- **Errors**：文件 / 行 / 级别 / 代码 / 信息，双击跳转。
- **Terminal**：真实 bash，工作目录 = 项目根；支持 `cd`，回车即执行。
- **Console**：IDE 自身操作流水（JSON 行），用于追踪 AI 做了什么。

### 导出 IPA 面板
字段：应用名称、Bundle Identifier、版本号、Build Number、Deployment Target、设备支持、
AppIcon（选 1024 母图自动生成全尺寸）、启动屏背景色、证书、描述文件、导出方式（ad-hoc / app-store / development / enterprise）。
按钮：**仅写入配置** / **构建并导出** / **导入证书·描述文件** / **编辑 Entitlements…**（内置 plist 编辑器，保存前做语法校验，直接写回 `.entitlements`）/ **导出交付包（源码 + 日志 + 配置 + 错误报告）**。
面板顶部会实时显示 macOS 节点 / GitHub Actions 是否已配置；未配置时明确提示“不会生成可安装 ipa”。

## 3. 快捷键

| 操作 | 快捷键 |
|---|---|
| 新建项目 | Ctrl+N（菜单） |
| 打开项目 | Ctrl+O |
| 新建文件 | Ctrl+N |
| 保存全部 | Ctrl+S |
| 跨文件搜索 | Ctrl+Shift+F |
| 构建 | Ctrl+B |
| 触发补全 | Ctrl+Space |

## 4. 命令行（AI 与脚本用）

```bash
./xas doctor                                   # 环境自检
./xas create --name "My App" --dest ./MyApp --bundle-id com.me.myapp --template universal-app
./xas --project ./MyApp info                   # 项目信息
./xas --project ./MyApp tree                   # 文件树 JSON
./xas --project ./MyApp check                  # 静态检查（默认 JSON）
./xas --project ./MyApp check --human          # 人类可读
./xas --project ./MyApp fix                    # 自动修复
./xas --project ./MyApp build --mode validate  # 本地校验构建
./xas --project ./MyApp build --mode device    # 需要 macOS 节点
./xas --project ./MyApp build --cert 证书名 --profile 描述文件名 --method ad-hoc
./xas --project ./MyApp export --dest ./out    # 导出交付包
./xas --project ./MyApp search "Text("         # 跨文件搜索
./xas --project ./MyApp history                # 版本历史
./xas --project ./MyApp rollback <rev>         # 回滚
./xas node config --host 192.168.1.9 --user mac --identity ~/.ssh/id_ed25519
./xas node test --kind mac
./xas vault add --name my-cert --kind certificate --source ~/cert.p12 --password ***
./xas api '{"op":"ide.configure_app","params":{"version":"1.2.0"}}'
./xasd ./MyApp                                 # JSON Lines RPC
```

## 5. 典型 AI 工作流（全部走 API，不点鼠标）

```bash
P=./MyApp
./xas create --name "My App" --dest $P --bundle-id com.me.myapp
./xas --project $P api '{"op":"ide.write_files","params":{"files":[
  {"path":"My_App/HomeView.swift","content":"import SwiftUI\nstruct HomeView: View { var body: some View { Text(\"Hi\") } }\n"}]}}'
./xas --project $P api '{"op":"ide.configure_app","params":{"version":"1.0.0","deployment_target":"16.0"}}'
./xas --project $P api '{"op":"ide.add_asset","params":{"image":"./icon.png","as_icon":true}}'
./xas --project $P check
./xas --project $P fix
./xas --project $P build --mode validate
```

任何一步失败都会返回 `ok:false` + `error.code`，AI 可以按 code 分支处理（`PATCH_MISS`、`SWIFT_MISSING_IMPORT_SWIFTUI`、`NO_MAC_NODE`…）。

## 6. 安全与恢复

- 删除 = 移到 `.xas/trash/<时间戳>/`，`ide.restore(trash_path, to)` 可还原。
- 覆盖已有文件需要 `overwrite=true`；创建项目到非空目录需要 `overwrite=true`，且旧目录会被改名备份（`<dir>.backup-<时间>`）。
- 所有写入前自动 Git 快照，`ide.rollback(rev)` 一键恢复。
- 证书/口令：`~/.xcode-ai-studio/vault/`（目录 0700，文件 0600，AES-256-GCM）。
- 签名私钥只在远端构建的临时目录短暂存在，构建完立即删除，日志中对 token 打码。
