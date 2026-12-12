# AISC 项目常驻规则

> 本文件是任何实施者（含 /implement、/implement-spec、子代理）启动时都应遵守的不变量。
> 只写「忘了就出事」的规则；需要判断的细节进工单，能机器检查的下沉到脚本或 hook。

## 身份

- 主开发：wangyuncepu（收尾 = 收集贡献者 PR + 合并 + 推 preview/final 的 tag 与 Release）

## 分支与合并

- 从 develop 切分支；命名 `<version>-bN-<topic>` 或 `<version>-<owner>-integration`。
- 只有主开发可以合入 main。
- 批次进行中把 `docs/plans/` 的改动提交到**集成分支**，不进 develop；否则集成分支与基线对同一份计划文件各改一版，合并时冲突或静默覆盖。

## 环境前置

- Docker 是运行时硬前置（Workbench 靠 `docker exec` 跑工作区）。本开发容器无 Docker（嵌套容器、无 `cap_sys_admin`）时，`PROJECT_MAP.md` §3 已标「必装」并如实记 `NOT RUN`；容器复现类批次（如 b22/b23）须在真机 Docker 环境验证，不得在本容器假跑。
- **adapter 派发判据**：容器无 Docker → 路由/聚合 adapter 派发记 `NOT RUN` → 真机 HANDTEST 兜底；「活动供应商选择/派发」类改动验收必含真机字段级 HANDTEST 项（终端下一条请求由哪家处理），容器只能覆盖 `model_routes` 单元层。


## 隐藏依赖（导航指针）

- 会话 transcript 的权威位置是**数据根**（Python `src/aisc/application/data_root.py` / Rust 镜像 `workbench/src-tauri/src/data_root.rs`），**不是工作区**。
- 凡碰**会话 transcript / proxy 节点 IPC / 预览渲染 / 扩展市场 skill 安装**任一链路，先读 `docs/agents/hidden-dependencies.md`（四类隐藏依赖一次写清，不重复粘贴）。

## 门禁

- 提交前：`bash scripts/local-gates.sh`
- 全量：`bash scripts/local-gates.sh`
- 任一红即停。
- 写/改 `docs/plans/*/HANDTEST.md` 前先读 `scripts/check-plan-consistency.sh` 的格式要求：需 `| 版本与测试范围 |` 行（值须等于 `tauri.conf.json` 版本），且 P 编号不得重复——否则 `local-gates.sh` 的 plan-consistency 步判 DRIFT。
- 实现子代理跑 `bash scripts/local-gates.sh --scoped`（只测改动面）；merger 合入集成分支后跑一次全量 `bash scripts/local-gates.sh`。
- 改 `container/`/`vendor/` 时，pre-commit 钩子自动跑 `tools/vendor-verify.sh`，checksum 漂移拦提交（`scripts/install-hooks.sh` 安装）。
- 改 `.vue`/`.css` 必跑 `npx vitest run src/lib/__tests__/tokens.test.ts src/domain/__tests__/layerContract.test.ts`（token 契约 + 前端分层契约）；改 `src/aisc/`/`container/` 必跑对应 pytest 模块——这是子代理完成判据，不止靠全量门禁兜底。
- Python 测试用 `.venv/bin/python -m pytest ...`（系统 `python3` 未装 pytest）；worktree 内也用主 checkout 的同一解释器。

## 子代理 worktree

- 派 implementer 子代理前，worktree 需 symlink 三处 gitignored 构建产物：`workbench/node_modules`、`workbench/src-tauri/binaries/aisc-x86_64-unknown-linux-gnu`、`workbench/src-tauri/nsis/bundle/aisc-bundle`；否则子代理跑不了 cargo check / 全量 vitest。
- worktree 基点可能陈旧（不一定是集成分支 tip）。子代理开工前先 `git rev-parse HEAD` 与集成分支 tip 比对，不一致先 `git fetch origin <integration> && git reset --hard origin/<integration>` 再开始。
- 上述 symlink + 基点校验一次性执行：`bash scripts/setup-subagent-worktree.sh [<integration-branch>]`。
- 并行子代理须各自落在隔离 worktree（`isolation: "worktree"`）；开工第一步 `git worktree list` 自证自己在 `.claude/worktrees/` 下、不在主 checkout。主 checkout 只归编排者，勿在上面实施（曾发生 b36 落在主 checkout 致污染）。
- implementer 子代理跑门禁/测试要**前台跑完再 commit evidence**（别放 background——后台完成不保证唤醒子代理 finalize，会卡在 staged evidence，需编排者手动补 commit + TaskStop）。

