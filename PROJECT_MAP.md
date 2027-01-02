# AISC 项目地图

> 当前发布基线为 Workbench 2.2.2，活动计划为 [Workbench 2.2.3 · 宿主代理与运行可靠性](docs/plans/2.2.3-dev-plans/README.md)。[日常验证](docs/agents/dev-test.md) · [架构](docs/ARCHITECTURE.md) · [协作职责](docs/workflows/development-roles.md) · [发布与结项](docs/agents/release-close.md)
>
> [跨版待办](docs/TODO.md) · [开发时间线](docs/DEVLOG.md) · [计划](docs/plans/README.md) · [历史证据](docs/archive/README.md)

## 默认流程

- 默认流程：Matt 流程（推荐默认）
- 默认仅作推荐。主开发逐项澄清、裁定范围并宣布开批后，明确选择 Matt、自定义或其他成熟流程。新计划在 DECISION.md 留痕。

## 1. 项目与产物线

| 产物线 | 源码 | 构建入口 | 分发 |
|---|---|---|---|
| Workbench（桌面端，主线） | `workbench/`（Tauri 2 + Vue 3 + Rust） | `workbench/src-tauri/`（beforeBuildCommand `npm run build`） | Windows x64 NSIS 安装器 → GitHub Release |
| CLI | `src/aisc/` | `pyproject.toml`（setuptools，动态版本） | PyPI `aisc-cli` |

## 2. 基线与发布角色

| 引用 | 角色 | 自动化 | 核验 |
|---|---|---|---|
| main | 结项时合入已发布的 develop，保留合并历史 | 合并不创建 Release | `git rev-parse --verify main` |
| develop | 开发基线，下一版起点 | — | `git rev-parse --verify develop` |
| v2.2.2（Workbench）/ 内嵌 CLI 0.3.2 | 正式版，标签来自 develop | GitHub Release | `git rev-parse --verify v2.2.2` |

## 3. 开发环境

### 3.1 Linux

使用 Python 3.11+ 独立虚拟环境、Node 22、stable Rust 和 Git。桌面构建另需 GTK 3、WebKit2GTK 4.1、AppIndicator、OpenSSL、librsvg 等开发库。涉及容器时必须核实 Docker 服务端。安装与自检见[开发验证](docs/agents/dev-test.md)。本次只在 Windows 核验。

### 3.2 Windows 开发环境

