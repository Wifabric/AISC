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

## Claude 或 cc-switch 升级

改动版本清单或 Dockerfile 会触发路径检查。版本与已验证组合不一致时，先在升级镜像上执行原生选模手测，再更新 `tests/test_model_routes.py` 中的已验组合并重跑 Smoke。使用空配置 A、显式同名 B、禁用 D，检查默认选项、同名去重、B 独有模型、切换后的下一条 HTTP 请求及退出聚合后个人设置还原。自动测试的 HTTP 上游在本机模拟。真实终端与外部供应商结果单独记入当期 HANDTEST。

## Codex 启动诊断

在项目作用域的 Bash 中运行 `AISC_CODEX_DIAGNOSTICS=1 codex --version`，或在启动标签页前为容器设置同名变量。默认关闭。查看 `$CODEX_CONFIG_DIR/aisc-startup.log`，按 id 关联同一次启动。项目模式使用宿主挂载的 Codex 数据目录，临时模式随容器退出丢弃。

记录入口、阶段起止、毫秒耗时、退出码、回退类型和解析出的版本号。无法识别的版本记 unknown。仅记录交给 CLI 前的准备过程。文件接近 64 KiB 时清空旧记录，锁忙或不可写时允许丢记录。复测后取消变量。
