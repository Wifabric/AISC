> 原日志 L1–2 · [时间线](../../DEVLOG.md)

# AISC — 开发日志

> 原日志 L1186–1216 · [时间线](../../DEVLOG.md)

# 版本双轨与阶段开发流程规约（2026-09-18，用户裁定）

- **CLI（`aisc-cli`）**：自 **0.1.0** 起独立定版。版本迭代按需进行，**版本号由
  Claude 掌控**（0.x 语义：minor = 功能，patch = 修复/维护）。
- **Workbench**：退出 CLI 版本联动，**维持原 2.1.12 版本号线**独立演进
  （`workbench/src-tauri/tauri.conf.json`）。
- **大阶段命名**：以 Workbench 版本号命名当前大阶段（当前 = **v2.1.12 阶段**）；
  一个大阶段内可包含多个 CLI 版本迭代（0.1.0、0.1.1、…）。
- 连带机械项（待实施，随 0.1.1 发布处置一并落）：版本四件套降为 CLI 三件套
  （`src/aisc/VERSION` + `tests/fixtures/cli/envelope-version.json` +
  `docs/releases/v<VERSION>.md`）；`tauri.conf.json` 恢复 2.1.12 并退出
  `scripts/check-version-sync.py`；plans 目录改按阶段命名
  （`docs/plans/0.1.1-dev-plans/` → `2.1.12-dev-plans`）。
- **阶段开发流程**（同日二次裁定）：
  - **阶段启动**：用户与 Claude 讨论范围后在 `docs/plans/<workbench版本号>-dev-plans/`
    建阶段计划文件夹，按 vibe-coding-skill 标准文件组织（模板 PRD /
    IMPLEMENTATION_PLAN / PROGRESS / LESSONS 等，Full/Focused 分流按 skill 规则）。
    **后续开发永远以文档为准开展**——代码与文档漂移时先改文档再改码。
  - **CLI 版本全权委托**：开发过程中用户不管控 CLI 版本号；Claude 有必要时随时
    发版、变更版本号；不确定时提请用户裁定。
  - **收尾由用户宣布**（本阶段 plan 全部闭环后）；Claude 收尾清单：①全部开发与
    远程同步、推送后 CI 全绿（补充）；②本阶段成果发布为 **preview 版本**——CLI tag
    用 `.devN` 后缀（artifact.yml 自动标 prerelease；pypi-publish final-only 门使其
    止步 TestPyPI，不碰正式 PyPI）（补充：preview 形态具体化）；③todo 当前版本条目
    全部标记完成（未完成项显式转期，不强制打勾）（补充）；④devlog 更新；⑤已完成
    plans 移入 `docs/archive/` 按版本归档。
  - **正式 final 发布不在收尾清单内**：时机由 Claude 判断（preview 验证通过后），
    流程仍走 §11.2 + main 合并批准门（补充，填补流程空档）。
  - 注：`-rc` 后缀 tag 当前不会被 artifact.yml 标为 prerelease（仅 `-dev`/`.dev`
    命中）；preview 统一用 `.devN` 形态，如需 rc 先补 workflow 判断。

> 原日志 L1991–2150 · [时间线](../../DEVLOG.md)

# Stage 7 (2026-08-17) — Windows Data Root（AISC Next Follow-up，分支 stage-7-windows-data-root）

> 规划入口：`docs/plans/aisc-next-followup/stage-7-windows-data-root/`。把初始化/运行产生的配置、状态、runtime、日志、缓存、artifact、诊断和迁移文件统一收纳到 `%LOCALAPPDATA%\AISC\data`，workspace 只留用户文件；提供旧布局迁移。证据台账：`stage-7-windows-data-root/acceptance.md`。
> **总门 PASS（2026-08-17）**：A-DATA01..05 真机全过 + 用户 Workbench 手测确认。

