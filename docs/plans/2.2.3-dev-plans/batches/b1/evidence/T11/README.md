# T11 · P11 脱敏回放

Windows、Python 3.12，独立工作树 2.2.3-b1-t11，基线 56a884703d5c9bb8ec3e31f67b6fd3949ade2240。使用 pytest 临时目录、合成摘要及脱敏报告，未运行安装器、接触个人数据、构建候选或发布。无实际运行标识或安装包 SHA256。

- 首测在 2.2.3-preview.1、2.2.3 和 2.10.0-preview.1 上用旧覆盖通过样本，三次预期 BLOCKED，实得 PENDING。新报告接入前七份报告被旧入口的五份上限拒绝。
- 复测执行 python -m pytest tests/test_migration_acceptance.py tests/test_preview_acceptance.py -q，85 passed。通过 release-final.py 使用的 status.check 回放七份完整样本，未签收为 PENDING，匹配签收后为 ACCEPTED。逐份删除均不能复核该记录。逐项删除九个必测结果、混包、重复、缺身份均拒绝。逐项 FAIL 或 NOT RUN 均保留原值并阻断。无干预及文件干预复测分别保留 first_status=FAIL、automation=PASS、干预分类及上次摘要，均 BLOCKED。
- 执行 python scripts/acceptance/status.py docs/archive/2.2.2-dev-plans，归档索引 preview7.md ACCEPTED，与原结论一致。fresh NOT RUN 仍为 D-58，recovery FAIL 仍为 D-59。归档未提供原始报告，旧报告回放另用脱敏测试样本。
- 报告格式见 scripts/acceptance/README.md，真实候选接线与隔离实测归 T12，未执行。

## 2026-12-26 · 集成分支入口复验

20:34–20:35（UTC+8），Windows、Python 3.12.7，`d675542ebebd522975feb9247e059abdc8559f49`。已核实导入本仓 src，非文档文件与 .538 源提交 `fcc1a8a1` 一致。开发侧回放通过，仅适用于报告判定，不代表主开发签收或 .538 安装验收。

1. `python -m pytest -q -v tests/test_migration_acceptance.py tests/test_preview_acceptance.py`，86 passed。包含旧覆盖判定、七份报告逐份缺失、迁移身份和首测追溯。再次运行 `python scripts/acceptance/status.py docs/archive/2.2.2-dev-plans`，与历史记录一致。仅核对归档索引，没有旧版原始报告，未重跑历史安装。
2. 在临时目录用 [迁移回放夹具](../../../../../../../tests/test_migration_acceptance.py) 生成七份脱敏报告，按下表修改输入，通过独立进程运行 `python -B scripts/acceptance/status.py <临时计划目录> --reports <各报告>`。逐项核对[命令行实测输出](entry-replay.txt)，34 项均符合预期。输出列为场景、进程退出码和结果末行。退出 0 还需检查业务状态。

| 输入 | 数量 | 实测 |
|---|---:|---|
| 完整七份，未签收 | 1 | PENDING |
| 保留旧覆盖通过，逐一移除迁移检查 | 9 | 拒绝，退出 1 |
| 九个步骤分别置 FAIL 和 NOT RUN | 18 | BLOCKED |
| 替换安装包摘要 | 1 | 拒绝，退出 1 |
| 缺失整份迁移报告，旧覆盖通过 | 1 | BLOCKED |
| 首测失败后复测通过，分别记录无干预、文件、配置、依赖干预 | 4 | BLOCKED |

宿主留存 `F:\AISC-QA\Evidence\b1-P11-538-20261226203415.log`、`b1-P11-entry-20261226203530.py` 及同名日志。仅使用合成数据，未创建真实预览记录或签收裁定。

## 2026-12-27 · .542 主开发核对用回放

20:44:55–20:45:17（UTC+8），主开发选择第 1 项，Codex 在 Windows 宿主代启动 [P11 入口](../../../../HANDTEST.md)。执行 `powershell.exe -NoProfile -File F:\AISC-QA\Evidence\P11-542.ps1`，退出 0。Python 3.12.7，工作树 `d3fa317c169dc03346c51017d5fe3ac7e0d3992d`，执行前干净，非文档内容与 [候选](../../acceptance.md) `66e02ff0a243dd76bd2087adae189ffb73f33bac` 一致。运行 `52095072310-1`，安装包 SHA256 `3a748638976766b60dd56c7d71167b02f2c49e8de947e5a7ee3c176b7c8a5a94`。

[59 行脱敏输出](review-542.txt)按行转存为 UTF-8。宿主原件 `F:\AISC-QA\Evidence\P11-542-review-20261227-204455-916.log` 的 SHA256 为 `a7897f937e90ea3e62aa31b34f01120a5b8f842de901393553546a844c9b8eb8`。与开发侧试跑分开保留。

| 行 | 预期及实测 |
|---|---|
| 3–4 | 归档仅核对索引，2.2.2 preview7 维持 ACCEPTED，D-58、D-59 原状态保留。独立合成旧版五份报告 PENDING，新版只有旧覆盖记录 BLOCKED |
| 5–39 | 与[预期输出](entry-replay.txt)逐行一致。34 组中完整未签收 1 组 PENDING，缺步骤或混包 10 组被拒绝，失败、未测、缺整份迁移或首测失败后复测共 23 组 BLOCKED |
| 41–58 | .542 迁移原件 PASS。异包 1、缺项 9、回滚失败或未测 2、干预 1、轮次或提交或摘要不符 3，合计 16 份异常副本全部拒绝。原始输入摘要 4/4 未变 |

本轮未干预或重测。临时报告中的失败、缺项和干预是对照样本。原始报告、来宾和安装包均未改动。脚本无权写入整批人工结论或签收记录。

主开发 wangyuncepu 核对三组结果后[确认 P11 通过](../../../../DECISION.md)（D-156）。本次仅确认报告判定行为。
