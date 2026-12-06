# AISC 项目地图

> 本文件描述仓库**现在**的样子，不描述计划。每条路径用反引号包裹；check-map.sh 逐条核验路径与命令。

## 默认流程

- 默认流程：Matt 流程（推荐默认）
- 本节声明的是**默认流程**；批次启动时执行者须当场把选择摆给主开发（默认 Matt / 自定义 / 未来成熟流程），未明确改选才落默认 Matt，改选记入计划集 decisions.md 的「批次流程裁定」。

## 1. 项目与产物线

| 产物线 | 源码 | 构建入口 | 分发 |
|---|---|---|---|
| Workbench（桌面端，主线） | `workbench/`（Tauri 2 + Vue 3 + Rust） | `workbench/src-tauri/`（beforeBuildCommand `npm run build`） | Windows x64 NSIS 安装器 → GitHub Release |
| CLI | `src/aisc/` | `pyproject.toml`（setuptools，动态版本） | PyPI `aisc-cli` |

## 2. 基线与发布角色

| 引用 | 角色 | 自动化 | 核验 |
|---|---|---|---|
| main | 正式发布线，PR 合入后打正式 tag | Release / Latest | `git rev-parse --verify main` |
| develop | 开发基线，下一版起点 | — | `git rev-parse --verify develop` |
| v2.2.0（Workbench）/ cli-v0.3.1（CLI） | 上一版正式 tag | Release / PyPI | `git rev-parse --verify v2.2.0` |

## 3. 开发环境

本节分两张表：**Linux 容器测试环境**（本容器，`check-env.sh` 在此核验）与 **Windows 发布环境**（正式构建/发布，主开发在 Windows 核验，本容器标 UNVERIFIED）。

### 3.1 Linux 容器测试环境

| 组件 | 版本 | 安装·配置 | 核验方式 |
|---|---|---|---|
| Python | 3.11.2（`pyproject.toml` 要求 >=3.11） | 用 `.venv/bin/python`；系统 `python3` 未装 pytest | `.venv/bin/python --version` 返回 3.11.2；`.venv/bin/python -m pytest --version` 返回 pytest 9.2.0 |
| Node | 26.13.0（`.nvmrc` = 22；Node≥26 须 `NODE_OPTIONS=--no-experimental-webstorage`） | `workbench/node_modules` 已装 | `node --version` 返回 v26.13.0；`workbench/node_modules/.bin/vitest --version` 与 `workbench/node_modules/.bin/vue-tsc --version` 可运行 |
| Docker（必装） | NOT RUN | 本容器无 Docker（嵌套容器、无 `cap_sys_admin`）；容器复现类批次须在真机 Docker 环境验证，不得在本容器假跑 | `docker --version` 不可运行（硬前置 BLOCKED） |

Tauri 需 stable Rust、C 编译器、pkg-config 及 WebKit2GTK 4.1、GTK 3、libsoup 3、librsvg、AppIndicator、OpenSSL、xdo 开发库；本容器未激活 Rust 工具链，Rust 编译在 Windows 核验（见 §3.2）。

### 3.2 Windows 发布环境（UNVERIFIED：主开发在 Windows 核验，本容器不核验）

记录 2026-12-02 在独立 Windows x64 工作树上核验的环境。PowerShell 先运行 `. D:/AISC/.tools/use-native.ps1` 加载本机 Node、Rust、MSVC 和 Windows SDK。在仓库根将本树的 .venv/bin、D:/Git/bin 和 D:/Git/usr/bin 前置到 PATH，然后运行 Git Bash 门禁。Python 测试还须将 PYTHONPATH 设为本工作树 src 的绝对路径，防止共享依赖中的 editable 安装指向另一棵树。Node 22 无需额外参数。