- **7a contract**：`aisc.data-root/v1` 纯域契约 + 只读 `DataRootResolver`（Python SSOT
  `src/aisc/{domain,application}/data_root.py`，Rust mirror `workbench/src-tauri/src/data_root.rs`）：
  平台默认根（Win `%LOCALAPPDATA%\AISC\data`，跨平台 XDG）、`AISC_DATA_ROOT` override
  校验（绝对路径/无空白/与 workspace 双向不重叠，fail closed）、reparse segment 拒绝、
  `sha256-v1` 全量 workspace hash（目录名冒号→连字符，Windows 合法）、契约布局目录映射；
  Python/Rust 共享向量 fixture `tests/fixtures/data-root/hash-vectors.json`（CJK/emoji/UNC）。
  未接线——现行为不变（接线在 7e）。本地门：pytest 17+8 subtests / cargo data_root 8 /
  全量 572 OK + 181+7×3。
- **7b storage**：`adapters/data_root_store.py` 统一存储 API：幂等 `prepare` 契约骨架、
  跨进程 fail-closed `file_lock`（msvcrt/fcntl，error_code 可参数化以便 7e 保留
  STATE_LOCK_TIMEOUT 语义）、rel 路径校验（artifacts validator）、原子 UTF-8 写
  （同目录 temp + fsync + replace）、损坏隔离 `*.corrupt`、写前 reparse 链复检（TOCTOU
  防御）；稳定错误码下沉 domain。未改现有 writer（7e）。本地门：store 12 passed
  （含子进程持锁超时用例）/ 全量 584 OK。
- **7c legacy-scan**：`domain/data_migration.py`（known-owned allowlist + 瞬态集 +
  目标映射 + `aisc.data-migration/v1` manifest，from_dict 对错误
  schema/version/state/classification fail closed）+ `application/legacy_scan.py`
  只读 walker：owned/unknown 计算 sha256、冲突按 hash 比较（同字节仍 owned、异字节
  conflict）、无 AISC 初始化标记的同名目录判 foreign（只报告不迁移）、symlink/junction
  不穿透、AF_UNIX socket（reparse tag）计瞬态。真实 workspace 实扫 **3127 owned /
  8 transient / 0 unknown / 0 conflict**，实扫反哺 allowlist（补
  `.claude/{.claude.json,.factory-version}` 与 daemon.sock 处理）。执行/回滚在 7d。
  本地门：legacy 11 passed + 18 subtests / 全量 595 OK。
- **7d migration**：`application/data_migration.py` 两阶段执行器（staging 复制 + SHA-256
  校验 → 同卷原子 `os.replace` 提交；manifest `migrations/<ws>.json` 先落 prepared、
  逐条推进、崩溃可 resume；取消保留可恢复 manifest；全迁移命名空间写只读
  `.aisc-migrated` 重定向标记；rollback 只删 manifest 内且 hash 未变的目标、恢复
  quarantine、清标记；unknown 仅在显式 `--quarantine-unknown` 下 copy→verify→删源）+
  CLI `aisc data-root doctor|migrate --dry-run|--apply|rollback`（冲突/未同意 unknown/
  空间不足/源变更均稳定错误码非零退出）。真实 workspace dry-run：3127 文件/~62MB、
  零冲突零 unknown。本地门：executor 13 + CLI 5 passed / 全量 613 OK。
- **7e wiring**：五步接线——(1) registry/state 适配器改「root=state 目录」，
  `workspace_state_dir` 边界 + legacy 首用收养 + `_resolve_root` 消除 stop/ps 与 run
  的注册表双轨；(2) config workspace 层 canonical 优先 + legacy 回退；(3) artifact
  注册表统一到 `<data-root>/artifacts`（Python/Rust 双侧 legacy 读回退）；
  (4) Workbench `config_dir`→`app_state_dir`（Roaming 收养/回退）+ 诊断包 `dataRoot`；
  (5) 容器 project 态四个 data-root 挂载（entrypoint 挂载优先、旧宿主回退
  `/root/app`），宿主预建目标、fail closed；DATA-01 回归门（挂载 argv + workspace
  零新增）。修测试封闭性：7 模块注入 hermetic data root（此前真实 LOCALAPPDATA 被
  写入）。本地门：全量 620 OK / cargo 183+7×3 / workspaces 污染 0。
