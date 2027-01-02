# Batch 2 开发侧验收

**已签收，已[合入 develop](merge.md)。** [D-205 原始裁定](../../DECISION.md#d-205--batch-2-正式签收)由用户／验收负责人于 2026-12-31 作出，范围为 [#176](SPEC.md) 的 16 张工单。签收时的修复提交为 `6c11e5dc`，远端 CI 提交为 `a1be4869`。2027-01-02 在 Windows 上补验 `e2eafc46`，产品源码与签收时一致。补验没有改变签收时间、签收人或批准范围。

[交接表](HANDOFF.md)逐项列出实现提交、门禁与限制。下列链接分别指向开发侧实测，历史失败保留在对应证据中。

| 已签收范围 | 工单及实测 |
|---|---|
| 登录与鉴权 | [T01 首次刷新](evidence/T01/README.md)、[T02 双引擎隔离](evidence/T02/README.md)、[T03 派生凭据一致性](evidence/T03/README.md) |
| 供应商切换 | [T04 热切及回退](evidence/T04/README.md)、[T05 续接](evidence/T05/README.md)、[T06 摘录确认](evidence/T06/README.md)、[T07 快速回归](evidence/T07/README.md) |
| 工作记录 | [T08 Claude](evidence/T08/README.md)、[T09 Codex](evidence/T09/README.md)、[T10 技能折叠](evidence/T10/README.md)、[T11 分页](evidence/T11/README.md)、[T12 Markdown 往返](evidence/T12/README.md) |
| 终端可靠性 | [T13 滚动](evidence/T13/README.md)、[T14 显示恢复](evidence/T14/README.md)、[T15 标签及 Linux 对照](evidence/T15/README.md)、[T16 双引擎联验及 T07 专项复算](evidence/T16/README.md#2027-01-02-windows-复验) |

[源码验证](source.md)和[双线复核](review.md)覆盖 U-115。完整安装版与主开发手测留到 [Preview](../../HANDTEST.md#batch-2-运行可靠性手测草案)，发布前仍需 T07 完整矩阵。Batch 1 的 D-189、U-112 保持延期。

[PR #175 合入与 CI 证据](merge.md)已核验。D-205 是验收负责人的签收记录，合入另据 GitHub 和 Git 核实。复盘已裁定，[B2-R1 增量验收](evidence/B2-R1/README.md)在开发侧通过，[PR #193 的合入及 CI](merge.md#b2-r1-整改合入)已核验。Batch 3 尚未开批。