| 组件 | 版本 | 安装·配置 | 核验方式 |
|---|---|---|---|
| Python（UNVERIFIED） | 3.12.9（`pyproject.toml` 要求 >=3.11） | 本机已有安装及开发依赖。工作树通过 .venv/bin 内的 Windows 启动器和 .venv/Lib 目录联接复用依赖。 | `python3 --version` 与 `python3 -m pytest --version` 分别返回 Python 3.12.9 和 pytest 9.1.1 |
| Node（UNVERIFIED） | 22.22.2（`.nvmrc` = 22） | 加载便携 Node 22。工作树通过目录联接复用与当前 npm 锁文件一致的依赖。 | `node --version`、`workbench/node_modules/.bin/vitest --version` 和 `workbench/node_modules/.bin/vue-tsc --version` 分别返回 v22.22.2、4.1.10 和 5.6.3 |
| Rust（UNVERIFIED） | 1.99.1，x86_64-pc-windows-msvc | 本机激活脚本设置 CARGO_HOME、RUSTUP_HOME、编译器及 SDK。编译测试复用已有的 `workbench/src-tauri/binaries/aisc-x86_64-pc-windows-msvc.exe` 及 `workbench/src-tauri/nsis/bundle/aisc-bundle/`。Linux CI 的目标名和准备步骤见 `.github/workflows/workbench-ci.yml`。发版时须从对应源码重新打包。 | `cargo --version` 和 `rustc --version` 均返回 1.99.1 |
| Docker（UNVERIFIED） | Docker Desktop Linux 引擎 29.7.2 | 启动 Docker Desktop，在有权访问引擎命名管道的宿主会话核验。 | `docker --version` 返回 29.7.2。`docker version` 返回 Client 和 Server 均为 29.7.2 |
## 4. 日常循环（改哪层怎么生效）

| 改动面 | 生效方式 |
|---|---|
| 前端 `workbench/src/` | `npm run dev`（vite 热更）/ `npm run build` |
| Tauri 壳 `workbench/src-tauri/` | `cargo build` / `cargo test` |
| CLI `src/aisc/` | `python3 -m pytest tests/` |
| 容器 `container/` | 重建镜像（`container/Dockerfile`） |

## 5. 门禁与快速验证

```bash
# 本地全门禁：Python 全测 + cargo test --lib + vitest + vue-tsc（需完整工具链）
bash scripts/local-gates.sh

# 快速验证：单测
python3 -m pytest tests/
```

**2026-12-02，develop 提交 206e2798。** Windows 上执行全门禁，在 Python 阶段返回 1。1905 条通过、59 条跳过、29 条失败。单独运行 Windows Rust 测试有 427 条通过、2 条忽略，Vitest 共 994 条全过，vue-tsc 及计划一致性检查均返回 0。Linux 克隆带入当前计划后执行原门禁，Python 有 1974 条通过、15 条跳过、231 个子测试通过，Node 22 前端 994 条通过，类型及计划一致性检查通过。两边均按项目门禁排除 tests/integration。Linux 缺少 Rust 工具链，该项在 Windows 运行。失败用例清单和环境见[本轮基线记录](docs/plans/next-dev-plans/BLOCKED.md)。

上次 Linux 容器记录（2026-11-28，2.2.0）中，Python、409 条 Rust 测试、Vitest 和 vue-tsc 通过，Docker 当时未装。完整 CI 定义见 `.github/workflows/`。

## 6. 架构与调用链

```text
AISC Workbench（Tauri/Vue 桌面壳）→ 引擎适配（Claude / Codex，container/ 内 wrapper）→ Docker 容器（container/Dockerfile）→ 外部模型 API
CLI（src/aisc/）→ Docker SDK（exec pty）→ 容器
```

## 7. 仓库地图

```text
<repo>/
  workbench/          桌面端（Vue 前端 + Tauri/Rust 壳）
  src/                CLI Python 包（src/aisc）
  container/          容器镜像与引擎 wrapper
  packaging/          打包与安装器（PyInstaller / NSIS）
  config/             运行时配置（cc-switch、版本 env）
  scripts/            构建 / 门禁 / 校验脚本
  tests/              Python 测试（含 integration / packaging / features）
  docs/               计划、归档、发布说明、待办、devlog、adr
  tools/              工具脚本
  vendor/             第三方依赖与许可
  .github/workflows/  CI（tests / workbench-ci / pypi-publish / nsis-installer …）
```

## 8. 常见修改流程

