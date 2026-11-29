# AISC 隐藏依赖（子代理 brief 只指这里）

> 三类容易「想当然找错位置」的依赖，一次写清；子代理 brief 用指针指向本页，不重复粘贴。

## 1. 会话 transcript 数据根（不在工作区）

- 权威位置 = `DataRootResolver().resolve(ws).workspace_dir`。
- Python 解析：`src/aisc/application/data_root.py`；Rust 镜像：`workbench/src-tauri/src/data_root.rs`。
- Windows 默认 `%LOCALAPPDATA%\AISC\data\workspaces\<hash>\claude\projects\*.jsonl`（Codex 为 `codex/sessions/*.jsonl`）。
- 工作区 watcher 只 watch 用户工作区，**看不到**数据根；会话创建事件要单独 watch 数据根（见 Rust `ConversationWatcher`，`workbench/src-tauri/src/watcher.rs`）。

## 2. proxy_nodes IPC 链路（横切 4 层）

- 前端 `usage.proxyNodes` → `ipc.ts` → Rust `proxy_nodes`（`runtime.rs`）→ CLI `aisc network nodes`（`network.py`）→ docker exec `aisc-proxy-nodes` → mihomo `/proxies` + `/configs` 控制 socket。
- 加一个 action（`mode`/`tun`/`system-proxy`/`delay-all`）要**四层一起改**，别只改一层。

## 3. 预览渲染管线（终端 MD 视图复用预览）

- 预览 = `workbench/src/features/history/RecordContent.vue` + `recordMarkdown.ts`。
- 终端 MD 视图挂载同一个 `RecordContent`；改渲染一致性只改 `recordMarkdown.ts`，不改终端 SGR 管线（已删）。

## 4. 扩展市场 skill 安装组链路（skills.sh 语义）

- **skills.sh 的 `skillId` 是 SKILL.md 的 `name:` frontmatter 值，不是仓库目录名**（如 `gstack-ship` 实为 `ship/` 目录，`name:` 与目录名可不同）。
- **skills.sh 索引可陈旧**：列出的 skill 可能已在上游仓库删除/改名，安装时某 child 的 SKILL.md 不存在是上游数据漂移，**不是代码 bug**。
- 链路：前端 `workbench/src/stores/extensions.ts` + `workbench/src/features/workspace-explorer/skillGroups.ts`（`skillUpdateSpec` 组 spec）→ 容器 `container/aisc-extensions-adapter`（`skill_install_group` / `_skill_group_operation` / `_stage_skills_from_git_source` / `_skill_spec_parts`）→ `cc-switch skills install`。
- 组安装逐 child 独立（de-block，b23）：某 child missing 只标该 child `missing`，**不阻断**同 repo 健康兄弟。

## 5. 渲染管线来源（预览 / 终端 MD 视图 / 导入）

- 唯一渲染基准 = `recordMarkdown.ts`（`renderRecordMarkdown`）+ `RecordContent.vue`；工作记录预览与终端 MD 视图都复用这一条管线。
- 但三处喂给它的**来源不同**，这是「渲染不一致」的根：
  - **预览**：transcript markdown（`readConversationPage` 读回的 `message.text`）。
  - **终端 MD 视图**（`MarkdownOutputView.vue`）：**PTY 字节流**（`decodeStreamChunks` + `stripTerminalAnsi`），不是 transcript——终端折行/ANSI 剥离后的脏文本，与预览天然不一致。
  - **markdown 导入**（`import_conversation_markdown`）：把整段 md 写成**单条 user turn**，round-trip 丢多轮结构。
- 改「渲染一致」先确认来源是 transcript markdown，不是 PTY 流、也不是单条 user turn。
