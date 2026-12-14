# preview.6 · 第 14 批复盘落实

来源为主开发调用 retro 后答「全部落实」。本轮变更限开发环境、验收与流程工具。未重新发布 preview.6，未开启第 15 批。[安装版结果](../preview6.md)保留首测与缺测。

| 项目与归因 | 负责人 | 修改与核验 |
|---|---|---|
| R1 Acceptance | AISC | [汇总入口](../../../../scripts/acceptance/status.py)共享完整用例清单，拒绝缺项、重复项、同序号不同版本和候选身份错配。用原始五份报告摘要绑定本次历史证据，复算仍 BLOCKED |
| R2 Contract | version-cycle、AISC | 迭代仓 0.11.0，c79513c。开批、发布、覆盖、签收、收尾分开核对。[项目裁定校验器](../../../../scripts/acceptance/decision.py)与迭代源同版。初次复盘仅测 summarize，完整入口原已验证编号存在，本次新增类型、版本、范围和原话一致性检查。真实授权仍由主开发核实 |
| R3 Acceptance | AISC | [自动恢复探针](../../../../scripts/acceptance/desktop/auto-recovery.mjs)验证任务连续性、应答、滚动、缩放与关闭。仅专用来宾机开放系统剪贴板。历史临时探针与新探针分开，新版安装窗口联调待验 |
| R4 Reality | AISC、主开发 | [隔离验收](../../../../scripts/acceptance/README.md)提供全克隆、来宾机预检与四场景入口。解析、拒绝错误来宾身份及克隆 WhatIf 通过。缺可用 Windows 10/11 Docker 基线快照，实际来宾机流程 NOT RUN |
| R5 Context | AISC | [开发入口](../../../agents/dev-test.md)在真实临时工作树先复现缺少全部依赖，再登记三个连接，初始化和只读预检通过 |
| R6 Execution | AISC | 本地发布门禁运行生产构建、协议和探针。Workbench CI 增补探针并用契约测试防止遗漏。原始生产协议与 Chromium 五项通过 |
| R7 Execution | AISC | [发布入口](../../../agents/release-close.md)仅重试读取，已存在标签转核验。实际对 preview.6 运行 VerifyOnly 成功，未推送，生成本地状态与候选清单 |
| R8 Context | AISC | [工作树工具](../../../../scripts/worktree-tools.py)默认审计，显式执行才归档及移除。真实演练首次误报共享依赖，排除已验证连接后归档三份文件并复核 SHA-256，清理测试树，集成依赖复核通过 |

AISC 首次范围门禁 9b1bc2b86c2a，Python 2148 通过、76 跳过，Rust 437 通过、2 忽略，前端 1094 通过。演练工作树门禁 7759104e4804。迭代空间引用、版本一致性、裁定反例和提交钩子通过。主开发签收及待验项以 [U-25](../decisions.md#U-25) 为准。
