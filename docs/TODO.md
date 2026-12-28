# 跨版本待办

当前 [Workbench 2.2.3 开题输入](plans/2.2.3-dev-plans/INTAKE.md)和[裁定记录](plans/2.2.3-dev-plans/DECISION.md)沿用下表 U 编号。Batch 1 延期未签收，Batch 2 工单已确认。下表保留开题输入，进度以当期计划和核销记录为准。结项时凭交付证据核销或注明转期原因。[历史流水](archive/TODO/pre-2.2.2-close.md)保留当时状态。

| 状态 | 来源 | 下一次处理 |
|---|---|---|
| 需求已确认，待诊断 | [反馈站 #62](https://github.com/Wifabric/aisc-issues-feedback/blob/main/索引.md) · 2026-12-18 主开发对话 U-01、U-02 | Claude、Codex 的第三方供应商必须与官方登录状态彻底解耦。两种引擎各验直连和路由。Codex 有超时反馈，Claude 是否同样受影响待查。见下方验收范围。 |
| 需求已确认，待诊断 | [反馈站 #63](https://github.com/Wifabric/aisc-issues-feedback/blob/main/索引.md) · 2026-12-18 主开发对话 U-03、U-05 合并 | 代理节点页面默认跟随当前工作区，允许手动选择宿主代理（AISC Workbench）。禁止连接其他工作区，直连时禁止访问容器代理。 |
| 交互已确认，待真机计时 | 反馈站 #63 · 2026-12-18 主开发对话 U-04 | 采用 A。进入页面自动刷新节点列表与当前选中状态，延迟测速仅由用户手动触发。先定位刷新慢的原因。 |
| 修复需求已确认，隔离复现 | 2026-12-18 主开发对话 U-04 补充 | 保持单节点测速。测速对象为策略时，测量策略内全部节点，显示最小延迟。 |
| 作用范围已确认，待实施验证 | 反馈站 #63 · 2026-12-18 主开发对话 U-06、U-07 | 工作区启动时可选宿主代理。Workbench 内置宿主代理默认采用「仅 AISC」，用户可手动开启全局 TUN。 |
| 需求已确认，待诊断 | [反馈站 #64](https://github.com/Wifabric/aisc-issues-feedback/blob/main/索引.md) · 2026-12-18 主开发对话 U-08 | Claude 工作记录标题和预览完整还原用户原始输入，技能注入内容默认折叠、允许展开。同时排查 Codex，兼容已有历史记录。 |
| 交互已确认，待实施验证 | [反馈站 #65](https://github.com/Wifabric/aisc-issues-feedback/blob/main/索引.md) · 2026-12-18 主开发对话 U-09 | 检测到已安装 Workbench 时，各版本安装包均只提供卸载，执行前须经用户确认。 |
| 本轮纳入，待联合诊断 | [上版 U-28](archive/2.2.2-dev-plans/decisions.md#U-28) · 2026-12-18 主开发对话 U-10 | 与 U-01、U-02 一起处理。修复 Claude 官方首次刷新重复确认，同时排查 Codex。中文、英文安装版均须验证。 |
| 已确认先修正测试再补验 | [上版 U-29](archive/2.2.2-dev-plans/decisions.md#U-29) · 2026-12-18 主开发对话 U-11 | DOM、WebGL 分别补验。仅在确认产品缺陷后修复终端。保留上版两份首测 FAIL 及连续滚动通过的对照记录。 |
| 本轮纳入，待验收 | [上版 U-25 与 D-57](archive/2.2.2-dev-plans/BLOCKED.md) · 2026-12-18 主开发对话 U-12 | 三组全部并入对应开发任务，不单独开设补验批次。所有故障注入仅限隔离环境。 |
| 本轮暂缓 | [上版 U-22](archive/2.2.2-dev-plans/decisions.md#D-27) · 2026-12-18 主开发对话 U-14 | 本轮不考虑聚合模式。核对时[上游稳定版](https://github.com/SaladDay/cc-switch-cli/releases/tag/v5.13.0)与[镜像固定版本](../container/Dockerfile#L45)均为 v5.13.0，未确认支持原生模型聚合。保留直连、路由及故障回退，待上游明确支持后再评估。 |
| 等待真实贡献者 PR | [贡献者协作](workflows/pr-intake.md) · 2026-12-18 主开发对话 U-16 | 收到真实贡献者 PR 时再验证接入、复审和合入流程，之后评估是否提炼协作技能。本轮不单独安排开发任务，也不作为发布前置条件。 |

## 反馈 #62 验收范围

四组均在第三方供应商可达且配置有效的条件下验证。分别覆盖官方未登录、已登录、登录失效和已登录但官方服务不可达。复现时包含关闭宿主代理的场景。

- 直连时，Claude 和 Codex 各自能启动并通过选定的第三方供应商完成对话。
- 路由时，Claude 和 Codex 各自按已启用的第三方队列派发，首选失败时按配置回退，核对实际请求去向。
- 官方账号读取失败或超时不得阻塞第三方请求、要求重新登录或改变供应商选择。保留已有官方登录信息。各组合的实测结果待记录。

## U-10 官方首次刷新（与 U-01、U-02 联合诊断）

- 按[上版复盘 R3](archive/2.2.2-dev-plans/WRITEBACK.md#retro-results)，在中文、英文安装版分别验证 Claude 和 Codex。每组从新工作区的默认状态和显式选中官方两种状态开始，使用合成凭据。
- 取消刷新须保留测试标记，首次确认即清除标记，顶部刷新只更新列表。核对底层状态和界面结果，分别记录两种引擎的实测结论。Codex 是否存在同类问题待查。
- 联合回归时另验 U-01、U-02 的第三方直连和路由，分别记录结果。尚未实施或实测。

## U-11 终端滚动与恢复补验

1. 按[上版复盘 R4](archive/2.2.2-dev-plans/WRITEBACK.md#retro-results)修正[恢复测试](../scripts/acceptance/desktop/auto-recovery.mjs)。在限定时间内记录视口和末行位置，不再要求单次下滚后 450 ms 追上持续移动的末行。
2. DOM、WebGL 各自验证持续输出时能向下推进、上翻阅读时不被新输出拉回、停止输出后能回到已知末行，以及主动回底后恢复跟随新输出。禁用滚动的负对照必须失败。
3. 分别保存两种渲染器的轨迹、超时和复验结论。只有证据确认产品缺陷才修复终端行为。测试修正和补验均待执行。

## U-12 本轮补验分工

| 组别 | 并入任务 | 验收内容 |
|---|---|---|
| A 安装与恢复 | U-09 | 核对安装器摘要一致后在干净 Windows 上首装，单列 CI 和本机结果。按新的卸载规则调整旧覆盖升级用例，补验 Docker 安装失败恢复和回滚核验失败。 |
| B 终端交互 | U-11 | 在隔离桌面验证系统剪贴板，补验分屏、后台和已退出标签。分别记录各项结果。 |
| C 工作区与供应商 | U-01、U-02、U-10 | 在原工作区实操，验证中英文供应商面板及第二工作区连续请求的实际派发。 |

三组均待执行。故障注入只在隔离环境执行。上版首装 NOT RUN 和恢复 FAIL 的豁免仅限 preview.7，本轮各项须独立留证。

## 反馈 #63 验收范围（U-03、U-05）

- 默认跟随当前工作区。使用容器代理时只查询当前工作区的代理节点。切换工作区后，旧工作区的迟到响应不得覆盖当前页面。
- 直连模式下，打开页面、自动刷新、手动刷新均不得发起容器代理请求。
- 手动选择宿主代理（AISC Workbench）时只访问宿主代理。其他工作区不得出现在可选项中，也不得作为连接失败时的回退目标。
- 本项仅确认节点页面的访问范围。工作区启动选项与宿主代理的流量范围见下文 U-06、U-07。尚未实测。

## U-04 节点刷新与策略测速

2026-12-18 在 develop 6dc9282f 只读诊断。Docker 无运行容器，未测真实工作区。

- [页面加载](../workbench/src/features/usage/ProxyNodes.vue)先取列表和当前选择，再串行读取出站模式、TUN、系统代理。首次还可能写入 TUN。列表返回即可显示，后续调用仍会占用操作按钮。加载本身没有测速，手动开启 TUN 或系统代理会触发自动测速选优，需按手动测速要求核对。
- [容器助手](../container/aisc-proxy-nodes)用模拟控制接口调用 main('list')。有组时请求 1 次，始终无组时请求 9 次，耗时 1.603 秒。待在当前代理工作区分测列表首显、按钮恢复和 CLI、Docker、控制接口耗时，确认主要瓶颈后再优化。
- 用同一助手模拟 GLOBAL 下策略 Policy，当前 A 为 120 ms，B 为 35 ms。单测 A 返回 120 ms。对 Policy 单测及在 GLOBAL 批测时均直接查询策略，漏测 B，返回 120 ms，期望 35 ms，FAIL。回归需覆盖单测、批测、嵌套策略和超时，测速本身不改变用户选择。

## U-06、U-07 宿主代理与工作区隔离

- 工作区启动时可选直连、容器代理或宿主代理。「仅 AISC」是宿主代理的默认作用范围，不改变工作区原有的网络选择。
- 启用宿主代理后，在「仅 AISC」模式下，Workbench 和明确选择宿主代理的工作区走宿主代理。其他工作区及宿主机上的其他应用保持原有网络路径。
- 全局 TUN 默认关闭，仅由用户手动开启。关闭全局 TUN、保留宿主代理时，恢复「仅 AISC」范围。
- 待实测。并行运行直连、容器代理、宿主代理三个工作区，分别核对三个工作区、Workbench 和独立宿主应用的实际请求去向。对比启用前、仅 AISC、手动开启全局 TUN 和关闭全局 TUN 后的结果。

### U-07 订阅管理（2026-12-18 主开发选择 A）

- 宿主代理与容器代理共享订阅源。用户只需导入一次，双方均可使用该订阅。
- 节点选择、策略和运行状态由各代理独立维护。切换节点、调整策略或启停任一代理，不得改变另一方的选择、策略或运行状态。
- 待实测。仅导入一次订阅，让两端分别选用不同的节点和策略。依次在两端切换节点、调整策略、停止和启动代理，每一步都核对另一端的状态及实际请求去向。
- 订阅更新成功后，运行中的宿主代理和各容器代理自动热加载，无需手动应用或重启。各实例保留各自仍有效的节点和策略选择。原节点失效时，提示用户为受影响的实例重新选择节点。
- 热加载验收（待实测）。两端使用不同节点和策略，更新共享订阅后核对两端均载入新列表且各自选择保持不变。再分别移除仅宿主端或仅容器端选用的节点，核对提示指明受影响的实例，另一端的选择和运行状态保持不变。

### U-07 宿主代理生命周期（2026-12-18 主开发选择 A）

- 启动时只恢复宿主代理的启用或停用状态，不记忆全局 TUN 开关。每次启动 Workbench 都默认「仅 AISC」，已启用则按此模式自动启动宿主代理，已停用则保持关闭。全局 TUN 每次均需用户手动开启。
- 关闭窗口至系统托盘时，宿主代理保持运行。完全退出 Workbench 时，关闭宿主代理并恢复由它改动的网络配置。退出清理不改变用户保存的启用选择。
- 待实测。分别从启用和停用状态重启 Workbench，核对代理状态。启用时验证收至托盘后请求仍可通过代理。分别在「仅 AISC」和全局 TUN 下完全退出，核对代理已停止、网络配置已恢复。

- 回归场景（待实测）。开启全局 TUN 后完全退出并重新启动 Workbench，确认宿主代理自动以「仅 AISC」运行、全局 TUN 关闭，其他宿主应用和未选择宿主代理的工作区保持原有网络路径。

## U-08 工作记录中的技能调用

- 以斜杠命令开场时，标题和预览首条用户消息均完整显示原始命令及参数。预览中后续调用同样保留原始输入。用户参数始终可见，只有技能自动注入的内容默认折叠，可展开查看并再次收起。
- 待验证。分别检查 Claude、Codex 的新增和已有记录，覆盖带参数、无参数、多行参数及普通对话。对照原始输入核对标题和预览，确保展开后不重复显示用户提问。
- 初查 [会话解析](../src/aisc/application/conversation.py) 的 `_command_entry` 将命令和参数分成两条记录，参数按旧规则折入执行过程。需分别复现标题与预览问题。历史记录缺少原始字段时的展示方式待确认。

## U-09 已安装 Workbench 时的安装器交互

- 安装包与已安装版本相同：只提供卸载，移除重新安装和添加/重组选项。
- 安装包版本高于已安装版本：只提供卸载并默认选中，不提供手动覆盖升级入口。
- 安装包版本低于已安装版本：只提供卸载，禁止直接降级安装。
- 三种场景均须用户明确确认后才执行卸载。分别验证可选操作、确认提示及取消确认或关闭窗口后原安装保持不变。

## U-17 · 2.2.2 历史工单对账

2026-12-28 · [D-197](plans/2.2.3-dev-plans/DECISION.md#L706) · [逐单核销及双向链接](archive/2.2.2-dev-plans/WRITEBACK.md#2026-12-28-跨版本核销)。#150 补证完成。其余 10 张子工单和 3 张父规格已移交后按取代关闭。2.2.2 共 35 张，完成 14 张、取代 21 张，开放 0 张。未完成场景保留在 [Batch 1](plans/2.2.3-dev-plans/batches/b1/TICKETS.md) 和 [Batch 2](plans/2.2.3-dev-plans/batches/b2/TICKETS.md)，完整安装版和主开发手测集中在 Preview，未补测的事项不算通过。

2026-12-18 逐条核对 35 条工单并在 GitHub 留下依据。当时确认 21 条已关闭，14 条保留开放（含 3 条父规格）。下列链接直达复核评论。

| 开题时保留开放的工单 | 未完成项 | 对应任务 |
|---|---|---|
| [#137](https://github.com/Wifabric/AISC/issues/137#issuecomment-7813942019)、[#159](https://github.com/Wifabric/AISC/issues/159#issuecomment-7813964757) | Claude 官方首次刷新未清除标记，双语双引擎验证 | U-10、U-12 C |
| [#141](https://github.com/Wifabric/AISC/issues/141#issuecomment-7813946571) | 安装版挂载重建失败回滚、面板与跨工作区交互 | U-12 A/C |
| [#144](https://github.com/Wifabric/AISC/issues/144#issuecomment-7813950099)、[#147](https://github.com/Wifabric/AISC/issues/147#issuecomment-7813953999) | 安装器冲突保护、独立 Docker 故障恢复与原工作区联验 | U-09、U-12 A/C |
| [#149](https://github.com/Wifabric/AISC/issues/149#issuecomment-7813957506)、[#150](https://github.com/Wifabric/AISC/issues/150#issuecomment-7813958006)、[#151](https://github.com/Wifabric/AISC/issues/151#issuecomment-7813958622) | 双渲染器回底、隔离剪贴板与安装版综合验收 | U-11、U-12 A/B/C |
| [#155](https://github.com/Wifabric/AISC/issues/155#issuecomment-7813960905)、[#156](https://github.com/Wifabric/AISC/issues/156#issuecomment-7813961458) | 回滚核验失败、标签组合与第二工作区连续请求 | U-12 A/B/C |
| [#160](https://github.com/Wifabric/AISC/issues/160#issuecomment-7813965618) | 双端面板及实际派发联验，清单勾选后仍有失败和缺测 | U-10、U-12 A/B/C |
| [#133](https://github.com/Wifabric/AISC/issues/133#issuecomment-7813947233)、[#143](https://github.com/Wifabric/AISC/issues/143#issuecomment-7813959218)、[#153](https://github.com/Wifabric/AISC/issues/153#issuecomment-7813966733) | 第 13、14、15 批父规格，分别跟踪以上相关子项 | U-09 至 U-12 |

## 独立工程维护

在仓根用 `python scripts/agent-inspect.py inventory` 清点开放项。可加 `--state closed --since 2026-12-01` 按更新时间筛选。分页缺失、重复或不完整时报错。结果超过搜索上限时缩小日期范围并用仓库列表独立核对。

`python scripts/agent-inspect.py search 关键词` 默认跳过测试、夹具、归档及依赖，可加 `--include-all` 取消附加过滤。需本机 rg。长任务示例 `python scripts/agent-inspect.py diagnose docker version`，原样传递退出码，只存允许的事件名称及行号，按摘要中的路径查看。

来源为 2026-12-18 [2.2.3 开题复盘 D-22](plans/2.2.3-dev-plans/DECISION.md#开题复盘裁定)。两项已在工作树实施，独立于 2.2.3 发布条件。见回归测试 `tests/test_agent_inputs.py`。

| 编号 | 观察与维护目标 | 验收建议 |
|---|---|---|
| R5 | [门禁运行前后核对](../scripts/agent-gates.py)原先仅比较提交、分支和文件状态清单。现以索引对象和本地变更内容计算 input_sha256，前后不同判 UNKNOWN。新增计划文件使首轮全量结果 UNKNOWN，同一已修改文件再次改写又可能漏检。 | 为受检输入记录内容摘要。用新增文件、同路径二次改写和无变化三组对照验证判定。固定基线后跑全量，后续纯文档改动走范围门禁，分开保留报告。 |
| R8 | 检查入口 `scripts/agent-inspect.py` 已复核 14 条开放工单和 0 条 PR，与独立 REST 每页 10 条查询一致。按更新时间筛选另核对 21 条已关闭工单。断网 Docker 对照中 Codex 直连及路由均保留一次超时和非零退出码。 | GitHub 查询按状态和时间筛选，保留分页与完整性核对。源码检索默认排除夹具、归档和外部依赖，可显式包含。长任务先给摘要、退出码和脱敏日志位置，按需展开。用本轮工单清点和 Docker 诊断复验，确认结果无遗漏。 |

## 历史对账

- 2026-12-18 U-17 按完成关闭 13 条。[#124](https://github.com/Wifabric/AISC/issues/124#issuecomment-7813927574)、[#134](https://github.com/Wifabric/AISC/issues/134#issuecomment-7813924261)、[#135](https://github.com/Wifabric/AISC/issues/135#issuecomment-7813939529)、[#136](https://github.com/Wifabric/AISC/issues/136#issuecomment-7813940914)、[#138](https://github.com/Wifabric/AISC/issues/138#issuecomment-7813942471)、[#139](https://github.com/Wifabric/AISC/issues/139#issuecomment-7813943871)、[#140](https://github.com/Wifabric/AISC/issues/140#issuecomment-7813945364)、[#145](https://github.com/Wifabric/AISC/issues/145#issuecomment-7813950601)、[#146](https://github.com/Wifabric/AISC/issues/146#issuecomment-7813951930)、[#148](https://github.com/Wifabric/AISC/issues/148#issuecomment-7813955124)、[#154](https://github.com/Wifabric/AISC/issues/154#issuecomment-7813959781)、[#157](https://github.com/Wifabric/AISC/issues/157#issuecomment-7813961988)、[#158](https://github.com/Wifabric/AISC/issues/158#issuecomment-7813963513)。
- 2026-12-18 U-17 按后续方案取代关闭 8 条。[#123](https://github.com/Wifabric/AISC/issues/123#issuecomment-7813938370)、[#125](https://github.com/Wifabric/AISC/issues/125#issuecomment-7813928993)、[#126](https://github.com/Wifabric/AISC/issues/126#issuecomment-7813930457)、[#127](https://github.com/Wifabric/AISC/issues/127#issuecomment-7813931766)、[#128](https://github.com/Wifabric/AISC/issues/128#issuecomment-7813933098)、[#129](https://github.com/Wifabric/AISC/issues/129#issuecomment-7813934330)、[#130](https://github.com/Wifabric/AISC/issues/130#issuecomment-7813935692)、[#131](https://github.com/Wifabric/AISC/issues/131#issuecomment-7813937135)。原三模式和自研派发要求已由原生路由与新的标签规则取代。

- 2026-12-18 主开发裁定关闭 U-15（[历史卡死](archive/2.2.2-dev-plans/decisions.md)）。原始现场已丢失，结束跟踪，未验证根因或修复。后续如再出现卡死，按新问题立项诊断。
- 2026-12-18 主开发裁定 U-13（[反馈站 #23](https://github.com/Wifabric/aisc-issues-feedback/blob/main/索引.md)，单个终端标签偶发卡住）已解决。2.2.2 已交付标签状态对账与诊断，本轮结束观察，不追加专项排查或 U-11 验收项。

[2.2.1 P17–P19](archive/2.2.1-dev-plans/HANDTEST.md) 与 [2.2.0 b3](archive/2.2.0-dev-plans/README.md) 已交付，后者覆盖 Windows 升级竞态。主开发决定终止跟踪 CLI 0.2.0 PyPI 补发及 2.1.18 leader 确认。两项仍分别为未补发、未确认。
