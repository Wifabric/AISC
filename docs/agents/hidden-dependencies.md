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