| 需求 | 首要入口 | 关联文件 | 验证 |
|---|---|---|---|
| 改前端交互 | `workbench/src/` | `workbench/src-tauri/`（IPC） | `npx vitest run` + `npm run build` |
| 改工作记录预览 | `workbench/src/features/history/RecordContent.vue`、`workbench/src/features/history/ConversationViewer.vue`、`workbench/src/features/history/conversationReading.ts` | `workbench/src/stores/workspaceExplorer.ts`（missingRecordPaths / WORKSPACE_ERRORS）、`src/aisc/application/conversation.py`（kind 归一） | `npx vitest run` + `python3 -m pytest tests/test_conversation.py` |
| 改终端渲染/可观测 | `workbench/src/features/terminal/Terminal.vue` | `workbench/src/stores/workspaceRuntime.ts`（paneStreams / 探针）、`workbench/src/features/terminal/stuckProbe.ts` | `npx vitest run` |
| 改 CLI 行为 | `src/aisc/` | `src/aisc/schemas/` | `python3 -m pytest tests/` |
| 改容器/引擎适配 | `container/` | `container/Dockerfile` | 重建镜像 + 对应集成测试 |
| 改技能安装 / 整组 preflight / sibling 源解析 | `container/aisc-extensions-adapter`（不在 `src/`，是容器侧脚本；`skill-install-group` 的 preflight/staging 在此） | `workbench/src/stores/extensions.ts`（spec 构造）、`src/aisc/application/extensions.py` | 容器内 `aisc-extensions-adapter skill-install-group …` |
| 改 proxy 节点 / selectable / 延迟 | `container/aisc-proxy-nodes`（不在 `src/`，是容器侧脚本） | `workbench/src/features/usage/ProxyNodes.vue`、`src/aisc/cli/commands/network.py` | 容器内 `aisc-proxy-nodes list` |

> 注意：`workbench/src/features/terminal/Terminal.vue` 是每行间空行的特殊排版（约 45% 空行），精确字符串匹配的编辑工具容易失配；改它时优先用更大的锚点或脚本定位函数边界。

## 9. 契约与状态

| 契约 | 位置 | 变更影响 |
|---|---|---|
| 版本事实源（Workbench / CLI） | `workbench/src-tauri/tauri.conf.json` / `src/aisc/VERSION` | 两条线独立定版，由 `scripts/check-version-sync.py` 校验同步 |
| Agent / Artifact 契约 | `tests/test_agent_contract.py`、`tests/test_artifact_contract.py` | 契约测试约束 CLI 对外行为 |

> 注：`workbench/package.json` 的 version 字段停留在 2.1.13，Workbench 版本事实源以 `workbench/src-tauri/tauri.conf.json` 为准。

## 10. 测试范围

| 路径 | 覆盖重点 | 命令 |
|---|---|---|
| `tests/` | CLI：契约、数据根、docker 网关、打包 | `python3 -m pytest tests/` |
| `tests/integration/` | 集成（本地门禁默认跳过） | `python3 -m pytest tests/integration/` |
| `workbench/src-tauri/` | Rust 后端 | `cargo test --lib` |
| `workbench/` | 前端（组件/逻辑） | `npx vitest run` |

## 11. 打包、CI 与发布

| 项 | 位置 | 说明 |
|---|---|---|
| CI 工作流 | `.github/workflows/` | tests / workbench-ci / pypi-publish / nsis-installer / artifact / bundle-linux-macos / cli-sidecar |
| CLI 打包 | `pyproject.toml` + `packaging/pyinstaller/` | wheel/sdist 发布 PyPI |
| 桌面打包 | `packaging/windows/`、`packaging/aisc.spec` | NSIS 安装器发布 GitHub Release |
| 容器 | `container/Dockerfile` | 工作区镜像 |

> 发布 preview/final：打 `v*` tag → `.github/workflows/nsis-installer.yml` 自动构建 NSIS 并挂 setup.exe + .sha256 到 Release（**不要手动 `gh release create`**）；核验 `gh release view` 有 asset。

## 12. 提交前检查

```bash
bash scripts/local-gates.sh
```

改 `container/` 或 `vendor/` 时，pre-commit 钩子自动跑 `tools/vendor-verify.sh` 拦 checksum 漂移（`scripts/install-hooks.sh` 安装）。

## 13. 关键索引

| 需求 | 首要入口 | 关联文件 |
|---|---|---|
| 项目说明 | `README.md` | `DEVELOP_WIKI.md` |
| 开发流程交接 | `AISC-开发流程交接.md` | `DEVELOP_WIKI.md` |
| 当前待办/悬账 | `docs/todo.md` | `docs/devlog.md` |
| 计划与交付 | `docs/plans/` | `docs/archive/` |
| 发布说明 | `docs/releases/` | — |
| 反馈站（输入源） | Wifabric/aisc-issues-feedback（文件式：索引.md + issues/，非 GitHub Issues） | 开题输入 |
