# 跨版本待办

仅收录未决事项。主开发裁定纳入后，在原行链接版本和工单，结项时凭交付证据核销或注明转期原因。这里没有活动批次。[历史流水](archive/TODO/pre-2.2.2-close.md)保留当时状态。

| 状态 | 来源 | 下一次处理 |
|---|---|---|
| 观察 | 反馈站 #23 | 已交付标签状态对账与诊断。若单标签再卡住，记录时间、终端类型和脱敏诊断。 |
| 下版修复 | [U-28](archive/2.2.2-dev-plans/decisions.md#U-28) | Claude 官方首次刷新可能要确认两次。已有[回归用例](archive/2.2.2-dev-plans/WRITEBACK.md#retro-results)，修复后重跑中英文安装版。 |
| 补验 | [U-29](archive/2.2.2-dev-plans/decisions.md#U-29) | 持续输出下单次滚动未回底，保留 FAIL。连续滚动对照通过。DOM 和 WebGL 分别复验恢复与回底。 |
| 补验 | [U-25 与 D-57](archive/2.2.2-dev-plans/BLOCKED.md) | 同摘要干净 Windows 首装、隔离剪贴板、Docker 安装失败恢复、原工作区、双语面板、分屏与后台、退出标签、第二工作区连续请求、回滚失败。故障注入仅限隔离环境。首装 NOT RUN 与恢复 FAIL 的豁免仅限 preview.7。 |
| 等上游 | [U-22](archive/2.2.2-dev-plans/decisions.md#D-27) | cc-switch 原生聚合可用后再评估，当前无聚合入口。 |
| 暂缓 | [历史卡死](archive/2.2.2-dev-plans/decisions.md) | 原现场已失，复现后先诊断再裁定。 |
| 试验 | [贡献者协作](archive/workflows/pr-intake-workflow.md) | 用真实贡献者 PR 验证接入、复审和合入，再评估提炼协作元技能。 |

## 历史对账

[2.2.1 P17–P19](archive/2.2.1-dev-plans/HANDTEST.md) 与 [2.2.0 b3](archive/2.2.0-dev-plans/README.md) 已交付，后者覆盖 Windows 升级竞态。主开发决定终止跟踪 CLI 0.2.0 PyPI 补发及 2.1.18 leader 确认。两项仍分别为未补发、未确认。
