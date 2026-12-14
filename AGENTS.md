# AISC 项目常驻规则

> 本文件是任何实施者（含 /implement、/implement-spec、子代理）启动时都应遵守的不变量。
> 只写「忘了就出事」的规则；需要判断的细节进工单，能机器检查的下沉到脚本或 hook。

先读[项目地图](PROJECT_MAP.md)。新计划仅用 DECISION.md，旧归档保留 decisions.md。维护文档不启动版本。

## 身份

- 主开发：wangyuncepu（收尾 = 收集贡献者 PR + 合并 + 推 preview/final 的 tag 与 Release）

## 分支与合并

- 新切片从 develop 切分支，建立 `<version>-<owner>-integration`，在途工单从该集成分支当前提交切 `<version>-bN-<topic>`。
- batch-start：主实施者与子代理在新工单开工前运行 `bash scripts/setup-subagent-worktree.sh --check-only`。基点不符先保留修改，从目标提交另建独立 worktree。多个 owner 时传入明确的集成分支。
- 只有主开发可以合入 main。
- 批次进行中把 `docs/plans/` 的改动提交到**集成分支**，不进 develop；否则集成分支与基线对同一份计划文件各改一版，合并时冲突或静默覆盖。

## 环境前置

- Workbench 通过 Docker 运行工作区。执行前检查引擎可达性，缺少 Docker 时将容器验证记为 NOT RUN。
- 供应商选择和派发改动须在真机核对终端下一条请求实际由哪家处理。Claude 和 Codex 分别验证直连与 cc-switch 路由，保留队列顺序、故障回退及实际派发证据。

## 隐藏依赖（导航指针）

- 会话 transcript 的权威位置是**数据根**（Python `src/aisc/application/data_root.py` / Rust 镜像 `workbench/src-tauri/src/data_root.rs`），**不是工作区**。
- 凡碰**会话 transcript / proxy 节点 IPC / 预览渲染 / 扩展市场 skill 安装**任一链路，先读 `docs/agents/hidden-dependencies.md`。

- 改终端交互或安装升级时，先读 [终端和安装链路](docs/agents/hidden-dependencies.md#安装版验收)，按对应链路核验。

## 门禁

- batch-verify：Windows 提交前运行 `pwsh -File scripts/agent-gates.ps1`，Linux 用 `bash scripts/local-gates.sh`，FAIL 停止，PARTIAL 记录缺项。Windows、Docker、范围验证和 CLI 升级见 [开发验证](docs/agents/dev-test.md)。
- 写/改 `docs/plans/*/HANDTEST.md` 前先读 `scripts/check-plan-consistency.sh` 的格式要求：需 `| 版本与测试范围 |` 行（值须等于 `tauri.conf.json` 版本），且 P 编号不得重复——否则 `local-gates.sh` 的 plan-consistency 步判 DRIFT。
- 实现子代理用对应平台的范围检查（Windows `-Scoped`，Linux `--scoped`），merger 合入集成分支后跑一次全量。
- 改 `container/`/`vendor/` 时，pre-commit 钩子自动跑 `tools/vendor-verify.sh`，checksum 漂移拦提交（`scripts/install-hooks.sh` 安装）。
- 改 `.vue`/`.css` 必跑 `npx vitest run src/lib/__tests__/tokens.test.ts src/domain/__tests__/layerContract.test.ts`（token 契约 + 前端分层契约）；改 `src/aisc/`/`container/` 必跑对应 pytest 模块——这是子代理完成判据，不止靠全量门禁兜底。
- Python 测试使用装有开发依赖的解释器运行 `python -m pytest`。跨工作树先按[环境自检](docs/agents/dev-test.md#环境自检)核对源码来源。

## 并行实施

用 `git worktree list` 核对各实施者工作目录独立，主 checkout 归编排者。Linux 共享构建产物时执行 `bash scripts/setup-subagent-worktree.sh [集成分支]`，由脚本核验基点并准备依赖。

## 禁区

- 不进提交：`.env`、`.env.local`、`api-keys`、`.git-credentials`、`.claude/`、`.claude_keys`、`.cc-config/`、`.aisc/`、`.claude/mihomo/`（凭据、用户配置、运行状态、构建产物）
- 不改写：已发布的 tag（v2.1.20、cli-v0.3.1 等）

## 可写范围

- 实施可写已确认工单涉及的代码、脚本、测试与文档。流程制品可写：`docs/plans/`、`docs/archive/`、`docs/releases/`、`docs/ARCHITECTURE.md`、`docs/TODO.md`、`docs/DEVLOG.md`、`docs/adr/`、`GLOSSARY.md`、`AGENTS.md`、`PROJECT_MAP.md`

## 证据

- 批次证据落在 `docs/plans/<version>-dev-plans/`。

## 测试隔离

- mock `_run_cli`/`git clone` 走安装路径的测试，必须同步 pin 掉 bundled/market 判定（如 `_is_bundled_office_hours`），否则容器里 `/opt/aisc/market/*` 状态会短路 mock、读到真包。

## 共享契约

- 版本事实源（`workbench/src-tauri/tauri.conf.json`、`src/aisc/VERSION`）由主开发独占；变更需先形成 D-N。

## 发布

- 版本事实源：Workbench → `workbench/src-tauri/tauri.conf.json`；CLI → `src/aisc/VERSION`
- 预览及正式发布前在 Windows 运行 `pwsh -File scripts/agent-gates.ps1 -Release`，Linux 用 `bash scripts/local-gates.sh --release`，只接受 PASS。CI、安装验证与结项操作见 [发布与结项](docs/agents/release-close.md)。

## Agent skills

### Issue tracker

工单与 spec 落在 GitHub（Wifabric/AISC，用 gh CLI）；用户反馈经反馈站（Wifabric/aisc-issues-feedback）进入。详见 `docs/agents/issue-tracker.md`。

### Domain docs

单上下文：根 `GLOSSARY.md` + `docs/adr/`。详见 `docs/agents/domain.md`。
