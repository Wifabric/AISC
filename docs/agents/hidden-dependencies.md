# AISC 隐藏依赖（子代理 brief 只指这里）

> 六类容易「想当然找错位置」的依赖，一次写清；子代理 brief 用指针指向本页，不重复粘贴。

## 1. 会话 transcript 数据根（不在工作区）

- 权威位置 = `DataRootResolver().resolve(ws).workspace_dir`。
- Python 解析：`src/aisc/application/data_root.py`；Rust 镜像：`workbench/src-tauri/src/data_root.rs`。
- Windows 默认 `%LOCALAPPDATA%\AISC\data\workspaces\<hash>\claude\projects\*.jsonl`（Codex 为 `codex/sessions/*.jsonl`）。
- 工作区 watcher 只 watch 用户工作区，**看不到**数据根；会话创建事件要单独 watch 数据根（见 Rust `ConversationWatcher`，`workbench/src-tauri/src/watcher.rs`）。

## 2. proxy_nodes IPC 链路（横切 4 层）

- 前端 `usage.proxyNodes` → `ipc.ts` → Rust `proxy_nodes`（`runtime.rs`）→ CLI `aisc network nodes`（`network.py`）→ docker exec `aisc-proxy-nodes` → mihomo `/proxies` + `/configs` 控制 socket。
- 加一个 action（`mode`/`tun`/`system-proxy`/`delay-all`）要**四层一起改**，别只改一层。

## 3. 预览渲染管线

- 预览 = `workbench/src/features/history/RecordContent.vue` + `recordMarkdown.ts`。
- 终端已无 MD 视图（D-22），渲染一致性只需改 `recordMarkdown.ts`，不改终端 SGR 管线（已删）。

## 4. 扩展市场 skill 安装组链路（skills.sh 语义）

- **skills.sh 的 `skillId` 是 SKILL.md 的 `name:` frontmatter 值，不是仓库目录名**（如 `gstack-ship` 实为 `ship/` 目录，`name:` 与目录名可不同）。
- **skills.sh 索引可陈旧**：列出的 skill 可能已在上游仓库删除/改名，安装时某 child 的 SKILL.md 不存在是上游数据漂移，**不是代码 bug**。
- 链路：前端 `workbench/src/stores/extensions.ts` + `workbench/src/features/workspace-explorer/skillGroups.ts`（`skillUpdateSpec` 组 spec）→ 容器 `container/aisc-extensions-adapter`（`skill_install_group` / `_skill_group_operation` / `_stage_skills_from_git_source` / `_skill_spec_parts`）→ `cc-switch skills install`。
- 组安装逐 child 独立（de-block，b23）：某 child missing 只标该 child `missing`，**不阻断**同 repo 健康兄弟。

## 5. 渲染管线来源（预览 / 导入）

- 唯一渲染基准 = `recordMarkdown.ts`（`renderRecordMarkdown`）+ `RecordContent.vue`；工作记录预览复用这一条管线（终端 MD 视图已按 D-22 删除）。
- 但两处喂给它的**来源不同**，这是「渲染不一致」的根：
  - **预览**：transcript markdown（`readConversationPage` 读回的 `message.text`）。
  - **markdown 导入**（`import_conversation_markdown`）：识别导出时写入的隐藏 turn 标记后，按 turn 边界重建 provider-native 记录（b29 / D-21）；**无标记的外部 md** 才走 b17 单条 user turn 兜底。
- 改「渲染一致」先确认来源是 transcript markdown；有标记的导入按 turn 重建，不是单条 user turn。

## 6. 工作区身份（三处并存、两套口径）

- 工作区身份**无单一事实源**，三处并存；改 D-2（引入 host/machine 维度）要三处一起改，别只改一处：
  - **Python reconcile/lease/registry —— 纯路径哈希**：`src/aisc/application/runtime.py:652-659` `workspace_key_for()` = `sha256(路径)`；碰撞检测 `workspace_reconcile.py:169-181`、租约 `workspace_lease_store.py:41-43`、锁 `container_registry.py:330-356` 都用这个 key。**「同路径两机碰撞」的 bug 就在这。**
  - **Rust history —— machine-aware**：`workbench/src-tauri/src/history.rs:104-112` `workspace_record_identity_key = machine_name + "\0" + path`；`machine_name`/`machine_host` 来自用户配置 `remoteMachines`（`target.rs:207-218`）。
  - **Rust data-root —— 纯路径哈希**：`workbench/src-tauri/src/data_root.rs:126-133` `workspace_hash_v1 = "sha256-v1:" + sha256(路径)`，镜像 Python `src/aisc/domain/data_root.py:62-81`。
- 全仓**无自动 host 指纹**读取（无 `/etc/machine-id`、无 Windows `MachineGuid`、无 hostname 用于身份）；唯一机器区分是 `remoteMachines` 用户配置，且只覆盖远端 SSH——本地主机无 profile。
- 改 D-2 的正确姿势：让 reconcile/lease/registry 复用 history 的 machine 维度（或统一三处），不新造第四套口径。

## 安装版验收

- 终端从 CLI 经 PTY、Rust IPC、WebView2 和 xterm 到达用户。tmux 只覆盖 CLI 侧。改动任一层后，用安装版检查首屏、键盘响应和 WebView 异常。分别记录可见窗口和隐藏窗口。
- 升级从依赖锁定经 Bundle 清单、NSIS 同目录覆盖、已安装文件校验，再到 Docker 镜像和工作区。改锁或安装规则时，检查上次发行的旧包是否残留。保留升级前数据标记及首次失败。
- [执行入口与证据范围](../../scripts/acceptance/README.md)