- **7f gate（真机）**：A-DATA01..05 全 PASS——fresh workspace 经 CLI+60 并发注册+**真实
  容器跑**（super-claude:latest + 新 entrypoint/wrapper bind-mount + 四 data-root 挂载）
  保持零新增，data root 收全量（claude 2171/codex 479/cc-switch 479+db+daemon 态）；
  用户实际 legacy workspace 副本 3127 文件迁移/幂等/回滚全链路；并发 60 写入零丢失；
  CJK/emoji/空格/359 字符长路径迁移 PASS、junction 拒绝。**根因修复**：镜像内旧
  cc-switch wrapper 硬编码 `HOME=/root/app` 回写 workspace → 改 `/proc/mounts` 挂载
  检测推导 HOME（`586aa24`，含显式 `--apply` flag）。发布前提：release 镜像重建烧入
  新 entrypoint+wrapper。本地全量门：Python 621 / cargo 183+7×3 / vitest 213 /
  vue-tsc 干净。
- **7f 手测期间的三个连环修复**：① 泄漏测试写进真实 `%LOCALAPPDATA%\AISC\data\config`
  的垃圾 onboarding 文件触发 `UnsupportedSchema` 死锁向导 → 无 schema_version 的文件
  按损坏隔离+空态（`5899a8c`）；② `+` 新建 tab 菜单被 tabbar 滚动容器裁剪（Stage 6
  UX-02 回归，非 Stage 7）→ Teleport + zoom 补偿（`aa10cd0`）；③ 镜像重建后仍污染 →
  覆盖桥挂了陈旧 `target/debug/aisc-bundle` 暂存把新镜像降级 → **移除覆盖桥、镜像为
  容器脚本唯一事实源**（`aa7ca34`），并用真实 sidecar 完整流程（start→session→stop）
  对新镜像复验全净。**用户手测 PASS 确认（2026-08-17）**。
- **启动序列**：followup 计划入库（`5ec13bb`）；`aisc-next` 整体归档
  `docs/archive/completed/aisc-next`（`e0af206`）；实测 fresh 初始化 workspace 清单
  （`.aisc/.claude/.codex/.cc-switch/.local`，~3130 文件/~69MB）入 02-domain-contract。

# Stage 6 (2026-08-16) — UI / a11y / 可观测性 / 发布收口（AISC Next，分支 stage-6-ui-release-convergence）

> 规划入口：`docs/plans/aisc-next/stage-6-ui-release-convergence/`。在新增工作流稳定后统一
> 视觉/响应式/a11y/诊断并完成跨阶段发布门。证据台账：`stage-6-ui-release-convergence/acceptance.md`。
> **此为上一步之后的 aisc-next 七阶段收尾阶段。**

- **6a KI-1 查因**：`engine_reachable` 改经 Docker Desktop 自带 CLI 路径（ProgramFiles/
  LOCALAPPDATA `resources\bin`）解析，回退 PATH；失败返回 redacted `engineDetail`，
  向导就地显示"引擎探测详情"（不再静默 starting）。
- **6b tokens（UX-01）**：`--space-*/--font-*/--radius-*/--shadow-*/--z-*/--duration-*`
  设计 token 集 + 状态色；全组件精确迁移（零视觉变化）；`tokens.test.ts` 门禁。
- **6c responsive（UX-02）**：Compact<640/Standard/Wide>1100 按有效 box 宽度
  （viewport/zoom）；`data-tier` 驱动 compact 规则；TabBar 横向滚动。
- **6d a11y（UX-03）**：`useDialogA11y` focus trap + opener restore；全局
  prefers-reduced-motion + xterm smooth-scroll 归零；右键菜单 Menu/Shift+F10 键盘开启。
- **6e i18n（UX-04/05）**：顶栏 status + sidebar sessionState 裸 enum → i18n 映射；
  CSS zoom rem 迁移 **NO-GO**（D6-09，保留 zoom）。
- **6f observability（REL-01）**：有界 op 耗时环（run_control/env/start_docker 喂入）+
  `op_traces`；`diagnostic_bundle` allowlist 脱敏包（导出前展示清单）；DoctorDialog 最近
  操作 + 导出按钮。
- **6g migration（REL-03）**：settings/onboarding/artifact previous-version fixture
  测试；history v1→v2 已有覆盖；unsupported schema fail-closed。
