# AI 接口（ide.*）

所有接口都返回统一结构，**结果真实**（不会出现“假成功”）：

```json
{
  "ok": true,
  "op": "ide.build_project",
  "data": { },
  "warnings": ["..."],
  "blocked": false,
  "duration_ms": 128,
  "log_id": 42
}
```

失败时：`ok:false` + `error:{code, message, detail}`。
需要外部条件（如 macOS 节点）时：`ok:false, blocked:true, blocked_reason:"..."`，
并常带 `data.next_steps`。

## 一、调用方式

### 1) 命令行一次性调用
```bash
scripts/xas api '{"op":"ide.read_file","params":{"path":"My_App/App.swift"}}'
```

### 2) JSON Lines 长连接（推荐给 AI）
```bash
scripts/xasd ./MyApp
```
stdin 每行一个请求，stdout 每行一个响应：
```json
{"id":1,"method":"ide.help"}
{"id":2,"method":"ide.ping"}
{"id":3,"method":"ide.batch","params":{"calls":[{"method":"ide.check_project","params":{}}]}}
```
也支持 TCP：`python3 -m xcodeaistudio.server --port 8765`（仅监听 127.0.0.1）。

### 3) Python 内嵌
```python
from xcodeaistudio.core.api import IDE
ide = IDE()
ide.create_project("My App", "./MyApp", bundle_id="com.me.myapp")
ide.write_files([{"path": "My_App/HomeView.swift", "content": "..."}])
ide.check_project()
```

## 二、接口全集

### 项目
| 接口 | 关键参数 | 返回 data |
|---|---|---|
| `create_project` | name, dest, bundle_id, template, deployment_target, device_family, version, build_number, overwrite | root/target/bundle_id/files/revision/next_steps |
| `open` | path | 项目摘要 |
| `list_projects` | base | count / projects[] |
| `project_info` | – | 文件数、Swift 清单、assets、toolchain、builds、node |

模板：`swiftui-blank` `uikit-app` `ipad-app` `iphone-app` `universal-app` `webview-app` `local-tool`

### 文件
| 接口 | 说明 |
|---|---|
| `list_tree` | 整棵文件树（dir/file、size、ext） |
| `read_file(path)` | 文本返回 content/lines/size；二进制返回 binary:true |
| `create_file(path, content, overwrite)` | 已存在且未 overwrite → `EXISTS` |
| `edit_file(path, content \| patches=[{find,replace}], create_if_missing)` | 补丁按顺序替换，锚点缺失 → `PATCH_MISS`（整次不写入） |
| `write_files(files=[{path,content}], overwrite)` | 批量；先全量校验路径，再一次性写入 + 单个快照 |
| `delete_file(path, confirm)` | 必须 `confirm=true`；进回收站 |
| `restore(trash_path, to)` | 从回收站还原 |
| `rename(path, new_name)` | 只改名字，不允许带路径 |
| `create_folder(path)` | 新建目录 |
| `search_project(query, regex, glob, case_sensitive, limit)` | 跨文件搜索，返回 file/line/text |

路径安全：相对项目根；`..` 逃逸 → `PATH_ESCAPE`；写 `.xas` → `RESERVED_PATH`。

### 资源
| 接口 | 说明 |
|---|---|
| `add_asset(image, name, as_icon, as_resource)` | `as_icon=true` 时用 1024 母图生成 18 个尺寸；`as_resource=true` 复制为普通资源；否则建 imageset |
| `list_assets` | 列出 appiconset/colorset/imageset 及文件 |

### 配置
| 接口 | 说明 |
|---|---|
| `configure_app(display_name, bundle_id, version, build_number, deployment_target, device_family, orientations, launch_screen_color, entitlements, info_extras, extra_settings)` | 写回 project.xas.json、Info.plist、entitlements、pbxproj |
| `read_info_plist` / `read_entitlements` | 读当前实际内容 |

### 检查与修复
| 接口 | 说明 |
|---|---|
| `check_project(deep)` | deep=true 会调用 `swiftc -parse`；返回 issues[{file,line,column,severity,code,message,fixable}]、error_count、warning_count、engine |
| `get_build_errors` | 只返回 error 级 |
| `fix_errors(apply)` | 只修确定性安全项（补 import、补括号）；改前快照；返回 before/after/fixed/skipped/remaining |

