# 开题前置检查

检查对象为独立 Windows 工作树上的 develop 提交 206e2798。2026-12-01 执行 version-cycle 0.5.4 的检查脚本。

| 检查 | 结果 | 证据与处理 |
|---|---|---|
| check-boundaries.sh | 通过 | 项目合入权限、可写范围、禁区、发布引用及门禁声明齐备。Matt 工单与领域说明文件均存在，项目地图声明默认 Matt。 |
| check-configured.sh | 未通过 | 报项目地图、开发环境和发布凭据三项。当前只能确认 GitHub 读取成功；发布权限未经验证。 |
| check-map.sh | 未通过 | 67 个路径可解析，两项未生成：Linux CLI sidecar、NSIS bundle 目录。项目地图里的 python3 命令未在本次 Git Bash 上解析。 |
| check-env.sh | 未通过 | 项目地图使用 Linux 的 .venv/bin/python，本工作树未配齐该解释器、pytest 与 cargo；地图标为必装的 Docker 项检查失败。Windows 宿主另查到 docker.exe，但未连上 Docker Desktop Linux 引擎。 |

## 本机复核与流程观察

已启动 Windows 上现有的 Docker Desktop，随后从宿主查询到 Server 29.7.2。本机引擎已可达；上表保留首次检查结果。项目地图的 Docker 条目描述上一开发容器的状态。Windows 上的解释器路径、Rust 工具链、sidecar、NSIS bundle 及发布身份仍需在实际构建环境复核。读取仓库成功只能证明读取权限。

试用 version-cycle 时观察到，同一张项目地图混合了上一容器的检查结果和项目环境要求，更换宿主后可能出现脚本结果与宿主实况不同。周五讨论时可用本次 Docker 启动前后的记录作例子。本版的范围、交付点及规格草案已落盘，预览验收尚未执行。

## 2026-12-02 宿主复检

独立工作树和 origin/develop 的本地引用均为 `206e2798ae93a301cf56f724999cc924916ba32d`。已按这棵树实际使用的工具更新项目地图。源码导入位置指向本工作树的 src。Windows 编译测试复用了依赖锁文件相同的工作树中的 node_modules 和旧版编译资源。该 NSIS 资源记录的 CLI 版本为 0.3.1.dev0，当前源码为 0.3.2。预览和正式安装包须分别按对应源码构建。

| 宿主检查 | 结果 | 证据 |
|---|---|---|
| check-boundaries.sh | PASS（0） | 项目边界声明齐备。 |
| check-map.sh | PASS（0） | 69 个路径、3 个命令全部解析。 |
| check-env.sh | PASS（0） | Python 3.12.9、pytest 9.1.1、Node 22.22.2、Rust/Cargo 1.99.1 均能运行。另在宿主运行 docker version，Client 和 Server 均为 29.7.2。 |
| check-configured.sh | PASS（0） | 首次宿主复检因 gh 未登录返回 1。用户随后登录官方 GitHub CLI。在同一宿主运行 git rev-parse --git-dir，正确指向本工作树。gh auth status --active 和 gh api user 均返回 0，登录账号为 isaacgao4396。再次执行整体检查返回 0。贡献分支 push 的 dry-run 成功。项目声明主开发为 wangyuncepu，打 tag 和发布 Release 的权限仍待核实。 |
| bash scripts/local-gates.sh | FAIL（1） | Windows 在 Python 阶段停止。1905 通过、59 跳过、29 失败。单独以项目 Python 路径复核 Rust 427 通过、2 忽略，Vitest 112 个文件共 994 条全过，vue-tsc --noEmit 返回 0。 |
| bash scripts/check-plan-consistency.sh | PASS（0） | 脚本另有两条关于工作树位置与清理的提醒。 |
| 隔离 Linux 上的 Python 基线 | PASS（0） | 用已有 aisc-handtest:2.1.20-preview.3 镜像，克隆 206e2798 到容器内临时目录，按 pyproject.toml 的 dev 依赖准备离线 wheel。测试容器关闭外网，未挂宿主 Docker socket。Python 3.11.2、pytest 9.2.0 运行 `python3 -m pytest tests -q --ignore=tests/integration --tb=short`，1974 条通过、15 条跳过、231 个子测试通过，76.03 秒。 |

凭据复检在 Windows 宿主进程中运行。该进程加载了 D:/AISC/.tools/use-native.ps1，其中设置 NO_PROXY=*，然后把 D:/AISC/.tools/github-cli-v2.106.0/bin 加入该进程 PATH，使用 D:/Git/bin/bash.exe 执行检查。其他代理设置下的网络可达性需单独验证。

