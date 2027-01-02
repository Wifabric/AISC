# b3 · 子工单发布与实施前检查完成

2027-01-02 · [U-116](DECISION.md#u-116--batch-3-开批指令与单项记录) 记录主开发开批指令。按 [07、08 清单](batches/b3/INTAKE.md)和[独立步骤](batches/b3/steps.txt)核对逐项答复。首次检查停在 07。D-209 两项豁免及纳入已逐条核对，U-116 解决。D-210 的 `b3 plan 07 08` 裁定校验通过，D-211 已选 Matt。尚未授权实施。

[D-212](DECISION.md#d-212--batch-3-测试入口和验收分层) 确认两组测试入口。[D-213](DECISION.md#d-213--batch-3-规格和宿主转发共享契约) 已确认 [SPEC](batches/b3/SPEC.md) 和 U-117。已发布并回读[父规格 #194](https://github.com/Wifabric/AISC/issues/194)。[D-214](DECISION.md#d-214--batch-3-工单及实施前检查) 确认的[16 张子工单](batches/b3/TICKETS.md)及 20 条直接依赖已发布并回读。[实施前检查](batches/b3/PRECHECK.md)完成，D-215 已授权路径 B 正式实施，首批为 T01、T02。开发侧代理 P01–P06 与 Preview V07 均未执行。

## b2 · 已结批

[D-191](DECISION.md#L637) 八项范围已确认。[D-192](DECISION.md#L658) 已逐项核对主开发原话，U-113 已解决。[D-193](DECISION.md#L680) 已按[开批清单](batches/b2/INTAKE.md#开批清单)正式开批。[D-194](DECISION.md#L688) 选择 Matt 标准流程，[D-195](DECISION.md#L694) 已确认三组测试入口和验收分层。[D-196](DECISION.md#L700) 已确认 [SPEC](batches/b2/SPEC.md)，发布至 [GitHub #176](https://github.com/Wifabric/AISC/issues/176)。[16 张工单与 15 条依赖](batches/b2/TICKETS.md)及验收安排已按 [D-197](DECISION.md#L706) 确认，#177–#192 已发布并回读。D-199 实施前检查通过，按依赖顺序实施。

## b2 · 两次合入与复盘已核验

2027-01-02 · [逐项验收](batches/b2/acceptance.md)与[合入证据](batches/b2/merge.md)已核对。合并后 CI 通过，[步骤记录](batches/b2/steps.txt)已核对至 retro。[复盘建议](batches/b2/retro.md)中 [B2-R1 已裁定](DECISION.md#d-206--b2-r1-终端重连首屏回归纳入收尾整改)为本批必修，[开发侧验证](batches/b2/evidence/B2-R1/README.md)通过，已随 PR #193 合入，合并后 CI 通过。[B2-R2](DECISION.md#d-207--b2-r2-多工作区接收方核验) 已移交 Batch 3 任务 08，尚未实施。[B2-R3](DECISION.md#d-208--b2-r3-步骤记录与复验移交) 仅登记迭代输入。已结批。

[U-115](DECISION.md#d-204--u-115-修复裁定与-linux-复验) 原导致 T16 联验失败与 [T07 专项](batches/b2/evidence/T07/README.md) continuity-timeout FAIL，历史 FAIL 和诊断对照全部保留。按 D-204 修复后，2026-12-31 本地已快进 6c11e5dc：Linux 全量门禁 PASS，T16 两原入口集成复验 PASS（18+4），U-115 本地技术阻断解除，见 [source.md](batches/b2/source.md) 与 [T16 README](batches/b2/evidence/T16/README.md)；远端 a1be4869 的 [Workbench CI](https://github.com/Wifabric/AISC/actions/runs/52930195870) 与 [Documentation](https://github.com/Wifabric/AISC/actions/runs/52930195855) 经 gh 核对 4 jobs 全部 success。用户／验收负责人已按 [D-205](DECISION.md#d-205--batch-2-正式签收) 正式签收 Batch 2（非 wangyuncepu 本人签字或 GitHub 审批），签收时暂缓合并，后续合入另见上文。T07 完整矩阵未跑，Preview 与发布前矩阵边界不变；B1 延期（D-189、U-112）不变。其余[双线审查发现](batches/b2/review.md)已完成三轮修正复核。Batch 2 结批时仅移交 Batch 3 的[开批准备清单](batches/b3/INTAKE.md)。见[实施交接](batches/b2/HANDOFF.md)。

## b1 · incomplete · 已跳过剩余验收

[D-189、U-112](DECISION.md#L619) · 以下为跳过时的未决项，保留原判和依赖，不再按旧顺序自动补验。

- U-106 · [D-165 至 D-180](DECISION.md) 已确认分工及 P01–P12 边界。第 2 批接收双引擎和 Linux 对照，第 5 批接收两组 0.4.0 配对，主开发实操归 Preview。边界复核结束，原计划按[剩余清单](batches/b1/acceptance-scope.md#本批剩余清单)补验。版本循环停在 acceptance，暂停逐项扩展工具。
- D-177 · [P09](batches/b1/acceptance-scope.md#p09-安装失败与回滚) 待 P04，四项安装事务故障、四组镜像失败和一次限额盘均未授权执行。与 P12 共用满足条件的 ImageRetry、LowSpace。
- D-178 至 D-180 · [P10–P12](batches/b1/acceptance-scope.md#p10-至-p12-构建报告与同包验收) 复用 P10 构建证据，签收时主开发核对。P11 沿用 D-156。P12 仍缺前置、两项隔离场景和整包人工报告，七份原件尚未齐备，汇总 BLOCKED。
- D-175 · [P08](batches/b1/acceptance-scope.md#p08-历史基线与旧卸载器) 待 P04。两条历史基线交叉语言覆盖，未知卸载器和三项故障未验，故障未授权。当前没有适用前序 Preview，记 NOT RUN，不单独阻塞本批。
- D-174 · [P07](batches/b1/acceptance-scope.md#p07-重装与数据恢复) 待 P04 通过。两条完整重装、独立快照分支及一次迁移失败回滚均待验，故障注入未授权。
- D-176、D-181 · [U-109](batches/b1/acceptance-scope.md#u-109-整改归属) 已补前序选择、工作流与报告校验。现有样本只证明本地分支与拦截行为。真实前序迁移按 D-175 执行。
- D-182 · [U-110](batches/b1/remediation.md#u-108-与-u-109-迁移验收整改) 两项隔离样本 FAIL。较早预览可能进入手动指引，保持未修复。实际应验的迁移不能因此跳过。
- D-173 · [P06](batches/b1/acceptance-scope.md#p06-docker-资源清理与故障) 待 P05 同条件四组证据，另补四组正常卸载和双语确认、取消。引擎不可用与部分清理失败两项均未授权、未执行。
- D-172 · [P05](batches/b1/acceptance-scope.md#p05-卸载保留与四种组合) 四组安装版实测及双语确认、取消均待 P04 通过。P05 未签收，P06 前置未满足。
- D-187 · [P04 英文首装及四组核心验证](batches/b1/evidence/T04/README.md#结果与证据索引)通过，中文两组保留早期异常。
- D-188 · [双语离线更新提示和异目录](batches/b1/evidence/T04/README.md#L81)通过。独立入口出现确认窗口，取消后未改变七项状态，启动器均返回 2。[U-111](DECISION.md#L615) 待裁。保留原始 FAIL。另缺实际卸载及矛盾状态实机验证，须另行授权。真实 Actions 异目录尚未执行，P04 未签收。
- D-186 · [P02 实连](batches/b1/evidence/T02/README.md#三组安装版连接结果) 三组本地复验通过，保留首轮脚本失败。独立 SSH 测试机未提供，仍为 NOT RUN，不启动服务或用回环抵扣。
- D-169 · [P03](batches/b1/acceptance-scope.md#p03-cli-来源与资源校验) 四组安装版验证待 P02 本批四项通过。按相同条件复用 P02、P05 的证据，缺项单补。故障注入未授权。
- U-108 · [D-184](DECISION.md#L579) 将真实降级检查和 P04 降级两格转 Preview V04、V12，NOT RUN。[缺高版本](batches/b1/acceptance.md#L255)不再是 Batch 1 的验收前置。异目录自动化留本批。D-185 已本地修正[阶段判定](batches/b1/acceptance-scope.md#u-108-整改归属)，尚未执行真实 Actions。D-183 暂缓构建不变。
- U-107 · [D-167](DECISION.md) 保留在 Batch 1。[活动会话期间 Docker 引擎异常断开](batches/b1/acceptance-scope.md#引擎异常断开的归属)仅补一次隔离环境开发侧实测。NOT RUN，故障注入未授权。P01 整项仍阻塞。

- U-105 · [P02 已有证据](batches/b1/evidence/T02/README.md)按 D-168 分层采纳。D-164 原 .542 单次授权已结束。安装版 Workbench 对旧端、后续兼容测试端、协议不符端和独立外部 SSH 的实际连接均 NOT RUN，P02 仍阻塞 P03 实测。

2026-12-25，U-90 至 U-93 分别由 D-109 至 D-112 完成。父规格与十二张子工单已发布，[步骤记录](batches/b1/steps.txt)通过开工前结构检查。先前待确认工单事项已解除。

[实施前检查](batches/b1/PREFLIGHT.md)记录主工作树与提交基线差异。主开发已按 D-113 触发实施，已提交基线并完成[十二张工单实现](batches/b1/HANDOFF.md)。

- U-94 · 独立 session 退出异常与 serve 管道分开跟踪。基线与 31cb602f 均复现。D-114 纳入 T01 整改，须同时检查成功、非零退出和传输故障。[D-158 原 .542 安装版](batches/b1/evidence/T01/README.md)独立 CLI 和 serve 的 0、7、130 复验通过，保留首轮准备失败，Workbench 退出 7 通过。引擎断开另裁。
- U-104 · [Hyper-V 自动验收](batches/b1/evidence/T12/u104.md)已实施，D-162 单次工具实测通过。P01 正常路径已按 D-166 采纳。
- U-103 · [P01 手测](batches/b1/evidence/T01/README.md)曾出现 Ctrl+V 输出字母 v。主开发随后确认两次输出 542，成功粘贴路径和异常原因未核实。[D-166](DECISION.md) 转 [Preview V14](HANDTEST.md#p01-交互体验) 对照，未判定产品缺陷。
- U-95 · [fresh-001 实机记录](batches/b1/evidence/T12/lab.md)。internal.538 的 CI 迁移 9/9 通过。普通权限控制台、来宾预检、中文安装和启动已核实。首次镜像构建未取得固定摘要的 Node 基础镜像。保留原安装复测，第三源已通过固定摘要检查，后续两次分别在 zsh 插件下载、apt 主包安装失败。清华源 HTTP 路径出现 403，首装无旧镜像却提示已保留原镜像。.538 的 Fresh 未运行完整检查，保留该次失败现场。.539 另按 D-128、D-129 记录。[.541 Fresh](batches/b1/evidence/T12/lab.md) D-146 全部 14 项首测通过，来宾状态 PENDING，尚未签收。不可在日常主机执行卸载清理或故障注入。仍需按[手测表](HANDTEST.md)核对中英文、独立 CLI 共存、数据及资源保留、失败恢复，并补外部 SSH 和配套版本矩阵。
- U-96 · D-116 纳入 T12。实测 Hyper-V 复制导入分配了新 VM ID，但保留基线 BIOS UUID。[fresh-001 至 fresh-004](batches/b1/evidence/T12/lab.md) 已分别修正并独立核验，仓库克隆脚本仍缺少此项校验。每台新克隆都要独立核验身份。来宾预检不代替安装授权或故障注入条件。
- U-97 · [D-121 对照](batches/b1/evidence/T12/lab.md)中 Debian 官方源 6 次 HEAD 均返回 200，清华源 3 次返回 403，含同一插件的 HTTP 与 HTTPS。按 D-122 保持联网后复测，主包和 zsh 插件均已解包。D-123 仅允许两项 Codex 测试改用容器级断网。两次在 Python 依赖层返回 403。[D-124 整改](batches/b1/evidence/T12/u97.md)已实施。宿主精简构建实测切换至 Debian 官方源成功。D-125 生成 [internal.539](batches/b1/acceptance.md)，CI 迁移 9/9 通过，清单与包摘要验证通过。按 [D-127](batches/b1/evidence/T12/lab.md) 保存 fresh-001，在 fresh-002 保持联网。来宾预检通过，按 D-128 简体中文首装并启动，无缓存构建成功。zsh 编译依赖三轮清华源失败后自动切换，官方源首轮下载成功。新包中英文安装版与故障回归未完成，禁止签收。
- U-98 · [.539 Fresh 首测](batches/b1/evidence/T12/lab.md) 13/14。native/claude 运行 146.01 秒退出 1，报告缺原始异常。Fresh 为 FAIL，不能进入 Recovery。已记录默认回放超出 D-129 两项故障范围。D-130 单跑 PASS。[D-131 原并发复现](batches/b1/evidence/T12/u98.md) 13/14，Claude 重排与旧路由恢复场景超出 30 秒。该轮注入命中和回滚结果未知。[D-132 分步对照](batches/b1/evidence/T12/u98.md)单跑 1/1、三线程 14/14 通过，均命中故障并恢复旧路由。[D-133 首轮](batches/b1/evidence/T12/u98.md) 13/14，重排 7.310 秒，回滚与旧路由派发通过，后续 Claude 菜单选中标记等待 12 秒失败。未启动第二轮。保留首测 FAIL，原重排超时与菜单断言分别待查，[D-134 菜单单跑](batches/b1/evidence/T12/u98.md) 1/1 通过，原轮询实际识别 B 及改序后的 A。首个箭头不能代表菜单高亮，逐键位置未知。[D-135 三线程](batches/b1/evidence/T12/u98.md) 13/14，重排 6.790 秒，菜单逐键高亮、关闭和选中 B 至 A 均验证通过。模拟上游等待放行 20 秒超时，主流程请求记录断言失败。具体原因待查，原重排超时和菜单失败分别跟踪。[D-136 三线程](batches/b1/evidence/T12/u98.md) 14/14，第 42 轮放行等待约 18.071 秒，四次路由操作合计 17.469 秒，两轮请求均唯一且上游、模型正确。未复现之前的失败，保留首测 FAIL。[D-137 静态审查](batches/b1/evidence/T12/u98.md)确认同序重复同步、累计放行时间风险和线程失败归因缺口。[D-138](batches/b1/evidence/T12/u98.md) 已本地集成异常传递、脱敏归因和双引擎路由同步整改。[D-139 internal.540](batches/b1/acceptance.md) 迁移 9/9 及本地复算通过，[D-140 fresh-003 预检](batches/b1/evidence/T12/lab.md)通过，D-141 首装和启动成功，首次无缓存构建受 U-99 阻塞。[D-145 internal.541](batches/b1/evidence/T12/lab.md) 已完成首次无缓存构建。[D-146](batches/b1/evidence/T12/u98.md) 原三线程下两条原生回放通过，42 和 43 各唯一完成，原超时判据保持。报告仅有用例总耗时，无分步计时。
- U-99 · [D-141 首次无缓存构建](batches/b1/evidence/T12/lab.md)在 59/71 下载 zsh 5.9.2 源码失败。主站三次 404，SourceForge 三次传输不完整。阻塞 .540 Fresh 和 U-98 实机复验。[D-142 本地整改](batches/b1/evidence/T12/u99.md)改由 Debian apt 维护 zsh，保留 .540 FAIL。[D-143 internal.541](batches/b1/acceptance.md) 迁移和本地复算通过，[D-144 / D-145 fresh-004](batches/b1/evidence/T12/lab.md) 预检、中文首装、启动及首次无缓存构建通过。apt 解包 zsh 5.9-4+b15 及两项插件，版本命令返回 5.9。[D-146](batches/b1/evidence/T12/u99.md) 成品镜像、实际 zsh 版本、终端自动建议及语法高亮均通过。[D-157 原 .542 交互复验](batches/b1/evidence/T12/u99.md)同样通过。
- U-100 · [cc-switch 清单和实际版本核对](batches/b1/evidence/T12/lab.md)。.540 的清单声明 v5.11.4，配置、Dockerfile 和预置归档为 v5.13.0。[.541 首次构建](batches/b1/evidence/T12/lab.md) 再次提示回退到 Dockerfile ARG。按 D-142 单独跟踪，先核对解析器选择、回退及成品版本。[D-146 成品镜像](batches/b1/evidence/T12/lab.md) 实测 5.13.0。D-153 的 .542 再次提示回退，D-154 成品核实 cc-switch 5.13.0。清单与解析路径差异仍待查，未纳入 U-99 改码，也未另设发布门。
- U-101 · [D-146 终端观察](DECISION.md) 中 T1 已能回显输入，但标签仍显示「启动中」。[D-147 组件对照](batches/b1/evidence/T12/u101.md)复现初始标签在回执先到时未更新。会话状态已为 running。未采集原来宾的事件顺序。D-149 已集成，组件回归通过，[D-154 同包复验](batches/b1/evidence/T12/u101.md) 已通过，.542 可见 DOM 和 WebGL 均在创建 T2 前清除 T1 启动文字，未重开历史卡死事项。
- U-102 · [D-147 双语刷新检查](batches/b1/evidence/T12/lab.md)使用仅含语言和格式号的临时设置。中英文均被安装版数据目录识别拦截，未执行 Claude 和 Codex 的刷新断言。保留原始失败。[D-148](DECISION.md) 已修正验收工具，原 .541 两语言均进入实际检查，U-102 工具阻塞解除。
- U-10 · [D-148 同包实测](batches/b1/evidence/T12/lab.md) 中英文各 3/4。仅 Claude 默认官方项确认刷新后合成登录标记未清除，两份结果均 FAIL。按 D-11 和原批次计划交第二批 04 R1。
- [.541 同包汇总](batches/b1/acceptance.md) full、desktop、recovery 均 PASS。补齐手测矩阵和人工报告后交主开发签收。D-150 的 .542 已通过 CI 迁移及本地复算，D-152 已在 fresh-005 完成只读预检，D-153 简体中文首装、启动及首次无缓存构建成功。D-154 Fresh 首测 14/14、可见双桌面各 6/6、U-101 实机复验通过。[D-155 逐项核对](HANDTEST.md) 后，P01–P09 整项未完成，P10 已有构建和异常验证，[D-156 主开发核对 P11 通过](batches/b1/evidence/T11/README.md)，[D-157 的 .542 双 Recovery 汇总通过](batches/b1/evidence/T12/lab.md)。P12 仍缺其余实机证据和人工报告。未签收。换包须重验，不能沿用旧候选的结论。未合入 develop，尚未复盘。