主要错误码：`SWIFT_BRACKET` `SWIFT_MISSING_IMPORT_SWIFTUI/UIKIT/WEBKIT` `SWIFT_NO_IMPORT` `NO_MAIN` `MULTI_MAIN` `DUP_TYPE` `SWIFTC_PARSE`；
提示级：`SWIFT_UNKNOWN_SYMBOL` `SWIFT_FORCE_TRY` `SWIFT_FORCE_CAST` `SWIFT_TODO`。

### 构建
| 接口 | 说明 |
|---|---|
| `build_project(mode=validate\|device\|simulator, configuration, signing, remote)` | `validate` 只做本地全量校验；`device` 需要 macOS 节点 |
| `get_build_log(build_id?)` | 最近一次（或指定）构建日志全文 + 尾部 80 行 |
| `list_builds(limit)` | 构建记录 |

`validate` 的检查项（全部真实执行）：
生成 pbxproj → pbxproj 结构自检 → scheme 存在 → Info.plist 可解析 → 必需键 → Launch Screen → entitlements 可解析 →
AppIcon（缺图仅警告） → Assets.xcassets → Swift 静态检查 → Bundle ID 合法性。

### 签名与导出
| 接口 | 说明 |
|---|---|
| `vault_status` | 保险库概况（证书名/描述文件名，不含密文与口令） |
| `add_signing_material(name, kind=certificate\|profile, source, password)` | 加密入库；解析 .mobileprovision 的 UUID/Team/AppID/有效期 |
| `sign_app(certificate, profile, method)` | 一致性检查（AppID vs BundleID、Team、证书可读）→ 远端 archive + exportArchive |
| `export_ipa(dest, ipa_path)` | 输出 `.ipa` + `-source.zip` + `build-config.json` + `build.log` + `error-report.json`；无 IPA 时 `blocked` |

### 历史与日志
| 接口 | 说明 |
|---|---|
| `history_log(limit)` | rev/short/date/message |
| `rollback(rev, paths?)` | 回滚（先自动快照，回滚后再提交一次） |
| `op_log(limit)` | 每次调用的 op/params/ok/message/duration |

### 远程节点
| 接口 | 说明 |
|---|---|
| `node_status` | mac_node / gha 配置状态 |
| `node_test(kind=mac\|gha)` | mac：`sw_vers` + `xcodebuild -version` + SDK 列表；gha：仓库与 workflow 是否存在 |
| `node_configure(mac_host, mac_user, mac_port, identity, workdir, gha_repo, gha_token, gha_workflow, gha_ref)` | 写 ~/.xcode-ai-studio/config.json（0600） |
| `gha_build(push)` | 推源码到 `xas-build` 分支 → 触发 workflow → 轮询 → 下载 ipa artifact |
| `write_gha_workflow(dest)` | 生成 GHA 工作流；`dest` 相对路径按**工程根**解析，默认 `.github/workflows/xas-ios-build.yml`，`target` 默认值填工程真实 target |

## 三、批量与跨文件

```json
{"id": 9, "method": "ide.batch", "params": {"calls": [
  {"method": "ide.write_files", "params": {"files": [...]}},
  {"method": "ide.configure_app", "params": {"version": "1.1.0"}},
  {"method": "ide.check_project", "params": {}}
]}}
```
返回 `data.results[]` 与各项结果，`ok` 为全部成功。

## 四、错误码速查

| code | 含义 | 建议动作 |
|---|---|---|
| `NO_PROJECT` | 未打开项目 | `ide.open` / `ide.create_project` |
| `PATH_ESCAPE` / `RESERVED_PATH` | 路径越界 / 写内部目录 | 改用项目内路径 |
| `EXISTS` | 目标已存在 | 传 `overwrite=true` 或换名 |
| `PATCH_MISS` | 补丁锚点不存在 | 先 `read_file` 再重算锚点 |
| `NEED_CONFIRM` | 删除未确认 | 显式 `confirm=true` |
| `BAD_BUNDLE_ID` | Bundle ID 非法 | 改成反向域名格式 |
| `NO_MAC_NODE` | 无 macOS 节点 | 配置节点 / 用 `validate` 模式 |
| `SIGNING_MISMATCH` | 证书/描述文件与项目不匹配 | 按 `detail.problems` 修正 |
| `NODE_UNREACHABLE` | 节点连不上 | 查 SSH / token |