同日又在断网 Linux 容器运行原项目的 `bash scripts/local-gates.sh`，代码固定为 `206e2798`。首次克隆遗漏尚在本地的当前计划，脚本在计划一致性检查退出。第二次带入当前计划，并使用锁文件安装的依赖与 Node 22.23.3，脚本返回 0。Python 1974 项通过、15 项跳过，前端 994 项全部通过，类型及计划一致性检查通过。脚本按自身规则跳过了容器中缺少工具链的 Rust 测试；此项有上表 Windows 原生运行结果。历史 i18n 孤立键为非阻断提示。

### Windows 的 29 条失败

下表按 pytest 测试名列出。方括号内是失败的参数；分组中的每个参数各算一条。

| 测试模块 | 失败的测试名（省略 test_ 前缀） |
|---|---|
| test_b7_docker_staging.py（24） | npm_incomplete_or_wrong_generation_closure_uses_online_pins[false_identity, old_companion, wrong_arch]、npm_respects_user_override_and_alias_version_from_manifest、npm_uses_exact_pin_and_declared_codex_alias_despite_old_archives、geodata_local_and_fallback_are_verified_and_commit_pinned[True, False]、geodata_checksum_mismatch_fails_instead_of_installing[True, False]、geodata_missing_checksum_entry_fails、stage_reads_ssot_verifies_all_arches_then_removes_old_version、stage_failed_group_keeps_previous_payloads_unchanged[download, mihomo_digest, geodata_digest, missing_digest]、mihomo_ignores_stale_local_pin_and_fetches_exact_target_arch、yazi_ignores_wrong_arch_and_old_pin_instead_of_first_zip、cc_manual_build_does_not_let_unrelated_preset_override_pin、cc_resolver_receipt_selects_exact_asset_and_verifies_local_digest、cc_resolver_rejects_wrong_arch_even_when_preset_exists、stage_supports_default_host_and_explicit_arch[-arches0, --arch arm64-arches1]、stage_publish_failure_rolls_back_all_previous_payloads、stage_verifies_digests_without_gnu_sha256sum_on_host。 |
| test_build_network_contracts.py（2） | probe_direct_mode_marks_proxy_off、probe_records_healthy_and_dead_sources。测试在工作树根生成了带 Windows 盘符的临时目录。 |
| test_extensions_adapter.py（1） | run_cli_injects_proxy_without_overriding_explicit_env。单测重跑时，显式代理预期为 http://explicit:1，实际为 http://127.0.0.1:7890。 |
| test_stage_npm.py（1） | shell_rejects_bad_mirror_bytes_and_preserves_old_family。 |
| test_workflow_contract.py（1） | yazi_distribution_payload_is_staged_not_tracked。单测重跑时 git ls-files 返回 128。 |

## preview.5 #3/R10-2 视觉 SPEC 与后端冲突（2026-12-05）

**状态**：blocked。R10-2 实施子代理按「验证 gate」完成事实调查后判定 **adapter 不支持持久顺序**，未提交任何代码（工作区干净）。

**声明**（`SPEC-provider-ui-visual.md` / D-18）：把 per-model 首选/备份降级为「卡片顺序 = 全局回退链」，去掉独立「模型路由」编辑器与「聚合候选」池。

**事实**（证据逐条）：
- `ModelRoutingSettings.providers[]`（`workbench/src/lib/ipc.ts:434`）无顺序字段；`queue_enabled` 是「是否入池」布尔（`container/lib/model_routes.py:118`），非链位置。
- routing op `control`（`container/lib/model_routes.py:217`）只接受 `get|mode|save|eligibility|pending|decide`，无 reorder。
- DB `sort_index`（`container/aisc-cc-provider:164` `ORDER BY sort_index, id`）可读不可写，全仓无写路径。
- `aggregate_providers`（`model_routes.py:176-182`）排序键 `not is_current`，current 被强制排第一，用户顺序会被覆盖。
- routing 模式回退来自 per-model `rules`，且 `mode=routing` 硬性要求 rules 非空（`:274`）——删编辑器后 routing 无目标来源。
- 前端 `orderSeq`（`workbench/src/stores/ccSwitchUi.ts:32`）是内存假顺序，切 agent 即清。

**待裁项**：见 decisions.md U-13（补后端 vs 撤回 D-18 简化）。

**影响**：r10-1 已合入的「路由/聚合 已启用 + 顺序号」徽章，在「撤回 D-18」方向下需去掉顺序号、改为仅「已启用」徽章（顺序号语义失效）。