- **遗留**：KI-1（Docker ready 检测，待用户最终确认探测详情）、KI-2（初始化引导界面需
  重新手测，暂不处理）、ISO-1（离线安装包做 ISO，未实现）——见 `aisc-next/todo.md`。
- **本地门**：pytest 508 / cargo 194 / vitest 213 / vue-tsc 干净；CI 对 `e8cb233`（`--no-ff`
  合并）全绿（Workbench CI / Bundle Linux·macOS / NSIS）。

# Stage 5 (2026-08-16) — Installer 与首次启动引导（AISC Next，分支 stage-5-onboarding-installer）

> 规划入口：`docs/plans/aisc-next/stage-5-onboarding-installer/`。专业、简洁、失败可恢复的首次使用体验：NSIS 安装器 + schema 版本化的 Tauri 首次向导（环境/工作区/Agent/可选网络/Runtime/完成）。证据台账：`stage-5-onboarding-installer/acceptance.md`。

- **5a onboarding state（ONB-01）**：`onboarding.json`（status/current/completed/skipped/last_error_code/source）跨进程锁 + atomic replace；corrupt 隔离、高版本 fail-closed、升级保留完成态。
- **5b NSIS handoff（INS-01）**：安装器只做文件/PATH/sidecar/WebView2/Docker 引导，写非敏感 handoff（`InstallerSource/InstalledVersion/FirstRun/DockerHint`），不配置 workspace/provider/runtime。
- **5c 环境就绪（ONB-02）**：CLI / Docker installed / Engine ready 分离；Docker 缺失时向导一键 winget 安装（await 完成 + 真实错误 + `CREATE_NO_WINDOW`）；WebView2 三根注册表探测；`env_readiness`/`env_poll_engine`。
- **5d workspace/agent（ONB-03/04）**：新建/选择/最近恢复 + Agent readiness 语义映射（不暴露 secret）。
- **5e 网络（ONB-05）**：direct/host proxy/container TUN + 显式确认 + skip/revoke。
- **5f runtime（ONB-06）**：preflight/冲突审查/可恢复。
- **5g 完成 + 重开（ONB-07/08）**：完成进入工作区；Settings 可重开向导；handoff 非事实（Workbench 二次验证）。
- **两轮手测修复**：`3383dbb`（第 1 轮：Docker 安装 UX/WebView2 检测/首启竞态）+ `641bc67`/`bae03fc`（第 2 轮：欢迎页配置读取恢复、CLI 全发现、实时轮询、**离线安装包**（内置 Docker Desktop 安装器，mihomo 式）、**Windows toast**（安装完成/引擎就绪））。
- **遗留 KI-1**：向导环境步骤仍可能无法实时识别 Docker ready（引擎可达却显示 starting）→ 记录 `aisc-next/todo.md`，Stage 6 优先查因（已加探测详情诊断）。
- **本地门**：pytest 508 / vitest 205 / cargo 186 全绿；CI 对 develop `4c0d60a`/`bae03fc` 全绿（Workbench CI / Bundle / NSIS）。

# Stage 4 (2026-08-16) — Python DockerGateway（AISC Next，分支 stage-4-docker-gateway）

> 规划入口：`docs/plans/aisc-next/stage-4-docker-gateway/`。在不改变 Python 控制面所有权的前提下统一 Docker 结果、错误与 backend，逐步减少 subprocess 文本解析。证据台账：`stage-4-docker-gateway/acceptance.md`。

