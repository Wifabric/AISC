# AISC 开工与本地验证

## 新工单

运行 `bash scripts/setup-subagent-worktree.sh --check-only`。脚本从唯一活动计划匹配本地集成分支，显示版本、目标、HEAD、工作区和领先落后数。多个 owner 或只有远端跟踪分支时在命令后追加完整分支名，如 `origin/2.2.2-implementation-integration`。检查基于本地 Git 引用，远端有新进展时先更新引用。新工单起点不符时另建工作树。续做已有提交时核对工单起点与提交历史。

## Windows 与 Docker Desktop

在目标工作树根目录执行。需要 Python 3.11+、Git for Windows、Docker Desktop Linux 容器和本地 AISC 工作区镜像。默认基底为 `super-claude:latest`，可用 `-BaseImage` 指定包含对应 cc-switch 的镜像。首次构建联网安装依赖，后续复用 Docker 缓存。

| 命令 | 覆盖 |
|---|---|
| `./scripts/dev-test.ps1 -Smoke` | 真实 CLI 版本、Codex 更新入口及日志、vendor、模型派发和启动回归 |
| `./scripts/dev-test.ps1 -Scoped` | 从宿主 Git 计算范围后运行相关门禁，需要 origin/develop |
| `./scripts/dev-test.ps1 -Full` | 所有本地门禁，按实际环境列出缺项 |
| `./scripts/local-gates.ps1 -Release` | Windows 原生发布检查，要求本机工具链、Git Bash 和网络 |

Linux 可用 `python3 scripts/dev-test.py smoke`、`scoped`、`full`，原生门禁用 `bash scripts/local-gates.sh`。容器以临时索引和对象库保存当前文件，包含未忽略的新增文件。遇到未跟踪的敏感配置路径会中止。只传当前树，不传历史和宿主 Git 配置。容器内 Git 提交仅为测试快照。运行时禁网，不挂载 Docker socket。镜像不预装 Rust，工具链或 Docker 诊断缺失时按 PARTIAL 处理。

范围检查合并已提交、暂存、未暂存和未跟踪路径。N/A 表示范围外。日常 PASS 和 PARTIAL 都返回 0，务必保留结果行。失败返回非零，发布时 PARTIAL 返回 3。若缺 Rust 检查，可在干净候选提交上指定环境变量 `AISC_RUST_CI_RUN` 为 Workbench CI 运行编号，再运行发布检查。需要已认证的 gh。脚本核对仓库、工作流、提交、最新尝试、rust 作业与 Cargo test 步骤，接受 push 或手工触发的成功运行。记录结果链接，其他检查照常执行。

## Claude、Codex 或 cc-switch 升级

改动版本清单或 Dockerfile 会触发路径检查。版本与已验证组合不一致时，先在升级镜像上执行原生选模手测，再更新 `tests/test_model_routes.py` 中的已验组合并重跑 Smoke。运行 `python scripts/release-runtime.py`，通过三个本机模拟上游检查故障回退、停用与重新启用、调序、空队列和重启。两个真实终端均从 B 首位的 /model 菜单手选，再将 A、模型留空的 C 先后调至首位。分别核对菜单、实际接收方、请求模型及错误。真实终端与外部供应商结果单独记入当期 HANDTEST。

## Codex 启动诊断

在项目作用域的 Bash 中运行 `AISC_CODEX_DIAGNOSTICS=1 codex --version`，或在启动标签页前为容器设置同名变量。默认关闭。查看 `$CODEX_CONFIG_DIR/aisc-startup.log`，按 id 关联同一次启动。项目模式使用宿主挂载的 Codex 数据目录，临时模式随容器退出丢弃。

记录入口、阶段起止、毫秒耗时、退出码、回退类型和解析出的版本号。无法识别的版本记 unknown。仅记录交给 CLI 前的准备过程。文件接近 64 KiB 时清空旧记录，锁忙或不可写时允许丢记录。复测后取消变量。

## Windows 工作树与分层验证

在工作树根目录运行 `. ./scripts/agent-env.ps1`。Git common dir 用来定位主检出，当前工作树的 src 优先。便携工具默认兼容主检出的 .tools/preview3，可用 -ToolRoot 或 AISC_TOOL_ROOT 改路径。设置仅对当前进程及其子进程有效。每个工作树单独运行 `npm --prefix workbench ci`，首次在 workbench 安装 `npx playwright install chromium --only-shell`。

- 工单验证用 `pwsh -File scripts/agent-gates.ps1 -Scoped -Base <集成起点SHA>`，包含提交差异、暂存、未暂存和未追踪路径。省略 Base 用 origin/develop。运行前先确认引用已更新。
- 集成验证省略参数跑全量。涉及前端布局时额外执行 `npm --prefix workbench run test:layout`。Workbench CI 的 frontend 任务也运行 Chromium 布局矩阵。
- 发布前在干净的目标提交运行 `pwsh -File scripts/agent-gates.ps1 -Release`。需要 Docker Linux、super-claude:latest 和 aisc-dev-test:local。测试镜像缺失或版本过期时在仓库根执行 `python scripts/dev-test.py prepare`，使用最小构建上下文更新本地测试镜像标签。版本取自 config/versions.env。
- 发布门禁强制执行真实版本检查、tmux 原生选择并派发、双引擎原生代理故障回退、重启双向撤挂与复用、浏览器布局和依赖检查。可单跑 `python scripts/release-runtime.py` 诊断容器部分。安装后按[发布验收](release-close.md)运行独立检查。

每次执行都输出 .tools/gates 下独立目录的 gate.log、gate-result.json 和 evidence.md。缺结束标记或运行期间 HEAD、分支、工作区状态改变为 UNKNOWN。工具缺项的 PARTIAL 返回 3。仅 PASS 返回 0。记录包含本机路径，外发前先脱敏。

## Windows 工单依赖与清理

在 Windows PowerShell 先加载 . ./scripts/agent-env.ps1。新工作树和本地集成工作树须同一基点。用 Git Bash 执行 bash scripts/setup-subagent-worktree.sh 初始化，再加 --check-only 验证。指定分支时使用本地集成分支名。脚本复用集成树的 node_modules、binaries 和 nsis/bundle，检查 Node 22+ 的原生 Rollup、esbuild、Vitest、Python 3.11+、pytest、MSVC Rust 和目标目录。仅验证不会建连接。拒绝与登记目标不符的连接。登记仅支持 ~/.codex/worktrees/工单名/AISC。

合入并确认所有进程退出后，在集成树运行 python scripts/worktree-tools.py finish 工单名 预检。加 --apply 才会执行归档和清理。分支未合入、未知连接、未提交文件或未归类的忽略文件都会中止。核验 .tools/worktree-archive/工单名/提交/manifest.json，确认门禁与日志摘要。保留工单分支，不清理未登记的历史目录。遇到异常先保留现场，禁止强制删除。集成树退役前把归档迁出。
