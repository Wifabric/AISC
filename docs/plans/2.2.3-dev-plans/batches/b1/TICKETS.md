# b1 工单与依赖

[父规格 #162](https://github.com/Wifabric/AISC/issues/162) · [本地确认版](SPEC.md) · 2026-12-25 · D-112 已确认并发布，12 张子工单及 14 条原生阻塞关系已回读核验

按单一主开发切片组织，已按 D-113 实施，见[交接](HANDOFF.md)。T01、T02、T04、T10、T11 无工单前置，共用提交基线 3f0e5981。T10 先验证内部构建能力，T11 先回放报告，T12 承担 03 依赖 01、02 的集成验收。

| 工单 | 范围 | 直接前置 | 用户故事 |
|---|---|---|---|
| [#163](https://github.com/Wifabric/AISC/issues/163) [T01 隔离 serve 协议输入](owners/wangyuncepu/tickets/T01.md) | 01a | 无 | 1–3 |
| [#164](https://github.com/Wifabric/AISC/issues/164) [T02 按能力安全连接本地与远端 CLI](owners/wangyuncepu/tickets/T02.md) | 01b | 无 | 4、5 |
| [#165](https://github.com/Wifabric/AISC/issues/165) [T03 选择并诊断实际 CLI 来源](owners/wangyuncepu/tickets/T03.md) | 01c | T02 | 6–8 |
| [#166](https://github.com/Wifabric/AISC/issues/166) [T04 统一安装检测与交互卸载确认](owners/wangyuncepu/tickets/T04.md) | 02a | 无 | 9–11 |
| [#167](https://github.com/Wifabric/AISC/issues/167) [T05 默认保留个人数据与工具链](owners/wangyuncepu/tickets/T05.md) | 02b | T04 | 8、12、13 |
| [#168](https://github.com/Wifabric/AISC/issues/168) [T06 安全清理 Docker 并核验八种组合](owners/wangyuncepu/tickets/T06.md) | 02b | T05 | 13–15 |
| [#169](https://github.com/Wifabric/AISC/issues/169) [T07 重装找回数据根并安全迁移](owners/wangyuncepu/tickets/T07.md) | 02b | T04 | 12、16、17、19 |
| [#170](https://github.com/Wifabric/AISC/issues/170) [T08 安全调用旧卸载器](owners/wangyuncepu/tickets/T08.md) | 02c | T04 | 10、18 |
| [#171](https://github.com/Wifabric/AISC/issues/171) [T09 分阶段处理安装失败与回滚](owners/wangyuncepu/tickets/T09.md) | 02c | T04 | 19 |
| [#172](https://github.com/Wifabric/AISC/issues/172) [T10 手动构建同提交内部候选](owners/wangyuncepu/tickets/T10.md) | 03a | 无 | 20、21 |
| [#173](https://github.com/Wifabric/AISC/issues/173) [T11 按版本判定迁移报告并回放历史](owners/wangyuncepu/tickets/T11.md) | 03b | 无 | 21–23 |
| [#174](https://github.com/Wifabric/AISC/issues/174) [T12 同一候选贯通构建、安装与验收门禁](owners/wangyuncepu/tickets/T12.md) | 03a/03b | T01、T03、T06、T07、T08、T09、T10、T11 | 1–23 |

## 共享写入和范围边界

- T01、T02、T03 触及协议入口、能力表与来源诊断，按实际文件串行修改。T03 与 T05 协调随包 CLI 文件归属。
- T04 至 T09 共享安装器，建议按编号串行合入。T07 可用仅留数据快照，T08 可用旧版安装包，T09 可用干净安装快照，各自仅依赖 T04。
- T10 与 T12 串行修改 Actions。T11 的报告规则由 T12 接入候选验收。共享契约由主开发裁定。
- 所有任务分别保留验收证据，安装器故障只在隔离环境注入。整版资源补验归任务 12，与本批 T12 区分。

## 验收依赖复核

[D-177 至 D-180](../../DECISION.md#L537) 完成[十二项验收边界裁定](acceptance-scope.md#逐项裁定表)，保留原 14 条依赖。T09 仅依赖 T04，与 T07、T12 共证不增加执行前置。T10 复用构建记录，T11 保留 D-156，U-108、U-109 仍须本批单列验收。T12 的八项直接前置和间接前置均须满足，不能因共用场景提前签收。