- **4a 契约（DG-01/02）**：`DockerGateway` runtime Protocol + `domain/gateway.py` operation envelope（operation_id/backend/exit_code/duration/stable error/cleanup/timed_out）+ 8 个类型化结果；`DockerExecutor = DockerGateway` 兼容别名（D4-02）；`create_docker_gateway('auto'|'sdk'|'cli')` 工厂。
- **4b/4c query+lifecycle SDK 化（DG-03/07）**：Fake docker-py client（recording + fault injection）驱动 `SdkGateway` 的 preflight/inspect/list/start/stop/remove/wait；`wait_container` 修复 `requests.ReadTimeout`（非 `DockerException`）逃逸 → 稳定 `DOCKER_ERR_TIMEOUT`；remove 已不存在容器幂等。
- **4d interactive（DG-04）**：`open_interactive` 从委托改为自持完整 SDK 生命周期（exec_create→start→AISC_RESIZE_FILE 初始+轮询 resize→原始流→inspect→join 收尾），无资源泄漏。
- **4e Build 基准 + NO-GO（DG-05）**：`scripts/bench/build-bench.py` 真实 daemon 离线基准——CLI p50 578/p95 1192/max 1260 vs SDK p50 92/p95 1844/max 2039；SDK 中位数优势来自缓存层复用、尾部更差 → **Build 保持 CLI backend**（决策文档 `build-benchmark-decision.md`）。
- **4f release gates（DG-06/08）**：auto/sdk/cli flag 可回滚、application 不感知 backend（backend 仅存诊断 envelope）；全库回归 508 passed；D4-08 未满足（无三平台实机 + 未删除重复实现）前保留 CLI backend，30 处 `RealDockerExecutor` 调用点零改动。
- **本地门**：pytest 508 / vitest 176 / cargo 170 全绿；CI 对 `989f297`（`--no-ff` 合并）全绿（Workbench CI / Bundle / NSIS / cli-sidecar）。

# Stage 3 (2026-08-15 ~ 2026-08-16) — Workspace Explorer 与 Agent Artifact（AISC Next，分支 stage-3-workspace-artifacts）

> 规划入口：`docs/plans/aisc-next/stage-3-workspace-artifacts/`。让用户能浏览当前工作区，并可靠发现、打开、Reveal、复制 Agent 交付物路径。证据台账：`stage-3-workspace-artifacts/acceptance.md`。

- **3a `aisc.artifact/v1`（ART-01/02）**：Python domain schema + `aisc artifact record/list/inspect/clear-session`；session-scoped JSONL registry 在宿主数据目录（`%LOCALAPPDATA%/aisc/artifacts`），不污染 workspace（A-ART04）；relative/create/modify/delete/rename/missing/duplicate 矩阵。
- **3b Rust 索引与 containment（ART-05/06）**：`artifact.rs` versioned index（revision/lock/atomic replace/corrupt isolation）、`workspace.rs` canonical containment（symlink/junction/UNC/case 越界拒绝）、preview budget 与 secret redaction；IPC `workspace_list/open/preview/reveal/copy`。
- **3c lazy 树 + Artifact 面板（WX-01/02/04）**：懒加载树（分页 200、dirs-first、ignore 默认集）、文件动作、Artifacts 面板按 Deliverable/Source change/Generated/Unattributed 分组。
- **3d watcher（WX-03）**：notify 递归 watch + debounce/coalesce/overflow→bounded rescan；只报告 unattributed 投影，不伪造 Agent provenance。
- **3e Artifact Skill（ART-03）**：内置 Skill 约束分类、登记、最终人类可读清单；明确"不是事实数据库"；Agent 只提交 workspace-relative path。
- **3f 键盘/APG（WX-05）**：递归可见树 + Arrow/Home/End/Enter/Space/Shift+F10 roving 键盘。
- **手测修复轮**：
  - `c390b1a` watcher 噪音忽略（任意层级 node_modules/target）、实时树、文件夹右键、初始化竞态、Skill 相对路径。
  - `dce222a` overlay drawer（不挤压终端）、artifact_refresh 修复（面板长期为空）、分页计算修正、watcher 携带 kind、容器绝对路径归一化、Tauri 剪贴板右键。
  - `8b4c9f1` **右键菜单在 `ui.font_scale≠1`（CSS zoom）下移出视口的根因修复**（除以 live .app zoom）；`.claude/.codex/.cc-switch/.local/tmp` 默认排除 + `ui.explorer_ignore` 设置贯穿 Rust listing/watcher/前端；临时文件（`foo.tmp.1234`/`file~`/`.swp` 等）三层过滤；空目录不进产物面板；同名 basename（created+modified / 不同路径 / manifest×unattributed）显示相对路径；产物行去按钮（单击预览/双击打开/右键菜单）。
- **本地门**：pytest 463 / vitest 176 / cargo 170 全绿；Windows 实机手测 PASS（右键/排除/临时文件/同名路径）。
- **注意**：容器内不安装 `aisc`（拒绝嵌套）；容器侧靠 watcher 的 unattributed 投影兜底，manifest 事实来源是宿主侧 `aisc artifact record`。

