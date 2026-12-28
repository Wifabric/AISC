# Batch 2 工单与依赖

[父规格 #176](https://github.com/Wifabric/AISC/issues/176) · [本地确认版](SPEC.md) · [D-196](../../DECISION.md#L700) · [代码事实](INTAKE.md#spec-代码事实核对) · [Preview 手测草案](../../HANDTEST.md#batch-2-运行可靠性手测草案)

2026-12-28 · Matt /to-tickets · 单一主开发切片，[D-197](../../DECISION.md#L706) 已确认工单及验收安排。已发布并回读核实 16 张子工单、标签、父子关系和 15 条直接阻塞关系。以下 T 编号均属于 b2，06a 的 T01–T05 是滚动判据。

| 工单 | 范围 | 直接前置 | 用户故事 | 可独立核验的结果 |
|---|---|---|---|---|
| [#177](https://github.com/Wifabric/AISC/issues/177) [T01 修复首次官方登录刷新](owners/wangyuncepu/tickets/T01.md) | 04a | 无 | 1–4 | 一次确认即进入目标引擎的重登引导。 |
| [#178](https://github.com/Wifabric/AISC/issues/178) [T02 隔离第三方认证与官方登录](owners/wangyuncepu/tickets/T02.md) | 04b | 无 | 5、9、10、12 | 官方账号不可用时，两个工作区仍能用自己的第三方身份完成真实回合。 |
| [#179](https://github.com/Wifabric/AISC/issues/179) [T03 旧配置按凭据归属迁移](owners/wangyuncepu/tickets/T03.md) | 04b | T02 | 11、12 | 首次使用旧配置只补填无法确认的密钥，其他供应商继续工作。 |
| [#180](https://github.com/Wifabric/AISC/issues/180) [T04 第三方热切换与按序回退](owners/wangyuncepu/tickets/T04.md) | 04b、04c | T02 | 6–8、10、15 | 第三方热切换后下一条请求去新目标，直连失败提示，路由耗尽即停。 |
| [#181](https://github.com/Wifabric/AISC/issues/181) [T05 官方互切时原位续接会话](owners/wangyuncepu/tickets/T05.md) | 04c | T03、T04 | 13、14、16、17 | 官方和第三方互切先核对所有相关标签，确认后原位恢复，失败只重试受影响标签。 |
| [#182](https://github.com/Wifabric/AISC/issues/182) [T06 保留无法跨供应商恢复的旧对话](owners/wangyuncepu/tickets/T06.md) | 04c | T05 | 18、19 | 旧 Codex 对话可留在原供应商，另开时只携带用户确认的摘录。 |
| [#183](https://github.com/Wifabric/AISC/issues/183) [T07 统一供应商快速回归和发布检查](owners/wangyuncepu/tickets/T07.md) | 04b、04c | T06 | 5–19 | 开发者可复现指定派发路径，发布检查能识别缺项和错误派发。 |
| [#184](https://github.com/Wifabric/AISC/issues/184) [T08 还原 Claude 原始输入](owners/wangyuncepu/tickets/T08.md) | 05a | 无 | 20、22–25 | Claude 列表标题和预览显示同一次真实输入，缺失处如实标明。 |
| [#185](https://github.com/Wifabric/AISC/issues/185) [T09 还原 Codex 原文和附件](owners/wangyuncepu/tickets/T09.md) | 05a | 无 | 21–25 | Codex 记录保留真实输入的 Markdown 引用、路径及附件，重复事件不重复显示。 |
| [#186](https://github.com/Wifabric/AISC/issues/186) [T10 展示完整标题并按次折叠技能](owners/wangyuncepu/tickets/T10.md) | 05b | T08、T09 | 26–29 | 自定义标题优先，原始输入始终可查看，每个技能可独立展开历史正文。 |
| [#187](https://github.com/Wifabric/AISC/issues/187) [T11 按需读取超长会话并取消过期请求](owners/wangyuncepu/tickets/T11.md) | 05b | T08、T09 | 26、30、31 | 读者可翻到会话开头并读完单条超长输入，快速切换时不会串页。 |
| [#188](https://github.com/Wifabric/AISC/issues/188) [T12 Markdown 往返保留输入和技能归属](owners/wangyuncepu/tickets/T12.md) | 05c | T11 | 32–35 | 两引擎可以导出可读记录并互相导入，多次往返仍能辨认原始输入。 |
| [#189](https://github.com/Wifabric/AISC/issues/189) [T13 分别验证 DOM 与 WebGL 滚动跟随](owners/wangyuncepu/tickets/T13.md) | 06a | 无 | 36–39 | 能区分持续输出中向下推进、暂停后回底和恢复输出后自动跟随。 |
| [#190](https://github.com/Wifabric/AISC/issues/190) [T14 核验显示异常后的原任务恢复](owners/wangyuncepu/tickets/T14.md) | 06b | T13 | 40–42 | 显示写入、刷新或重建失败时可识别故障、有限恢复并保留原任务。 |
| [#191](https://github.com/Wifabric/AISC/issues/191) [T15 核对标签隔离、退出与诊断脱敏](owners/wangyuncepu/tickets/T15.md) | 06b | T14 | 40、43、44、46 | 单个标签恢复或关闭不打断其他任务，已退出标签保留末屏，可安全复制诊断。 |
| [#192](https://github.com/Wifabric/AISC/issues/192) [T16 联验供应商重连和终端任务连续性](owners/wangyuncepu/tickets/T16.md) | 04c、06b | T05、T15 | 13–17、43–45 | 切换供应商只重连目标引擎的可恢复标签，另一引擎、Bash 和其他工作区持续运行。 |

## 依赖与共享修改

- 无工单前置的是 T01、T02、T08、T09、T13。该集合只说明依赖，不代表已派工。04、05 复用 [01 开发基线](INTAKE.md#依赖核对)，旧端缺能力按操作阻止或明确只读降级。U-112 仍未签收。
- 供应商先在 T02 打通真实回合，再由 T03 验明旧凭据、T04 核实实际派发。T05 同时使用两者验证旧配置互切和恢复。T06 依赖恢复判定。T07 交付含旧会话专项的完整调度，各工单的定向验证不等 T07。T01 的登录标记独立核验。
- T08、T09 依据已确认的六类输入信息分别贯通两引擎。T10 和 T11 均需两方样本，界面折叠与分页可分开交付。T12 通过 T11 取得两端原文与分页契约，不依赖 T10 的展开控件。
- T13 先证实滚动观测可靠，T14 核验故障恢复，T15 在恢复前后验证输入、退出与隔离。T16 依赖 T05 和 T15，实测供应商切换与任务连续性，独立于 T06 的摘录新建和 T07 的发布调度。
- 主开发协调认证、协议能力、历史 ID、分页和标签生命周期。相同适配器、记录读写、渲染组件、恢复样本或协议表的修改串行合入。版本事实源不在本批修改范围。

## 验收和证据

1. 每张工单以测试型验收，核对生产入口和真实可见结果。开发侧采用源代码回归、跨层集成及必要实测，按工单留首测、复测及未测项。T02、T04、T05、T16 记录终端下一次请求的实际接收方。T07 执行日常 12 点，发布前完整验证 16 组与全部专项。
2. 记录按 H01–H18 核对。T08、T09、T10 处理来源与展示，T11 记录固定条件下的性能，T12 核验四条往返路径。T13–T15 核对滚动、负对照及 F01–F12。T15、T16 在本批完成 D-166 Linux 和双引擎真实会话对照。
3. 按 D-190、D-195、D-196，完整安装版与主开发手测在 Preview 使用同一候选，核对双语刷新、跨工作区派发、记录性能与往返、DOM 和 WebGL 各三轮及真实来宾剪贴板。现有安装版证据仅作基线。批内不逐票装机。
4. 故障仅在获授权的隔离环境执行，限目标实例，清理后复核。禁止使用个人数据、真实密钥和日常工作区。缺环境或未授权时单列缺测。保留 Batch 1 原判，不恢复其未完成矩阵。