从仓库根目录打开 PowerShell。按[首次搭建](docs/agents/dev-test.md#首次搭建)准备依赖，运行 `. ./scripts/agent-env.ps1` 后核对实际命令来源。Linux 和 Windows 的 Python 虚拟环境不能混用。已有其他工具链时见[环境自检](docs/agents/dev-test.md#环境自检)。

| 组件 | 2026-12-14 本机检查 | 核验方式 |
|---|---|---|
| Python | 3.12.7，pytest 9.2.0 | `python --version`、`python -m pytest --version` |
| Node | 22.24.0，主版本见 `.nvmrc` | `node --version` |
| Rust | Cargo 1.100.1，桌面编译还需要 MSVC 和 Windows SDK | `cargo --version` |
| Docker Desktop（容器验证必装） | Linux 引擎 29.10.1 | `docker --version` 和 `docker version`，检查 Server 是否可达 |

版本记录来自已加载开发工具链的会话。首次启动桌面端须先[准备 CLI 与 bundle](workbench/README.md)。

## 4. 日常循环（改哪层怎么生效）

| 改动面 | 生效方式 |
|---|---|
| 前端 `workbench/src/` | `npm run dev`（vite 热更）/ `npm run build` |
| Tauri 壳 `workbench/src-tauri/` | `cargo build` / `cargo test` |
| CLI `src/aisc/` | `python -m pytest tests/` |
| 容器 `container/` | 重建镜像（`container/Dockerfile`） |

## 5. 门禁与快速验证

Windows 统一使用 `pwsh -File scripts/agent-gates.ps1`，见[报告与范围](docs/agents/dev-test.md#windows-工作树与分层验证)。Linux 使用下列命令。

```bash
# 本地全门禁：Python（排除 integration） + cargo test --lib + vitest + vue-tsc（需完整工具链）
bash scripts/local-gates.sh

# 快速验证：单测
python -m pytest tests/
```

**2026-12-14**　Workbench 2.2.2 已发布，正式版[验收记录](docs/archive/2.2.2-dev-plans/final.md)和[复盘](docs/archive/2.2.2-dev-plans/WRITEBACK.md)已归档。新版本开题前，计划一致性检查核对当前版本的阶段 6 归档。操作见[发布与结项](docs/agents/release-close.md)。

`scripts/local-gates.sh` 当前没有预存 Python 失败白名单。门禁排除 integration，未执行项与发布证据分别记录。

## 6. 架构与调用链

桌面前端经 Tauri 命令进入宿主服务，CLI 处理工作区与容器操作，容器内的引擎经直连或 cc-switch 路由访问上游。改动前核对[状态、调用链与安全边界](docs/ARCHITECTURE.md)及[隐藏依赖](docs/agents/hidden-dependencies.md)。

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
| 改工作记录预览 | `workbench/src/features/history/RecordContent.vue`、`workbench/src/features/history/ConversationViewer.vue`、`workbench/src/features/history/conversationReading.ts` | `workbench/src/stores/workspaceExplorer.ts`（missingRecordPaths / WORKSPACE_ERRORS）、`src/aisc/application/conversation.py`（kind 归一） | `npx vitest run` + `python -m pytest tests/test_conversation.py` |
| 改终端渲染/可观测 | `workbench/src/features/terminal/Terminal.vue` | `workbench/src/stores/workspaceRuntime.ts`（paneStreams / 探针）、`workbench/src/features/terminal/stuckProbe.ts` | `npx vitest run` |
| 改 CLI 行为 | `src/aisc/` | `src/aisc/schemas/` | `python -m pytest tests/` |
| 改容器/引擎适配 | `container/` | `container/Dockerfile` | 重建镜像 + 对应集成测试 |
| 改技能安装 / 整组 preflight / sibling 源解析 | `container/aisc-extensions-adapter`（不在 `src/`，是容器侧脚本；`skill-install-group` 的 preflight/staging 在此） | `workbench/src/stores/extensions.ts`（spec 构造）、`src/aisc/application/extensions.py` | 容器内 `aisc-extensions-adapter skill-install-group …` |
| 改 proxy 节点 / selectable / 延迟 | `container/aisc-proxy-nodes`（不在 `src/`，是容器侧脚本） | `workbench/src/features/usage/ProxyNodes.vue`、`src/aisc/cli/commands/network.py` | 容器内 `aisc-proxy-nodes list` |


## 9. 契约与状态

| 契约 | 位置 | 变更影响 |
|---|---|---|
| 版本事实源（Workbench / CLI） | `workbench/src-tauri/tauri.conf.json` / `src/aisc/VERSION` | 两条线独立定版，由 `scripts/check-version-sync.py` 校验同步 |
| Agent / Artifact 契约 | `tests/test_agent_contract.py`、`tests/test_artifact_contract.py` | 契约测试约束 CLI 对外行为 |

> 注：`workbench/package.json` 的 version 字段停留在 2.1.13，Workbench 版本事实源以 `workbench/src-tauri/tauri.conf.json` 为准。

## 10. 测试范围

| 路径 | 覆盖重点 | 命令 |
|---|---|---|
| `tests/` | CLI：契约、数据根、docker 网关、打包 | `python -m pytest tests/` |
| `tests/integration/` | 集成（本地门禁默认跳过） | `python -m pytest tests/integration/` |
| `workbench/src-tauri/` | Rust 后端 | `cargo test --lib` |
| `workbench/` | 前端（组件/逻辑） | `npx vitest run` |

## 11. 打包、CI 与发布

| 项 | 位置 | 说明 |
|---|---|---|
| CI 工作流 | `.github/workflows/` | [触发条件与渠道](docs/agents/release-close.md#打包与渠道) |
| CLI 打包 | `pyproject.toml` + `packaging/pyinstaller/` | wheel/sdist 发布 PyPI |
| 桌面打包 | `workbench/src-tauri/nsis/` | NSIS 安装器发布 GitHub Release |
| 容器 | `container/Dockerfile` | 工作区镜像 |

> 发布须主开发独立授权。按[发布步骤](docs/agents/release-close.md)核对目标提交、CI、标签和安装器摘要。

## 12. 提交前检查

按[平台运行门禁](#5-门禁与快速验证)。

改 `container/` 或 `vendor/` 时，pre-commit 钩子自动跑 `tools/vendor-verify.sh` 拦 checksum 漂移（`scripts/install-hooks.sh` 安装）。

## 13. 关键索引

| 需求 | 首要入口 | 关联文件 |
|---|---|---|
| 项目说明 | `README.md` | `docs/ARCHITECTURE.md` |
| 开发验证 | [本地验证](docs/agents/dev-test.md) | [桌面端](workbench/README.md) |
| 发布与结项 | [操作说明](docs/agents/release-close.md) | [历史交接](docs/archive/2.1.20-dev-plans/AISC-开发流程交接.md) |
| 当前待办/悬账 | `docs/TODO.md` | `docs/DEVLOG.md` |
| 计划与交付 | `docs/plans/` | `docs/archive/` |
| 发布说明 | `docs/releases/` | [历史说明](docs/archive/releases/) |
| 反馈站（输入源） | Wifabric/aisc-issues-feedback（文件式：索引.md + issues/，非 GitHub Issues） | 开题输入 |