# Stage 1 (2026-08-14) — Frontend Data Plane（AISC Next，分支 stage-1-frontend-data-plane）

> 规划入口：`docs/plans/aisc-next/stage-1-frontend-data-plane/`。将前端从单体协调器拆为可测投影，建立有界高频终端数据面。

- **S1.1 分层（F-01）**：`domain/__tests__/layerContract` 依赖边界契约（组件禁引 runtime/provider/docker/history/settings IPC）；App.vue 收紧为按名 import。
- **S1.2 PTY 数据面（F-02）**：pty spawn 失败返回结构化错误且无 child 泄漏；writer 通道硬上限 bounded（cargo lib 114）。
- **S1.3 输出批处理（F-03）**：`domain/streamBuffer`（appendWithBudget，4 MiB/4096 chunk 预算，截断终态）+ 非响应式 pending 队列 + rAF 批量 flush（单次数组替换）；Terminal 显示“输出已截断”提示。
- **S1.4 生命周期（F-04）**：openPane channel 事件按 sessionId 归属校验，reopen 后旧 channel 迟到事件丢弃。
- **S1.5 状态投影（F-05）**：runtimeFreshness 测试（迟到低 seq 丢弃、stale 保留快照、fresh 恢复）。
- **S1.6 a11y（F-06）**：TabBar 嵌套 button 修复（tab 容器 + 单一 role=tab 激活按钮 + 独立关闭/重开按钮）+ 3 结构测试。
- **S1.7 基准（F-07）**：10 MiB 输出 fixture 吞吐（本机 8ms < 2s 硬门）、字节/chunk 预算、逐字节计数完整。
- **S1.8 harness（F-08）**：Fake Channel 驱动 store 的 channel→pending→rAF→paneStreams 链路 + sessionId guard（runtimeStream）。
- **本地门**：vitest 148 / pytest 428 / cargo lib 114 全绿。ConPTY/soak 手测与 CI 实跑待用户（B-A10/B-A11/B-A12）。

# Stage 0 (2026-08-14) — Baseline Gates（AISC Next，分支 stage-0-baseline-gates）

> 规划入口：`docs/plans/aisc-next/`。本阶段固定可重复基线、契约 fixture、CI 触发、资源预算和 redaction 门禁，不交付终端新功能。

- **S0.1 基线清单（B-01）**：`scripts/baseline/`（probe/manifest/run_baseline）——确定性 BaselineManifest（仅 `generated_at` 可变）、fixture SHA-256、`--strict` fail-closed 不覆盖上次 PASS；`tests/test_baseline.py` 10 通过。Windows 11 手测 `complete`（python/node/npm/rustc/cargo/docker/git 全绿）；WSL fail-closed 验证（缺关键工具 exit 1、无 latest.json）。
- **S0.2 契约 fixture（B-02）**：`tests/fixtures/cli/` 7 个 `aisc.cli/v1` 共享 fixture（envelope 正例/错误/JSONL/unknown/unsupported/错误码清单），Python(9)/Rust(7)/TS(6) 三端消费同一文件。
- **S0.3 CI 门禁（B-03）**：workbench-ci cli job 增加 Unix baseline `--strict` + artifact 上传；path filters 覆盖 `scripts/baseline`、`tests/fixtures`、契约测试；`test_workflow_contract.py` 9 通过。
- **S0.4 资源基线（B-04）**：`scripts/soak/soak.py`（p50/p95/max + hard deadline，可注入 runner）与 8 个测试；Rust `read_capped` truncation + 控制面预算冻结（stdout 8MB / stderr 64KB）。
- **S0.5 redaction（B-05）**：`tests/fixtures/redaction/denylist.txt` denylist 矩阵（Rust 不泄漏 + marker 存在）；redact 新增 `Bearer <jwt>` OAuth 形状；Python 冒烟断言 CLI 输出无 secret。
- **本地门**：pytest 428 / vitest 128 / cargo lib 112 全绿。CI 实跑与 merge 待用户确认（B-A11/B-A12）。
