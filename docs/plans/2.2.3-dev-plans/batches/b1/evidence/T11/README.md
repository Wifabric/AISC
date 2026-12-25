# T11 · P11 脱敏回放

Windows、Python 3.12，独立工作树 2.2.3-b1-t11，基线 56a884703d5c9bb8ec3e31f67b6fd3949ade2240。使用 pytest 临时目录、合成摘要及脱敏报告，未运行安装器、接触个人数据、构建候选或发布。无实际运行标识或安装包 SHA256。

- 首测在 2.2.3-preview.1、2.2.3 和 2.10.0-preview.1 上用旧覆盖通过样本，三次预期 BLOCKED，实得 PENDING。新报告接入前七份报告被旧入口的五份上限拒绝。
- 复测执行 python -m pytest tests/test_migration_acceptance.py tests/test_preview_acceptance.py -q，85 passed。通过 release-final.py 使用的 status.check 回放七份完整样本，未签收为 PENDING，匹配签收后为 ACCEPTED。逐份删除均不能复核该记录。逐项删除九个必测结果、混包、重复、缺身份均拒绝。逐项 FAIL 或 NOT RUN 均保留原值并阻断。无干预及文件干预复测分别保留 first_status=FAIL、automation=PASS、干预分类及上次摘要，均 BLOCKED。
- 执行 python scripts/acceptance/status.py docs/archive/2.2.2-dev-plans，归档索引 preview7.md ACCEPTED，与原结论一致。fresh NOT RUN 仍为 D-58，recovery FAIL 仍为 D-59。归档未提供原始报告，旧报告回放另用脱敏测试样本。
- 报告格式见 scripts/acceptance/README.md，真实候选接线与隔离实测归 T12，未执行。
