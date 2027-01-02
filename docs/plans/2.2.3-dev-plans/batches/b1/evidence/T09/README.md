# T09 · 分阶段安装恢复

2026-12-25，Windows x64，分支 2.2.3-b1-t09，基点 6ef6deabea5a9f6eb1beadc4d325ce05affc28f0。本记录随实现提交。工作树检查通过，Python 源码指向本工作树。只在临时目录、内存注册表及模拟构建 IPC 验证。

| 入口与预期 | 首测和干预 | 复测 |
|---|---|---|
| 安装事务写入 PATH、卸载注册后抛错，恢复原值、类型、文件及键存在状态 | 首测残留新 PATH。登记写入意图后再写，回滚仅还原仍匹配本次写入的值，清理新建空键。调整夹具，仅在发布阶段抛错，另测撤销受阻 | PASS，45，保留原有空产品键，移除新建卸载键及目标目录 |
| PATH 撤销受阻，保留原件和脱敏诊断 | 首测只有 files.jsonl，无原件。增加独立副本及恢复摘要核验，保留文件索引与 failure.json | PASS，46，保留 uninstall-ui.exe 原内容。另测重命名后内容不符，46，记录 verification |
| CLI 和安装窗口区分失败阶段，已恢复可重跑，受阻提示先确认恢复 | CLI 首测退出 43 但无阶段信息。增加固定阶段标识，NSIS 只显示白名单对应的中英文说明 | PASS，损坏包返回 43 和 stage，重试可安装。真实界面待验 |
| 首次构建失败保留程序，允许重建 | 首测未说明程序状态。补中英文提示，复用重建和重新检查入口 | PASS，点击重建使用同一标签，成功后失败提示消失 |

脱敏日志样例为 `{"failed_step":"registration","rollback_blocked":["path"],"exit_code":46}`。不写异常文本、注册值或绝对路径。保留目录中编号对应 files.jsonl，已移回原位的文件副本带 .copy。日志目录自身不可写时仍返回 46，不能保证写入日志。注册表快照只在事务期间保存在内存。

- `python -m pytest tests/test_installer_static.py tests/packaging/test_artifact.py tests/test_upgrade_preflight.py -q -rs`，164 passed，1 skipped（平台不支持符号链接）。
- 直接通过 node 调用工作树 Vitest（全局 npx.cmd 缺少 npm 依赖），buildProgressRebuild、upgradeRebuild、tokens、layerContract 和 src/i18n，22 passed。
- 独立 CARGO_TARGET_DIR，Tauri bundle --ci -b nsis --no-sign 编译通过。复用已有 Workbench 和 sidecar，版本 2.2.2，SHA256 7408EDD46027DCD242611E9F2D5821924D5972E478AE3A4834595D997228EA19。仅验证模板，不可安装或用作候选。无 Actions 运行标识。

P09 隔离 Windows 虚拟机真实占用、写入、注册、PATH、回滚核验和 Docker 构建故障矩阵均 NOT RUN。待 T10 同一候选重建 sidecar 后核验，保留安装前后文件、注册、PATH、数据快照和失败日志。未在宿主安装、卸载或注入故障。

范围门禁 `pwsh -File scripts/agent-gates.ps1 -Scoped -Base 2.2.3-wangyuncepu-integration` 通过，69d981f9e9ee，375.52 秒。Python 2281 passed / 76 skipped，Rust 432 passed / 3 ignored，Vitest 1107 passed，vue-tsc 与计划一致性通过。
