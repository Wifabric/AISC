# Workbench 2.2.2 整版复盘

2026-12-14 · [阶段 6 裁定](decisions.md#D-62) · [正式版验证](final.md)

## 结论

15 批中，最值得保留的做法是让安装器、已安装程序和真实请求分别提供证据。最该优先补的是把正式发布与结项的关键核对收进仓库脚本。此次发布已逐项核验，后续执行者仍需从对话复原部分操作。

## 哪些证据改变了判断

| 阶段 | 观察与处理 |
|---|---|
| 第 1–5 批及第 6–12 批 | 首轮覆盖供应商、工作区、扩展与安装。preview.2 的 T1–T5 和后续 T3/T5 复测暴露了源码测试覆盖不到的用户路径。[批次记录](README.md)和[第 7 批差异](BLOCKED.md)保留了原始失败。preview.3 使用本地包，不能用预览序号推算 CI 发布次数。远端实际有 .1、.2、.4、.5、.6、.7 六个预览标签。 |
| 第 13 批 | [preview.4](preview4.md) 之后按 [D-27](decisions.md#D-27) 改用 cc-switch 原生路由、移除聚合入口。[preview.5](preview5.md) 本机安装退出 0，旧离线包却令校验失败。移出文件后 14 项通过，只能证明该环境可恢复。 |
| 第 14–15 批 | [preview.6](preview6.md) 已有终端和安装证据，运行中的代理仍能阻断队列同步。[preview.7](preview7.md) 直接观察模拟上游实收、重排、失败回退和端口冲突，并发现 Claude 首次刷新与恢复探针差异。 |
| 正式发布 | [D-58、D-59](decisions.md#D-58) 仅解除预览两项阻断。正式版按 [D-61](decisions.md#D-61) 另验。CI 干净首装通过，六份升级报告 62/62 步通过，本机原位升级首次 14/14 通过。未覆盖的恢复与剪贴板场景仍在[待办](../../TODO.md)。 |

[preview.4 复盘](owners/preview4-retro.md)和[preview.6 复盘](owners/preview6-retro.md)已经交付预览发布、验收汇总、隔离来宾机和恢复探针等工具。以下保留最初提案。主开发随后裁定全部落实，见[执行结果](#retro-results)。

## 按风险排序的改进提案

### R1 · 高 · 固化正式发布的同提交检查

**归因**　[发布脚本](../../../scripts/release-preview.py)只接受 preview.N，且只识别 push 构建。正式版候选只改文档及验收工具，CLI 与 Linux/macOS 被路径过滤。本次手动触发两条构建，另写临时命令核对三条运行、发布标签和下载摘要。预览脚本无法直接重放这条路径。

**最小改动**　AISC 发布维护者在 scripts/ 下增加正式版入口，复用现有证据、发布和下载校验。默认只读，明确发布时核对独立正式授权、干净提交门禁和远端 develop。只接受同仓、同分支、同 SHA 的指定工作流最新有效运行。保留事件类型。已存在同提交标签时仅核验，异提交停止。

**验收**　用 [正式版三条运行](final.md)只读回放。错 SHA、旧成功覆盖新失败、错分支、缺正式授权或摘要不符必须失败。重复运行不推标签。

### R2 · 高 · 结项继续校验收尾与正式发布裁定

**归因**　[status.py](../../../scripts/acceptance/status.py) 仅阶段 5 核对 close。[计划一致性脚本](../../../scripts/check-plan-consistency.sh) 只传计划目录。用临时副本分别撤掉结构行，阶段 5 缺 D-55 会失败，阶段 6 缺 D-55 或 D-60 仍返回 ACCEPTED。缺 D-58 在两项豁免核对时被拒。此处 ACCEPTED 只表明预览签收，不能覆盖结项条件。实际裁定完整。

**最小改动**　AISC 验收维护者在 scripts/check-plan-consistency.sh 接入独立结项检查，阶段 6 复核 close、正式 publish 及 final.md 的标签和提交。对有豁免的预览检查摘要登记格式，发布前用原报告重算。区分只查登记与实证核验。在 tests/test_preview_acceptance.py 增加跨阶段反例。

**验收**　临时计划缺 D-55 或 D-60、错版本、跨候选豁免、替换原报告分别失败。真实计划通过。归档后的历史版本无需伪造新格式。

### R3 · 高 · 把首次刷新纳入安装版回归

**归因**　[U-28](decisions.md#U-28) 的初始状态是 default，界面已显示 Claude 官方为当前。首次确认只切换了底层选择，第二次才清除合成标记。只断言按钮、选中状态或单次 IPC 返回值会漏检。

**最小改动**　AISC 供应商模块维护者把 preview.7 的中英文隔离复现步骤固化到 scripts/acceptance/desktop/，与 workbench/src/features/ccswitch/ 下的组件测试配对。按 [D-56](decisions.md#D-56) 将产品修复留到下一版裁定。

**验收**　分别从 default、显式官方进入，覆盖 Claude 和 Codex。取消保留标记，首次确认即清除，顶部刷新只改列表。仅用合成凭据。当前版本应能稳定复现已知失败。

### R4 · 中 · 让恢复探针区分持续输出与滚动失效

**归因**　[现有探针](../../../scripts/acceptance/desktop/auto-recovery.mjs) 一次下滚后等待 450 ms，要求视口恰好位于移动中的底部。[U-29](decisions.md#U-29) 两种渲染器首测均失败，连续滚动和停止输出对照均可回底。现有证据不足以认定产品滚动故障。

**最小改动**　AISC 终端测试维护者记录限时内的视口和末行轨迹，分开测试持续输出时能向下推进、停止输出后能回到已知末行。保留原结果和超时证据。

**验收**　DOM、WebGL 均跑动态与静态用例，禁用滚动的负对照必须失败。任务身份、输入计数、协议应答与剪贴板各自保留结果。

### R5 · 中 · 在预览前确认隔离环境能承担哪些验收

**归因**　[已有来宾机工具](../../../scripts/acceptance/README.md) 未获得可用的干净 Windows 基线。CI 的安装测试无法证明真实桌面剪贴板或独立 Docker 故障恢复已测。

**最小改动**　主开发负责指定可用基线，AISC 验收维护者在预览计划中记录现有 guest.ps1 的只读预检结果。缺环境时提前列出替代证据及待裁项，逐版取得授权。

**验收**　能列出可执行、缺环境和需单独授权的场景。缺隔离时拒绝故障注入，不动日常剪贴板。具备条件后在一次性来宾机补验 [U-25](decisions.md#U-25)。

### R6 · 中 · 让归档前的计划入口指向最终裁定

**归因**　计划批次表停在第 12 批，后续三批散见工单图、交接和验收页。旧记录中的待裁措辞与后续裁定并存，恢复上下文需要逐页核对。

**最小改动**　AISC 计划维护者在 README.md 补第 13–15 批索引、对应预览及最终处置链接。复用 scripts/check-plan-consistency.sh 检查已登记工单图是否缺少入口。保留各轮首测原文。

**验收**　从计划首页能定位 15 批、正式版验证和转期事项。缺一份已登记工单图的链接即报错。preview.3 明示本地包，历史失败不改写。

<a id="retro-results"></a>
## 执行结果 · 2026-12-14

依据 [D-63](decisions.md#D-63)，集成提交 `47cff057`。本次只更新工具、测试和计划。正式标签仍指向 `579f3c63`。

| 项 | 执行证据 | 尚待验证 |
|---|---|---|
| R1 | [正式入口](../../../scripts/release-final.py) 用 D-60 两次只读回放 2.2.2。首次匿名 API 请求遇到 403，使用进程内认证后复核三条同提交 CI、NSIS、既有标签及安装器摘要，未重复推送。见[操作说明](../../agents/release-close.md)。 | 创建新标签的路径仅作离线测试。 |
| R2 | [验收脚本](../../../scripts/acceptance/status.py) 由原计划一致性入口调用。阶段 6 继续核对 close，另验正式 publish、标签与提交链接。缺裁定、错提交、重复摘要反例通过。原五份预览报告重算仍为 ACCEPTED，首装 NOT RUN 和恢复 FAIL 原样保留。 | 离线校验仅比对登记，实证须传入原件。 |
| R3 | [安装版回归](../../../scripts/acceptance/desktop/official-refresh.mjs) 用正式安装器对应程序和独立容器实测。中英文各 3/4 通过，唯一失败均为 Claude default 首次确认保留标记。Claude 显式官方与 Codex 两种入口均通过。两端取消、列表刷新和另一端标记均符合预期。组件测试验证首次确认调用 official。 | U-28 仍是产品已知失败。未使用个人账号。 |
| R4 | [恢复探针](../../../scripts/acceptance/desktop/auto-recovery.mjs) 在 DOM、WebGL 实测。动态视口分别从 8 到 11、7 到 10。静止回底 16/16、15/15。两端按键计数均为 1、1、2、3、3。Chromium 实际禁用滚动时两端均按预期报超时。 | 两份恢复报告为 PENDING，隔离剪贴板 NOT RUN。 |
| R5 | [环境清单](../../../scripts/acceptance/vm/readiness.ps1) 接入新预览标签发布前检查。无来宾与错误 UUID 均未授予执行权限。跨版本记录拒绝。现有来宾执行入口仍独立核验身份和候选。 | 缺可用 Windows 来宾基线。Fresh、Recovery、ImageRetry、LowSpace 的来宾执行均未跑。不影响已发布的 2.2.2。 |
| R6 | [计划首页](README.md) 补齐 13–15 批与最终处置。preview.3 标为本地包。缺工单图链接的反例通过。 | 归档移动留在后续结项步骤。 |

本地证据在集成树 `.tools/checks/retro222-*`。zh1 首轮错误假定 Codex 首次刷新后会切到显式官方行。已改为在一次性测试库设置第二个场景，正式对照看 zh2 和 en1。恢复看 dom1、gl1 的 exercise.json 和 desktop.json。首次失败保留。范围门禁 `0a799edc6c3f` 通过，Python 2171 通过、76 跳过，Vitest 1104 通过，类型与计划一致性通过。另跑桌面探针 5 项通过，发布及验收定向测试 60 项通过。

## 2026-12-28 跨版本核销

按 [D-197](../../plans/2.2.3-dev-plans/DECISION.md#L706) 补录本次对账。保留原始发布结论、失败和缺测。2.2.3 的[工单图](../../plans/2.2.3-dev-plans/batches/b2/TICKETS.md)已发布，父规格 [#176](https://github.com/Wifabric/AISC/issues/176) 下 16 张子工单和 15 条直接阻塞关系均已回读。

- 通过 GitHub 仓库列表 `issues?state=all` 每页 100 条复核。创建新工单前 100 + 76 条，发布后及最终复查均为 100 + 92 条，第二页为终页，按 ID 去重无重复。分离 PR 后按标题含 2.2.2 及[上次清单](../../TODO.md#u-17--222-历史工单对账)双向比对。#123–#160 排除 #132、#142、#152 共 35 张，另核 #161，四份 PR 均已合并。
- 先前 13 张已完成、8 张被取代，余下 11 张子工单先处理，再核销 3 张父规格。#133 原生子项为空，按[第 13 批工单图](batch-13-tickets.md)核 #134–#141。#143、#153 按原生关系分别核 #144–#151 和 #154–#160。
- [v2.2.2](https://github.com/Wifabric/AISC/releases/tag/v2.2.2) 与 [internal.542](https://github.com/Wifabric/AISC/actions/runs/52095072310) 的终端组件 Git 对象均为 `9d022d8c794d7fb99f1a7c1ea2d7f21a59bad45b`。#150 仅以补测确认已交付的操作。DOM、WebGL 各 6/6，单份 PENDING、合并 Recovery PASS。新候选仍需独立验证。
- 先在 10 张承接工单写入来源与遗留条件，再写旧单评论并核销。已核对 24 条评论、14 个关闭原因及旧单可领取标签移除结果。以下编号链接直达相应评论。移交按 `not_planned` 关闭旧范围，未把补验计作通过。[D-189](../../plans/2.2.3-dev-plans/DECISION.md#L619) 的延期仍有效。

| 旧单 | 原因 | 承接或证据 | 本次核对 |
|---|---|---|---|
| [#137](https://github.com/Wifabric/AISC/issues/137#issuecomment-8146817989) | 取代 | [#177](https://github.com/Wifabric/AISC/issues/177#issuecomment-8146808624) | 卡片布局和编号已有证据。遗留的 Claude 默认官方项首次确认仍失败，按 U-10 在中英文分别对照两引擎、默认和显式官方项、确认与取消。 |
| [#141](https://github.com/Wifabric/AISC/issues/141#issuecomment-8146821030) | 取代 | [#174](https://github.com/Wifabric/AISC/issues/174#issuecomment-8146807271)、[#192](https://github.com/Wifabric/AISC/issues/192#issuecomment-8146816117) | 按 U-12 A/C 补安装版冷启动、挂载变更后重建失败时原容器可恢复及持久数据保留，并联验双语面板、原工作区和第二工作区交互。挂载恢复与安装文件回滚分开取证。 |
| [#144](https://github.com/Wifabric/AISC/issues/144#issuecomment-8146824400) | 取代 | [#166](https://github.com/Wifabric/AISC/issues/166#issuecomment-8146802872)、[#174](https://github.com/Wifabric/AISC/issues/174#issuecomment-8146807271) | U-09 改用先卸载再安装。U-12 A 仍需在适用入口核验同名改包、归属不明包、用户文件保护、冲突路径与处理提示，拒绝时比对文件和注册状态。静默码不能代替交互。 |
| [#147](https://github.com/Wifabric/AISC/issues/147#issuecomment-8146827531) | 取代 | [#171](https://github.com/Wifabric/AISC/issues/171#issuecomment-8146805842)、[#169](https://github.com/Wifabric/AISC/issues/169#issuecomment-8146804466) | 按 U-12 A/C 在独立 Docker 验证重建失败保留程序和旧可用镜像、下次启动重试，以及恢复后原工作区可用。CLI 单跑和首次无缓存失败均不能代替该场景。 |
| [#149](https://github.com/Wifabric/AISC/issues/149#issuecomment-8146830803) | 取代 | [#189](https://github.com/Wifabric/AISC/issues/189#issuecomment-8146811464)、[#190](https://github.com/Wifabric/AISC/issues/190#issuecomment-8146813117) | 保留两个渲染器单次滚动的失败记录。按 U-11 先验证移动视口、固定末行和恢复后连续跟随，再分别核验 DOM、真实 WebGL 和原任务连续性。 |
| [#150](https://github.com/Wifabric/AISC/issues/150#issuecomment-8146834222) | 完成 | [D-157 回读](../../plans/2.2.3-dev-plans/batches/b1/evidence/T12/lab.md#L555) | 2.2.2 已交付，.542 补齐真实系统剪贴板、手动重载、主动关闭及任务连续性，未追认整批 |
| [#151](https://github.com/Wifabric/AISC/issues/151#issuecomment-8146837617) | 取代 | [#174](https://github.com/Wifabric/AISC/issues/174#issuecomment-8146807271)、[#189](https://github.com/Wifabric/AISC/issues/189#issuecomment-8146811464)、[#191](https://github.com/Wifabric/AISC/issues/191#issuecomment-8146814553) | 保留十组启动与输入结果。覆盖升级按 U-09 新方案取代。U-12 A/B/C 仍需同一候选按适用场景核对干净首装、冲突、重建与原工作区恢复、双渲染滚动和诊断。旧版单项豁免不沿用。 |
| [#155](https://github.com/Wifabric/AISC/issues/155#issuecomment-8146840889) | 取代 | [#174](https://github.com/Wifabric/AISC/issues/174#issuecomment-8146807271)、[#180](https://github.com/Wifabric/AISC/issues/180#issuecomment-8146810048)、[#192](https://github.com/Wifabric/AISC/issues/192#issuecomment-8146816117) | U-12 A/C 的遗留场景是旧端口迁移回滚后核验本身失败。安装版应显示未确认，不能误报生效，并以实际请求验证目标与第二工作区。安装器回滚、单独占用端口和隔离回放均不能抵扣。 |
| [#156](https://github.com/Wifabric/AISC/issues/156#issuecomment-8146843937) | 取代 | [#192](https://github.com/Wifabric/AISC/issues/192#issuecomment-8146816117) | 按 U-12 B/C 补最后标签关闭前后的迁移保护，覆盖分屏、后台、Bash、退出未关闭页和第二工作区。区分停机迁移的标签保护与普通供应商互切的活跃会话判定，核对关最后一页后仅迁移一次。 |
| [#159](https://github.com/Wifabric/AISC/issues/159#issuecomment-8146847034) | 取代 | [#177](https://github.com/Wifabric/AISC/issues/177#issuecomment-8146808624) | 列表刷新、第三方重应用和取消已有对照。U-10 仍需双语复验官方首次确认只清目标标记，保留旧版两次确认才生效的失败记录。 |
| [#160](https://github.com/Wifabric/AISC/issues/160#issuecomment-8146850356) | 取代 | [#177](https://github.com/Wifabric/AISC/issues/177#issuecomment-8146808624)、[#180](https://github.com/Wifabric/AISC/issues/180#issuecomment-8146810048)、[#192](https://github.com/Wifabric/AISC/issues/192#issuecomment-8146816117) | 原清单虽已勾选，安装版联验仍有失败和缺测。按 U-10、U-12 补同一候选双语确认、两引擎直连与路由实际派发、第二工作区连续请求、标签组合及旧端口回滚核验失败交互。 |
| [#133](https://github.com/Wifabric/AISC/issues/133#issuecomment-8146855226) | 取代 | [#174](https://github.com/Wifabric/AISC/issues/174#issuecomment-8146807271)、[#177](https://github.com/Wifabric/AISC/issues/177#issuecomment-8146808624)、[#192](https://github.com/Wifabric/AISC/issues/192#issuecomment-8146816117) | 第 13 批按原工单图核对 #134–#141。其余子项已完成，#137 和 #141 的首次刷新、挂载恢复与跨工作区验收由 2.2.3 接续。合入记录 #142。 |
| [#143](https://github.com/Wifabric/AISC/issues/143#issuecomment-8146858137) | 取代 | [#174](https://github.com/Wifabric/AISC/issues/174#issuecomment-8146807271)、[#189](https://github.com/Wifabric/AISC/issues/189#issuecomment-8146811464)、[#191](https://github.com/Wifabric/AISC/issues/191#issuecomment-8146814553) | 第 14 批逐项核对 #144–#151。#150 的手动处置已补证。#144、#147、#149、#151 的安装保护、恢复与同包联验已移交。合入记录 #152。 |
| [#153](https://github.com/Wifabric/AISC/issues/153#issuecomment-8146861061) | 取代 | [#177](https://github.com/Wifabric/AISC/issues/177#issuecomment-8146808624)、[#180](https://github.com/Wifabric/AISC/issues/180#issuecomment-8146810048)、[#192](https://github.com/Wifabric/AISC/issues/192#issuecomment-8146816117) | 第 15 批逐项核对 #154–#160。#155、#156、#159、#160 的旧端口恢复、标签保护、首次刷新与实际派发联验已移交。合入记录 #161。 |

最终 35 张均已关闭，14 张按完成、21 张按取代。2.2.2 开放数为 0。2.2.3 尚有 30 张开放工单，含两个父规格。