## 禁区

- 不进提交：`.env`、`.env.local`、`api-keys`、`.git-credentials`、`.claude/`、`.claude_keys`、`.cc-config/`、`.aisc/`、`.claude/mihomo/`（凭据、用户配置、运行状态、构建产物）
- 不改写：已发布的 tag（v2.1.20、cli-v0.3.1 等）

## 可写范围

- 可写：`docs/plans/`、`docs/todo.md`、`docs/devlog.md`、`docs/adr/`、`GLOSSARY.md`、`AGENTS.md`、`PROJECT_MAP.md`

## 证据

- 批次证据落在 `docs/plans/<version>-dev-plans/`。

## 测试隔离

- mock `_run_cli`/`git clone` 走安装路径的测试，必须同步 pin 掉 bundled/market 判定（如 `_is_bundled_office_hours`），否则容器里 `/opt/aisc/market/*` 状态会短路 mock、读到真包。

## 共享契约

- 版本事实源（`workbench/src-tauri/tauri.conf.json`、`src/aisc/VERSION`）由主开发独占；变更需先形成 D-N。

## 发布

- 版本事实源：Workbench → `workbench/src-tauri/tauri.conf.json`；CLI → `src/aisc/VERSION`
- **发布后验证**：全新安装 + 覆盖升级由主开发在 Windows 执行、或明确裁定跳过（容器无 Windows，不可做）。
- 发布前门禁：`bash scripts/local-gates.sh --release`（全量门禁 + `scripts/check-release-deps.sh`：3 件离线依赖当前版 vs 最新版 + 备用镜像探活；红即停）
- 监听 CI 构建：轮询 `gh run view <id> --json conclusion` 判 `success/failure`；别用 `gh run watch --exit-status | tail`（管道退出码被 tail 吞掉，误判成败）
- **任何判断成败的命令都别接 `| tail`**：`bash scripts/local-gates.sh 2>&1 | tail` 同理，门禁 `exit 1` 被 `tail` 的 `exit 0` 吞掉；要判成败就 `set -o pipefail` 或直接看 `ALL GREEN`/`FAILED` 标记。

### 结项归档

- 计划集归档：`docs/plans/<version>-dev-plans/` → `docs/archive/<version>-dev-plans/`
- 合入 main：结项时先确认 develop CI 绿（`gh run list --branch develop --workflow=workbench-ci.yml --json conclusion` 判 `success`），红则先修再合；绿后 `git checkout main && git merge --no-ff develop && git push origin main`，使 main 反映本轮已发布版本
- 清理 superseded 的 prerelease：`gh release delete <tag> --yes`（删 GitHub Release 条目，git tag 保留不删）
- 清理开发分支：删当次产生的 `<version>-*` 分支（本地 `git branch -D` + 远端 `git push origin --delete`），保留 develop/main 与 tag
- 回写反馈站状态：`Wifabric/aisc-issues-feedback`，改 `status`/`updated_at` + 追加「开发者回复」，索引不手改（自动同步）

## Agent skills

### Issue tracker

工单与 spec 落在 GitHub（Wifabric/AISC，用 gh CLI）；用户反馈经反馈站（Wifabric/aisc-issues-feedback）进入。详见 `docs/agents/issue-tracker.md`。

### Domain docs

单上下文：根 `GLOSSARY.md` + `docs/adr/`。详见 `docs/agents/domain.md`。
