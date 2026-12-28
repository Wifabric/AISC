# Batch 2 运行可靠性 · 开批清单与依赖

2026-12-28 · b2 plan · 主开发 wangyuncepu · [D-190](../../DECISION.md#L631)。[D-191](../../DECISION.md#L637) 八项范围已确认，[D-193](../../DECISION.md#L680) 已正式开批。依据[开题渠道清单](../../INTAKE.md#纳入范围与验收)、[历史工单与补验](../../INTAKE.md#u-12-跨版补验)、[技术裁定](../../TECHNICAL.md#开题覆盖对账)、上批报告及本轮对话。来源编号沿用开题快照，未重新拉取外部反馈。本版尚无 Preview 实测。

## 依赖核对

- 在途集成分支 `2.2.3-wangyuncepu-integration@59550765`，主工作树初始干净。已检查工作树，没有 b2 分支。实施交接 `77c20a60` 和 .542 提交 `66e02ff0` 均为祖先。Workbench / CLI 事实源仍为 2.2.2 / 0.3.2，目标 2.2.3 / 0.4.0。未更改版本。
- 04、05 分别依赖 01。复核 [CLI 能力](../../../../../src/aisc/domain/models.py#L101)、[协议 4 实际对端检查](../../../../../workbench/src-tauri/src/serve.rs#L55)及 [CLI 选择](../../../../../workbench/src-tauri/src/cli.rs#L344)。已有 providerConfig、session、sessionResume，不能据此认定已支持第三方隔离、跨供应商续接或历史分页。新增能力按[兼容方案](../../TECHNICAL.md#cli-交付与兼容)随实现声明，受保护操作缺能力时阻止，历史只读降级要标明。上述能力表、Rust 入口、Python serve、供应商适配器与会话读取模块相对 .542 无差异。
- 04 与 05 可分别准备。共享协议、标签生命周期、历史会话 ID 与恢复样本先协调，重叠文件串行。06a 可独立准备。06b 显示恢复不等待 04，供应商切换联验等 04c。05 的导入副本只供阅读，不能作为 04 的可恢复原会话。
- [Batch 1 未签收](../../DECISION.md#L619)。已有实现可作开发基线。P02 本地三组不能证明外部 SSH，P03 未完成不能证明最终随包来源。不得凭旧 CLI 验收新增能力。U-107、安装清理、回滚、U-110、U-111 和其他 U-112 项不自动并入本批，不恢复逐项装机。Batch 1 的验收、合入和预览条件无变化。
- Windows Python 3.12.7，已核实导入本仓 src。默认临时路径及仓内较长路径均有 24 项失败，首例为构造 Codex 长路径样本时 FileNotFoundError。按[开发验证](../../../../agents/dev-test.md)使用独占短路径 `C:/pt/88f060b3` 跑 `python -m pytest -q tests/test_serve_stdin.py tests/test_conversation.py --basetemp=<全新短目录>`，74 passed。仅覆盖既有输入隔离和记录行为，不能代替下表专项。

## 逐项讨论顺序

全部八项按 D-191 纳入，沿用原方案。下表区分修复和功能，尚非 SPEC 或工单。已核对 [04a](04a.md) 及 [04b、05a](diagnosis.md) 的本轮诊断与限制。

| 编号及类型 | 来源与现状 | 范围及开发侧判据 |
|---|---|---|
| 04a 修复 | #60、U-10、D-11、[.541 双语复现](../b1/acceptance.md#L107) | [首次刷新](04a.md)按当前官方身份处理。确认只清目标，取消、顶部刷新、普通切回均保留登录。Claude 修复，Codex 对照 |
| 04b 修复 | #62、U-01、U-02、D-23、D-28、D-35 至 37、D-40。[开题对照](../../INTAKE.md#供应商因果对照--2026-12-18)中 Codex 直连与路由超时，Claude 未复现 | [认证隔离](../../../../adr/003-provider-auth-isolation.md)同时覆盖配置和引擎进程，工作区与引擎分隔，官方登录原位保留。旧密钥只按可核实归属采纳，回收异常残留。第三方路由按序回退，耗尽停，直连失败提示。Claude 自身服务独立对照，凭缺陷证据改生产逻辑 |
| 04c 功能 | U-12 C、D-38、39、41 至 43、93、166 | 依赖 04b。官方互切仅在同引擎相关标签空闲、可恢复并确认后原位续接。第三方间热切，未知状态停发，部分失败单独重试，不自动重发。无法跨供应商续接时保留旧会话，摘录另开需确认。与 06b 联验 |
| 05a 修复 | #64、U-08、D-81 至 86。[现有解析](../../../../../src/aisc/application/conversation.py#L761)丢弃 event_msg，既有往返降级线索 | 双引擎核对同次输入来源、命令、参数、换行、附件及分支。保留 Codex Markdown 原文和重复发送。旧记录只读兼容，信息不足标明还原程度，不按相邻或时间强行合并 |
| 05b 功能 | U-08、D-81 至 89，现有读取受 4000 条及 256000 字符限制 | 依赖 05a。完整标题和预览、改名优先、技能按所属输入默认折叠、全文按需读取。用户粘贴不误折叠。核对分页、缓存失效、取消、[P95 与大文件](../../TECHNICAL.md#工作记录性能目标) |
| 05c 功能 | U-08、D-89、旧 Markdown 标记 | 依赖 05a 的还原结构和 05b 的分页契约。流式导出、新旧标记和跨引擎导入，保留可表达的输入、顺序与技能归属。05 整体对照 [H01–H18](../../TECHNICAL.md#工作记录验收矩阵)，不批量改原件 |
| 06a 验收功能 | U-11、上版 U-29、D-34、90、91。保留单次 450 ms 失败与连续滚动对照 | 对照[现有探针](../../../../../scripts/acceptance/desktop/auto-recovery.mjs#L26)，检查 T01–T05 和隔离 N01–N06，分别核实 DOM 与真实 WebGL。已有轨迹可用部分复用，降级不能抵扣。先核验方法，产品缺陷复现后另裁 |
| 06b 验收功能 | U-12 B、D-92、93、166，已有 [.542 Recovery](../b1/acceptance.md#L180) | 复用 06a 观测与[故障判据](../../TECHNICAL.md#终端故障回归与隔离)。F01–F12 核对恢复、计数与进程连续、分屏、后台、退出末屏、剪贴板脱敏。接 04c 联验，显示恢复不得重启任务。故障仅在获准隔离环境执行 |

## 验收分层

- 开发期以源码、组件、自动化回归和必要开发侧实测为主。[R1 快速回归](../../DECISION.md#r1-验收矩阵与执行入口)覆盖双引擎、直连与路由、官方正常／超时／恢复，共 12 点。供应商改动须留真实引擎下一请求的接收方、次数、队列和回退证据。按 D-166 保留双引擎真实会话及 Linux 的长输出、中断、退出对照。不得用模拟结果替代真实派发。
- Preview 集中执行完整安装版矩阵及主开发手测。U-12 C 双语默认／显式官方、原工作区与第二工作区实操，U-08 新旧记录体验，U-11 同包 DOM、WebGL 各三轮及 U-12 B 真实桌面、剪贴板联验。保留首测、缺测与复测。独立安装、卸载及故障仍按场景授权。
- 发布前完整自动矩阵保留，包括 R1 的 16 组基础状态与专项，快速层与完整层重叠不重复计数。不得提前签收。宿主代理、面板和聚合模式不在本批。

## 开批清单

- 批次与来源为 `b2 plan`，版本 2.2.3，目标为运行可靠性。范围裁定 [D-191](../../DECISION.md#L637)，逐项豁免 [D-192](../../DECISION.md#L658)。
- 纳入 04a、04b、04c、05a、05b、05c、06a、06b。三个修复项和五个功能或验收项，八项均沿用原方案。本次无转期或拒绝项。
- 排除宿主代理、面板、聚合和 Batch 1 延期整改。U-12 B、C 分别随 06、04 联验，不另设批次。完整安装版验收集中到 Preview。
- 风险包括 01 的安装版与外部 SSH 证据不全、Claude 对 #62 仅有回归要求、旧数据可能缺少可靠关联、WebGL 可能回退。未知状态须留证，不得静默放宽能力限制或用 DOM 抵扣。
- 八项均已正式纳入，采用 Matt 标准流程。[规格](SPEC.md)已确认并发布为 [#176](https://github.com/Wifabric/AISC/issues/176)，[16 张工单](TICKETS.md)已确认并发布。

## 开批门核对

[D-191](../../DECISION.md#L637) 明确本批原方案八项均纳入，未重复调用技能。04a 复现官方标记残留，04b 复现第三方回合仍查官方账号，05a 复现原文和类型丢失。完整安装版矩阵继续集中在 Preview。

仅有 D-191 时 `check-batch.sh --ready docs/plans/2.2.3-dev-plans/batches/b2/steps.txt b2 plan` 停在 04a。D-192 补齐主开发逐项原话后，复核八项及三项修复诊断，脚本返回 `STOP 需要 start-batch，当前为 END`。D-193 记录与主开发原话及八项顺序一致，check-decision.py 校验通过。登记 start-batch 后检查停在 `STOP 需要 decision，当前为 END`。

[D-194](../../DECISION.md#L688) 选择 Matt 标准流程后，检查停在 `to-spec`。[D-195](../../DECISION.md#L694) 确认三组入口和分层。登记本地草案后，检查停在 `confirm-spec`。入口确认不包含正文定稿或 GitHub 发布。

[D-196](../../DECISION.md#L700) 确认规格及入口，发布后回读正文与标签。确认规格后检查要求 `to-tickets`，登记工单草案后停在 `confirm-tickets`。

[D-197](../../DECISION.md#L706) 已核对主开发原话、16 张工单、15 条直接依赖及 Preview 分工。`check-batch.sh --ready` 通过，GitHub 父子关系与阻塞边均已核对。此处仅确认开工前记录，未开始实施。

## SPEC 代码事实核对

基于集成提交 `42daedb5`。下表说明[确认规格](SPEC.md)可复用的入口及其证据边界。三项缺陷的首测与负对照见 [04a](04a.md)、[04b 和 05a](diagnosis.md)。

| 范围 | 核对位置与当前行为 | 还需证明 |
|---|---|---|
| 01 → 04、05 | [CLI 能力表](../../../../../src/aisc/domain/models.py#L101)与 [Workbench 对端检查](../../../../../workbench/src-tauri/src/serve.rs#L55)按操作核对既有能力 | 旧端能打开会话，也可能缺少安全续接、隔离或分页能力，须逐项验证 |
| 04a | [官方目标解析](../../../../../container/aisc-cc-provider#L3219)及[当前行判断](../../../../../container/aisc-cc-provider#L3348)影响标记清理。[刷新探针](../../../../../scripts/acceptance/desktop/official-refresh.mjs#L11)的[双语补验](../b1/acceptance.md#L107)均在 Claude 默认项失败 | 默认和显式官方项、确认和取消、同名第三方分别取证 |
| 04b、04c | [启动目录](../../../../../container/aisc-session-wrapper#L155)与[认证同步](../../../../../container/aisc-cc-provider#L2299)共同决定 Codex 读取的身份。[原生回合](../../../../../tests/integration/docker/replay_native_switch.py#L203)和[路由请求](../../../../../tests/integration/docker/replay_native_route.py#L94)已有分立入口 | D-43 统一入口待建。原标签下一条请求须核对真实接收方、次数、认证归属和回退，单独的路由请求无法证明已热切换 |
| 05a | [标题提取](../../../../../src/aisc/application/conversation.py#L273)和[预览解析](../../../../../src/aisc/application/conversation.py#L758)分开处理，另有[命令识别](../../../../../src/aisc/application/conversation.py#L855) | 同一输入在两个视图中的还原程度一致，旧记录缺失字段时不补造 |
| 05b | [CLI 列表](../../../../../src/aisc/cli/commands/conversation.py#L24)、[读取上限](../../../../../src/aisc/application/conversation.py#L617)、[尾页与前页](../../../../../workbench/src/stores/workspaceExplorer.ts#L845)及[变更监听](../../../../../workbench/src-tauri/src/watcher.rs#L392)可联合验证 | 既有条目分页不能证明单条超长正文可读完，还要验证缓存失效与切换隔离 |
| 05c | [导出](../../../../../src/aisc/application/conversation.py#L1039)、[写入 Codex 时的类型降级](../../../../../src/aisc/application/conversation.py#L1174)、[导入](../../../../../src/aisc/application/conversation.py#L1248)及[界面入口](../../../../../workbench/src/stores/workRecords.ts#L118) | 往返后重读并比较类型、正文、关联和附件，不能只看导入成功 |
| 06a | [实际渲染器与视口](../../../../../scripts/acceptance/desktop/screen.mjs#L25)、[分段滚动](../../../../../scripts/acceptance/desktop/auto-recovery.mjs#L26)已有观测 | 补齐 T05 恢复后连续跟随与六组负对照，分开判定 DOM 和 WebGL |
| 06b | [故障入口](../../../../../scripts/acceptance/desktop/screen.mjs#L57)、[恢复探针](../../../../../scripts/acceptance/desktop/auto-recovery.mjs#L52)及[一次性来宾限制](../../../../../scripts/acceptance/desktop/run.py#L109)已有基础 | [.542 恢复记录](../b1/acceptance.md#L179)只作基线。本批须验证原进程收到一次输入、非目标标签不变及故障清理 |
