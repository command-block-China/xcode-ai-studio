# macOS 构建节点 / GitHub Actions / 签名

Ubuntu 上没有 iOS SDK，也没有 `xcodebuild` 和 `codesign`。
真正的 `.app → .xcarchive → .ipa` 必须由 Apple 官方工具链完成。
Xcode AI Studio 把这一步做成可插拔的「远程构建节点」，本地负责把工程准备到可直接 archive 的程度。

## 方案 A：自有 macOS 节点（SSH）

### 1. mac 侧准备
```bash
bash remote/mac_setup.sh          # 会检查 Xcode、SDK、签名身份并打印接入步骤
```
需要：Xcode（App Store 安装）+ `sudo xcodebuild -license accept` + 打开「远程登录」。

### 2. Ubuntu 侧配置
```bash
ssh-keygen -t ed25519 -N "" -f ~/.ssh/id_ed25519   # 如已有可跳过
ssh-copy-id -i ~/.ssh/id_ed25519.pub user@mac-ip   # 或手动写 authorized_keys

scripts/xas node config --host mac-ip --user user --identity ~/.ssh/id_ed25519 --workdir ~/xas-build
scripts/xas node test --kind mac
```
`node test` 会真实执行 `sw_vers` / `xcodebuild -version` / `xcodebuild -showsdks`，把原始输出返回。

### 3. 构建
```bash
scripts/xas --project ./MyApp build --mode device          # 未签名，仅验证编译
scripts/xas --project ./MyApp build --cert 证书名 --profile 描述文件名 --method ad-hoc
```
内部流程（全部由 IDE 自动完成）：
1. 打包源码（排除 `.xas`、`.git`）→ `ssh` 传到 `~/xas-build/xas-<target>-<ts>/src`
2. 需要签名时上传 `cert.p12` / `.mobileprovision` 到同一临时目录（构建后删除）
3. 远端创建临时 keychain → 导入 p12 → 安装描述文件
4. `xcodebuild -project X.xcodeproj -scheme X -configuration Release -sdk iphoneos -archivePath ... archive`
5. 生成 `ExportOptions.plist` → `xcodebuild -exportArchive -exportOptionsPlist ... -exportPath ...`
6. 校验 `** ARCHIVE SUCCEEDED **` / `** EXPORT SUCCEEDED **` 与返回码，`cat` 回 `.ipa`（校验 zip 头）
7. 清理远端临时目录，日志写 `.xas/build/*.log`

判定规则：只要 archive/export 任一阶段的返回码非 0 或没有成功标记，就直接返回 failed，
不会产出“看起来像 ipa”的文件。

## 方案 B：GitHub Actions（无需自备 mac）

GitHub 的 `macos-14` runner 带完整 Xcode，适合没有 mac 的场景（公开仓库免费额度较宽松）。

```bash
scripts/xas --project ./MyApp api '{"op":"ide.write_gha_workflow","params":{}}'   # 生成 workflow
scripts/xas node config --repo owner/repo --token ghp_xxx --workflow xas-ios-build.yml --ref main
scripts/xas node test --kind gha          # 校验仓库与 workflow 是否存在、token 是否可用
scripts/xas --project ./MyApp api '{"op":"ide.gha_build","params":{"push":true}}'
```

流程：把工程推到 `xas-build` 分支（包含 workflow）→ `workflow_dispatch` → 轮询 run →
成功后下载 `ipa` artifact 并解出 `.ipa`。token 只出现在推送 URL 与 HTTP 头里，日志中已打码。

> workflow 默认用 `CODE_SIGNING_ALLOWED=NO` 产出**未签名** ipa（可验证编译与打包，不能直装）。
> 要在 GHA 里签名，需把证书/描述文件放进仓库 Secrets 并改写 workflow —— 属于你的私钥管理范畴，
> IDE 不替你上传私钥。

## 签名材料管理

```bash
scripts/xas vault add --name dist-cert --kind certificate --source ~/certs/dist.p12 --password 'p12密码'
scripts/xas vault add --name adhoc-profile --kind profile --source ~/certs/adhoc.mobileprovision
scripts/xas vault status
```
- 存放在 `~/.xcode-ai-studio/vault/`：目录 `0700`，密文文件 `0600`，AES-256-GCM（主密钥 `master.key` 0600）。
- `vault status` / `list` 只返回名字、来源文件名、掩码口令、描述文件元信息（UUID、Team、AppID、有效期）。
- 构建时 `materialize()` 才解密到 `0700` 临时目录，`sign_app` 结束 `finally` 里立即 `rmtree`。
- 日志/JSON 里永远不出现 p12 口令或私钥内容；`remote.redact()` 额外对 token 打码。

### 一致性检查（`sign_app` 前置校验）
- 描述文件能否解析为 plist（不是合法 CMS 容器 → 失败）
- `application-identifier` 与项目 `PRODUCT_BUNDLE_IDENTIFIER` 是否匹配（支持通配）
- 是否有 `TeamIdentifier`
- p12 是否可用给定口令读取（`openssl pkcs12 -nokeys`）
不通过就 `SIGNING_MISMATCH` 并且不会发起构建。

## IPA 导出产物

`ide.export_ipa(dest)` 在存在构建产物时输出：

```
out/
├── App-1.0.0.ipa          # 远端真实 archive+export 的产物（原样复制）
├── App-source.zip         # 完整项目源码
├── build-config.json      # 项目配置 + 全部 build settings + Info.plist + ipa 元信息
├── build.log              # 最近一次构建完整日志
└── error-report.json      # 当前静态检查全量结果
```
`inspect_ipa()` 会打开 zip 校验 `Payload/*.app/Info.plist`、Bundle ID、版本、
是否含 `_CodeSignature/` 与 `embedded.mobileprovision`，并把结论写进 `data.ipa_info`；
未签名的产物会附 `warnings: ["该 IPA 未签名…"]`。

## 没有节点时的表现

```json
{
  "ok": false,
  "op": "ide.build_project",
  "blocked": true,
  "blocked_reason": "未配置 macOS 构建节点（也没有可用的 GitHub Actions 后端）：Ubuntu 22.04 没有 iOS SDK / xcodebuild，无法执行 archive 与签名导出。本地已完成：工程生成、plist/entitlements 校验、pbxproj 结构自检、Swift 语法检查。",
  "data": {
    "status": "blocked",
    "next_steps": [
      "在 ~/.xcode-ai-studio/config.json 配置 mac_node.host（真实 mac 或 mac 云主机）后重试",
      "或用 `xas node test` 验证连通性；GHA 后端见 docs/MAC_NODE.md"
    ]
  }
}
```
