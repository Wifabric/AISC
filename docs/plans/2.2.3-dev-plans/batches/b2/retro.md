# Batch 2 复盘 · 2027-01-02

**PASS · 三项已裁定并写回，本批必修项已核验。** 依据[用户的复盘指令](../../DECISION.md#batch-2-签收后执行记录)，在[合入与 CI 核验](merge.md)通过后执行 `/retro`。按 [D-206](../../DECISION.md#d-206--b2-r1-终端重连首屏回归纳入收尾整改) 执行唯一必修项 B2-R1。

## 范围与偏差

- [16 张工单](HANDOFF.md)覆盖 04a–06b。主线从 `d9baf1ce` 到 `d23bbd00`，合入 `develop` 的 `8ee13135` 保持同一文件树。按 D-205 保留[开发侧签收](acceptance.md)。Batch 1 延期、Preview 安装版和发布前完整回归各自独立。
- [双线审查](review.md)发现了相互重叠的风险。第三方配置缺失时的身份回退、Markdown 正文与分片脱敏不一致、跨窗口关联和真实取消等问题已按原反例[修正并复验](evidence/review/README.md)。保留现有两线审查及负例，未把同一缺陷重复计数。
- T03 的测试库缺少启动所需的供应商状态，T15 在退场动画中误选标签。[CI 复验](evidence/CI/README.md)分别补齐夹具和按身份定位，未放宽原时限。U-115 另有产品原因，见下文。
- 检查过日常门禁、发布脚本、工作流和原始测试。优先复用已有入口。没有发现需要扩写全局 AGENTS、增加账号权限或重跑安装版的依据。

## 复盘事项

### B2-R1 · 让现有 Chromium 检查覆盖重连首屏

**已选 A，本批必修。** U-115 重连后复用了旧视图的消费位置，新 PTY 第一段输出被跳过。修复前常规门禁通过，[T16 首测](evidence/T16/README.md)仍失败。修复 `6c11e5dc` 已在两平台复验。遗留风险是后续回归漏检。

[现有 CI](../../../../../.github/workflows/workbench-ci.yml#L117)调用 [test:protocol](../../../../../workbench/package.json#L13)，只包含生产协议与恢复用例。[快速复现](../../../../../workbench/src/features/terminal/__tests__/resumeView.mjs)独立存在。复盘在 `5dc77780` 的 workbench 目录执行 `node src/features/terminal/__tests__/resumeView.mjs`，退出 0，输出 `New PTY first output visible, split peer intact`。它使用模拟 IPC，不需 Docker 或真实凭据。

由终端维护者将该用例接入现有命令，保留 1,500 ms 和分屏断言。修复前后对照、命令退出状态和评审见[整改证据](evidence/B2-R1/README.md)。保留 T16 原生联验和 T07 发布前矩阵。

### B2-R2 · 多工作区测试核实实际接收方

**已选 A，移交 Batch 3 任务 08，待实施。** 原夹具无法识别两个工作区同名节点的身份互换。修正后按工作区、引擎和节点分别核验，4 个错误身份均检出，暂停期间 PTY 与上游均无新增输入。[复验原件](evidence/T16/README.md#2027-01-02-windows-复验)和 [T07 完整调度](../../../../../scripts/provider-regression.py#L208)已覆盖本批问题。

按 [D-207](../../DECISION.md#d-207--b2-r2-多工作区接收方核验)，任务 08 通道维护者负责[代理 P04 开发侧自动化](../b3/INTAKE.md#代理-p04-接收方核验)。三工作区逐条交叉核对目标实收一次、非目标零次。与代理 P03、P05 复用满足相同判据和条件的证据。仅完成移交，未执行测试。

### B2-R3 · 分开记录历史失败和当前步骤

**已选 A，登记为 version-cycle 下一轮输入。** 原 `steps.txt` 将首测 FAIL 和复验 PASS 都列为有效步骤。复盘从 `e2eafc46` 取出旧文件，按 `check-batch.sh <记录> b2 plan` 复核仍停在 source-test。当前[步骤文件](steps.txt)保留首测原文为注释并链接原报告，校验按实际进度停在 retro。

按 [D-208](../../DECISION.md#d-208--b2-r3-步骤记录与复验移交)，下一轮由 version-cycle 维护者评估模板和自动回归，覆盖首测失败、复验通过、重复有效步骤和缺失复盘。独立迭代仓本地提交 `c089fee` 只追加 verification.md，检查 12 项通过。未修改技能、契约或部署。

## 裁定与写回

[D-206 的 B2-R1](evidence/B2-R1/README.md) 已实施、评审和验收。[整改 PR #193](merge.md#b2-r1-整改合入) 合入后再次核对 Chromium 的实际运行日志与 CI 全部作业。B2-R2 已按 D-207 移交任务 08，B2-R3 按 D-208 仅登记下一轮输入。至此本批无未完成必修项，按[步骤](steps.txt)结批。Batch 1 延期状态、Preview 手测范围和发布前矩阵不变。
