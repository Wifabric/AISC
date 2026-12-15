# AISC 开工与本地验证

## 首次搭建

1. 从仓库根目录开始。准备 Git、Python 3.12、Node 22 和 stable Rust。Windows 需要 Git for Windows、MSVC C++、Windows SDK、WebView2，Linux 桌面依赖见[项目地图](../../PROJECT_MAP.md#31-linux)。容器使用 Docker Linux 引擎。
2. 在 Windows 运行 `py -3.12 -m venv .tools/win-env`，激活 `. ./.tools/win-env/Scripts/Activate.ps1`。Linux 可用 `python3 -m venv .venv` 和 `source .venv/bin/activate`。在已选环境运行 `python -m pip install -e ".[dev]"`。
3. 运行 `npm --prefix workbench ci`。按[桌面说明](../../workbench/README.md)准备 CLI 和 bundle。前端命令在 workbench 运行，Cargo 命令在 workbench/src-tauri 运行。pytest 覆盖原生用例和 unittest 用例，单跑 unittest 无法替代全测。
4. 新会话使用下方工作树环境脚本或自行激活，再确认实际命中的解释器。Windows 若 pytest 临时路径过长，优先运行 `pwsh -File scripts/agent-gates.ps1`，它会在 C:\pt 下分配独立短路径。手动运行时使用全新且独占的短目录作为 `--basetemp`，pytest 会清空指定目录，切勿复用已有目录。

## 环境自检

日常文档维护可直接检查当前工作树。只有已开批的新工单才执行下节的集成分支检查。

在 Windows 仓库根目录执行以下只读检查。先运行 `. ./scripts/agent-env.ps1` 或激活独立环境。

```powershell
git status -sb
Get-Command python,node,cargo,docker | Select-Object Name,Source
python -m pytest --version
node --version
cargo --version
docker version
```

- 如果已有 Linux 虚拟环境，保留它。在 Windows 单独创建虚拟环境并激活，核对 Python 来源后再安装开发依赖。跨工作树运行时确认 `python -c "import aisc; print(aisc.__file__)"` 指向当前源码。
- Windows 检出若有大量变更，用 `git diff --summary` 检查权限，再用 `git -c core.filemode=false status -sb` 对照。仅有可执行位误报时可用 `git config --local core.filemode false`。此设置会忽略后续权限变化，需刻意跟踪脚本执行位时用 `git update-index --chmod=+x <文件>`。
- Docker 需同时看到客户端和服务端版本。缺少引擎时，依赖容器的测试记录为 NOT RUN。

## 新工单

运行 `bash scripts/setup-subagent-worktree.sh --check-only`。脚本从唯一活动计划匹配本地集成分支，显示版本、目标、HEAD、工作区和领先落后数。多个 owner 或只有远端跟踪分支时在命令后追加完整分支名，如 `origin/2.2.2-implementation-integration`。检查基于本地 Git 引用，远端有新进展时先更新引用。新工单起点不符时另建工作树。续做已有提交时核对工单起点与提交历史。

## Windows 与 Docker Desktop

在目标工作树根目录执行。需要 Python 3.11+、Git for Windows、Docker Desktop Linux 容器和本地 AISC 工作区镜像。默认基底为 `super-claude:latest`，可用 `-BaseImage` 指定包含对应 cc-switch 的镜像。首次构建联网安装依赖，后续复用 Docker 缓存。

| 命令 | 覆盖 |
|---|---|
| `./scripts/dev-test.ps1 -Smoke` | 真实 CLI 版本、Codex 更新入口及日志、vendor、模型派发和启动回归 |
| `./scripts/dev-test.ps1 -Scoped` | 从宿主 Git 计算范围后运行相关门禁，需要 origin/develop |
| `./scripts/dev-test.ps1 -Full` | 所有本地门禁，按实际环境列出缺项 |
| `pwsh -File scripts/agent-gates.ps1 -Release` | Windows 原生发布检查，要求本机工具链、Git Bash 和网络 |

Linux 可用 `python3 scripts/dev-test.py smoke`、`scoped`、`full`，原生门禁用 `bash scripts/local-gates.sh`。容器以临时索引和对象库保存当前文件，包含未忽略的新增文件。遇到未跟踪的敏感配置路径会中止。只传当前树，不传历史和宿主 Git 配置。容器内 Git 提交仅为测试快照。运行时禁网，不挂载 Docker socket。镜像不预装 Rust，工具链或 Docker 诊断缺失时按 PARTIAL 处理。

范围检查合并已提交、暂存、未暂存和未跟踪路径。N/A 表示范围外。直接运行 Linux 脚本时日常 PASS 和 PARTIAL 都返回 0，务必保留结果行。失败返回非零，发布时 PARTIAL 返回 3。若缺 Rust 检查，可在干净候选提交上指定环境变量 `AISC_RUST_CI_RUN` 为 Workbench CI 运行编号，再运行发布检查。需要已认证的 gh。脚本核对仓库、工作流、提交、最新尝试、rust 作业与 Cargo test 步骤，接受 push 或手工触发的成功运行。记录结果链接，其他检查照常执行。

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

每次执行都输出 .tools/gates 下独立目录的 gate.log、gate-result.json 和 evidence.md。缺结束标记或运行期间 HEAD、分支、工作区状态改变为 UNKNOWN。工具缺项的 PARTIAL 返回 3。仅 PASS 返回 0。报告分别记录 Bash 退出码和外层进程退出码，失败标记始终拦截。记录包含本机路径，外发前先脱敏。

## Windows 工单依赖与清理

在 Windows PowerShell 先加载 . ./scripts/agent-env.ps1。新工作树和本地集成工作树须同一基点。用 Git Bash 执行 bash scripts/setup-subagent-worktree.sh 初始化，再加 --check-only 验证。指定分支时使用本地集成分支名。脚本复用集成树的 node_modules、binaries 和 nsis/bundle，检查 Node 22+ 的原生 Rollup、esbuild、Vitest、Python 3.11+、pytest、MSVC Rust 和目标目录。仅验证不会建连接。拒绝与登记目标不符的连接。登记仅支持 ~/.codex/worktrees/工单名/AISC。

合入并确认所有进程退出后，在集成树运行 python scripts/worktree-tools.py finish 工单名 预检。加 --apply 才会执行归档和清理。分支未合入、未知连接、未提交文件或未归类的忽略文件都会中止。核验 .tools/worktree-archive/工单名/提交/manifest.json，确认门禁与日志摘要。保留工单分支，不清理未登记的历史目录。遇到异常先保留现场，禁止强制删除。集成树退役前把归档迁出。

## 文档归档检查

从仓库根运行 `python scripts/check-doc-layout.py` 查看目录归属、发布说明去向、空目录和 Markdown 本地链接问题。完整计划检查用 `bash scripts/check-plan-consistency.sh`，本地门禁与 Documentation CI 均调用它。脚本只报告问题，不移动文件。

- 按 Git 路径大小写核对受跟踪的项目 Markdown 和 docs 下未忽略的新文档。检查行内链接、引用定义、标题和显式锚点。围栏、行内示例、外部网址和第三方文档不计入。复杂 Markdown 与外站可访问性仍需人工核对。
- 版本间只留计划索引。专题文件确需临时保留时，在索引独占一行写 `<!-- keep-plan: topic.md | 保留理由 -->`。只接受单文件，不能豁免整棵旧计划。
- 发布说明以 CLI 与 Workbench 两个版本事实源为准，活动版本允许同版正式稿和 preview.N。活动期若另有仍在使用的发布说明，在索引登记 `<!-- keep-release: v0.1.0.md | 渠道和保留理由 -->`。结项时移除登记并核对归档。

## 本机维护检查

2026-12-14 在 Windows 核对了单一 develop 工作树。已安装的 pre-commit 钩子用于 vendor 校验。根 .venv 留给 Linux，本机便携工具、测试证据和工单快照位于被忽略的 .tools。使用 agent-env.ps1 后先确认源码来自本树。构建、依赖与 Rust target 按仓库忽略规则处理，pytest 可用 `-p no:cacheprovider` 避免写入缓存。

日常全量门禁不含 integration、浏览器布局矩阵、安装版交互或发布依赖探活。请按改动面另外核对。只读维护不触发 CI 发布。手动诊断、验收和旧版升级基线脚本即使没有直接调用者也可能是复验入口，清点时同时查工作流、包脚本和历史工单。
