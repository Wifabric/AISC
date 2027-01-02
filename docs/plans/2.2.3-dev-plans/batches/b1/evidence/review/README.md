# Batch 1 审查修复

2026-12-25，Windows 原生，Python 3.12.7、Rust 1.100.1、CLI 0.3.2、Serve 4。基线 `413c6555add0953cce39513eaf4d3e99e7435d61`。使用独立工作树和临时目录，无候选安装包或发布操作。

## 首测与复测

| 入口 | 首测 | 修复和复测 |
|---|---|---|
| NSIS 实际 CLI 子进程 | upgrade-preflight 成功时创建默认数据根 | 仅跳过三个安装器维护命令的退出日志。成功预检不创建目录，冲突预检原日志逐字节不变。构建和 dry-run 探测改用 runner 临时目录，安装测试取消启动时的数据根覆盖并排除恢复对话框 |
| Windows 恢复 | 单独含有效 aisc.log 的默认目录拒绝启动。无 workspaces 的 v1 备份覆盖现有历史 | 仅接受默认目录内可识别的日志，未知文件与任意项目仍拒绝。校验备份后再创建锁，错误备份不改历史、选择及目录内容 |
| 发布回放 | 九项 PASS 掩盖缺失的迁移基线，检查显示 ACCEPTED | 候选与 release-final.py 依赖的 status.py 共用校验。使用已签收七份样本逐项遗漏或篡改基线、CLI、运行、首测及干预字段均被拒绝，旧版回放保留 |
| 能力和来源 | runtime v1 但无 session 的报告全局阻断，旧端却可执行会话打开 | 缺 session 仅限制相关操作，更新缺项矩阵后通过。真实 CLI 进程重启后回读保存路径，显式缺失路径不回退，清除后选择随包路径 |
| 远端 | 原选择器 IPC 模拟不覆盖传输 | 本机 OpenSSH 连接临时 Paramiko 服务，远端当前源码 CLI 子进程只移除 session 声明。两端版本相同，远端诊断列出 session，只读 version 成功，session list 在传输前被拒绝。关闭时出现连接重置提示，未影响测试结果 |

## 复验入口

- `python -m pytest -q tests/test_applog.py tests/test_cli_logs.py tests/test_cli_fixtures.py` 32 passed、19 subtests passed。
- `python -m pytest -q tests/test_migration_acceptance.py tests/test_preview_acceptance.py tests/test_nsis_candidate.py tests/test_upgrade_preflight.py tests/test_uninstall_data.py tests/packaging/test_windows_upgrade_cleanup.py` 147 passed。临时用户目录下，独立执行 data-root doctor 和 conversation read 成功读回迁移样本。
- 在独立 HOME、APPDATA、AISC_DATA_ROOT 和指向当前工作树源码的开发启动器 AISC_TEST_CLI 下，从 workbench/src-tauri 运行 `cargo test --lib -- runtime_only_cli protocol_four_checks recovery:: saved_cli_survives selected_cli_uses capability_matrix --include-ignored --test-threads=1`，13 passed。
- 将 Paramiko 5.1.0 仅装在工作树忽略的临时依赖目录，设置当前进程 PYTHONPATH 后运行 `python scripts/acceptance/peer_probe.py`，1 passed。
- 已安装 Workbench 整机重启、真实外部主机和候选安装矩阵均 NOT RUN。P02、P03 及安装与迁移验收仍须使用同一候选。

## 范围门禁

运行 `pwsh -File scripts/agent-gates.ps1 -Scoped -Base 2.2.3-wangyuncepu-integration`，35489bc83601，PASS，274.33 秒。Python 2322 passed、76 skipped、292 subtests passed，Rust 441 passed、5 ignored，Vitest 117 文件、1107 passed，vue-tsc、计划一致性通过。已有 i18n 孤儿键提示。门禁后仅补入本记录。
