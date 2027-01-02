# Batch 3 工单与依赖

2027-01-02 · Matt /to-tickets · 单一主开发切片 wangyuncepu · [GitHub 父规格 #194](https://github.com/Wifabric/AISC/issues/194) · [确认规格](SPEC.md) · [D-213](../../DECISION.md#d-213--batch-3-规格和宿主转发共享契约) · [代码事实](INTAKE.md#spec-代码事实核对) · [Preview V07](../../HANDTEST.md#batch-3-宿主代理与通道手测草案)

[D-214](../../DECISION.md#d-214--batch-3-工单及实施前检查) 已确认全部工单、依赖与验收安排。子工单已发布至 GitHub，已按依赖分派，进度见[实施与验证](source.md)。T 编号仅指 b3，P 编号仅指代理验收。16 张工单，20 条直接依赖，覆盖 19 个用户故事。

| 工单 | 任务 | 直接前置 | 用户故事 | 验收 | 可独立核验的交付 |
|---|---|---|---|---|---|
| [#195](https://github.com/Wifabric/AISC/issues/195) [T01 Windows 离线核心与修复提示](owners/wangyuncepu/tickets/T01.md) | 07 | 无 | 1、2、19 | P01 | 在无 Docker、无下载的 Windows 环境，Workbench 能识别可用的随包核心，资源损坏时明确阻止启用。 |
| [#196](https://github.com/Wifabric/AISC/issues/196) [T02 Linux 镜像离线核心与旧容器对照](owners/wangyuncepu/tickets/T02.md) | 07 | 无 | 1、2 | P01 | 两种 Linux 架构的容器能从交付资源取得正确核心，旧容器是否兼容有独立证据。 |
| [#197](https://github.com/Wifabric/AISC/issues/197) [T03 无 Docker 启用宿主单实例](owners/wangyuncepu/tickets/T03.md) | 07 | T01 | 1、2、3、4、19 | P01、P02 | 不启动 Docker 也能用普通权限启用宿主代理，多窗口共用同一健康实例。 |
| [#198](https://github.com/Wifabric/AISC/issues/198) [T04 托盘、退出和重启偏好](owners/wangyuncepu/tickets/T04.md) | 07 | T03 | 4、5、6、18、19 | P02 | 关闭单个窗口或进入托盘不中断服务，完全退出先恢复后停核，重启只恢复启用偏好。 |
| [#199](https://github.com/Wifabric/AISC/issues/199) [T05 更新与订阅请求遵从宿主出口](owners/wangyuncepu/tickets/T05.md) | 07 | T03 | 7、16、19 | P03 | 启用仅 AISC 后，更新检查、更新下载和订阅请求都走选定出口，代理失败时不会偷偷直连。 |
| [#200](https://github.com/Wifabric/AISC/issues/200) [T06 内嵌外部资源与独立浏览器隔离](owners/wangyuncepu/tickets/T06.md) | 07 | T03 | 7、16、19 | P03 | Workbench 内加载的外部资源经宿主代理，独立浏览器及其他宿主应用仍走原有网络。 |
| [#201](https://github.com/Wifabric/AISC/issues/201) [T07 受管 CLI、扩展和技能下载](owners/wangyuncepu/tickets/T07.md) | 07 | T03 | 7、16、19 | P03 | 常驻 CLI 和由 Workbench 发起的扩展、技能及受管下载进程遵守当前宿主出口，独立进程不受影响。 |
| [#202](https://github.com/Wifabric/AISC/issues/202) [T08 宿主网络选择与不支持时的拦截](owners/wangyuncepu/tickets/T08.md) | 08 | T03 | 8、10、11、12、16 | P04 | 向导与工作区预检都能区分三种选择，远程、旧端和未授权连接无法把宿主选择当成直连启动。 |
| [#203](https://github.com/Wifabric/AISC/issues/203) [T09 本机工作区认证通道与 TCP 首次送达](owners/wangyuncepu/tickets/T09.md) | 08 | T02、T08 | 8、9、13、14、16 | P05 | 一个明确选择宿主代理的本机工作区可在受控联验中通过真实通道发送 TCP 请求，未授权流量不会到达宿主出口。 |
| [#204](https://github.com/Wifabric/AISC/issues/204) [T10 验证 UDP、DNS 和 IPv6 的真实路径](owners/wangyuncepu/tickets/T10.md) | 08 | T09 | 9、13、14、16 | P05 | 同一工作区的 UDP、名称解析与 IPv6 按宿主策略转发，网络条件不具备时不会静默绕行。 |
| [#205](https://github.com/Wifabric/AISC/issues/205) [T11 身份隔离、轮换与撤销](owners/wangyuncepu/tickets/T11.md) | 08 | T09 | 12、14、15、19 | P05、P06 | 并行运行时只能访问自己的通道，切换网络、销毁或重建后旧身份立即失效。 |
| [#206](https://github.com/Wifabric/AISC/issues/206) [T12 断线保护和有限重连](owners/wangyuncepu/tickets/T12.md) | 08 | T11 | 15、16、17、19 | P06 | 异常中断时保留终端与必要控制，最多重连五次，耗尽后手动恢复，不重放原请求。 |
| [#207](https://github.com/Wifabric/AISC/issues/207) [T13 关联工作区关闭确认与重启恢复](owners/wangyuncepu/tickets/T13.md) | 07、08 | T04、T12 | 5、6、15、17、18 | P02、P06 | 有工作区使用宿主代理时显示影响范围，可取消或确认关闭。重启只给核实过的存量运行时重新授权。 |
| [#208](https://github.com/Wifabric/AISC/issues/208) [T14 贯通向导和常规启动的三种网络选择](owners/wangyuncepu/tickets/T14.md) | 08 | T10、T13 | 8、9、10、11、12、13、16、17、18 | P04、P05、P06 | 用户明确选择后，预检、启动、就绪状态和读回对应同一实际出口，两种入口行为一致。 |
| [#209](https://github.com/Wifabric/AISC/issues/209) [T15 三工作区并发请求的唯一投递](owners/wangyuncepu/tickets/T15.md) | 08 | T14 | 8、9、10、11、12、14、16 | P04 | 开发侧自动验证直连、容器代理、宿主代理同时存在时，每个合成请求只到达自己的目标。 |
| [#210](https://github.com/Wifabric/AISC/issues/210) [T16 仅 AISC 的四类出口联验](owners/wangyuncepu/tickets/T16.md) | 07、08 | T05、T06、T07、T14 | 7、8、9、10、13、16、19 | P03 | 在同一运行环境验证 Workbench 与关联工作区共用宿主选点，非关联工作区和独立宿主应用保留原有出口。 |

## 依赖和合入顺序

- T01 和 T02 无工单前置，分别验证 Windows 与 Linux。实际获取资源和分发须按[许可与隔离约束](INTAKE.md#前置许可约束07-核心资源)处理。主开发协调两端共用的版本与 Geo 清单，分别核验后统一采用目标版本。 核心开发验证按 [D-216](../../DECISION.md#d-216--隔离开发用核心来源) 执行。
- T03 只依赖 T01，必须在没有 Docker 的情况下可用。T04–T08 在 T03 后可独立验证。T05 需覆盖原更新下载的备用直连分支，T06 对照 WebView 与独立浏览器，T07 覆盖受管常驻与新进程。三条路径的失败归属分开。
- 08 先用 T03 的实际宿主状态在 T08 验证拒绝和旧值兼容。T09 再合入 T02 的实际容器，从受控入口核验 TCP。T10 和 T11 分别扩展流量类型和身份生命周期。T09–T13 只在隔离联验中贯通，未完成前不得对外声明支持或默认接入。
- T12 使用 T11 的撤销和换密钥能力恢复通道。T13 同时使用 T04 的退出和 T12 的重连，核对主动停止与存量实例。T14 在 T10 和 T13 完成后才贯通显式选择、完整能力声明和读回。不自动改变旧工作区。
- T15 依赖 T14 验证三工作区唯一送达。T16 需要 T05、T06、T07 三类 Workbench 请求及 T14 的工作区实际出口。两票可同场取证，分别判定，无互相阻塞。隔离未证实不推进默认接入。
- T01/T02 涉及版本与资源清单，T03/T04/T12/T13 涉及进程与退出，T05–T07 涉及请求策略，T08–T14 涉及网络选择、认证、协议能力和容器启动。相同文件或共享契约由主开发协调串行合入。修改供应商、发布版本或全局 TUN 不属于本批。

## 验收与跨批交接

1. [入口一和二](SPEC.md#testing-decisions--测试入口与成功标准)分别覆盖离线资源与生命周期、真实网络选择到受控接收方。各工单自行完成对应验证，T15 和 T16 只补跨对象证明。P04 按 [D-207 计数矩阵](INTAKE.md#代理-p04-接收方核验)执行，观测缺失不得作零。
2. 真实系统变更和故障注入只在另获授权的隔离环境执行。出站证据须能区分策略 DIRECT、主动关闭与异常绕行。提交、配置、工作区和观测条件相同且判据相同方可复用。未测、不可判定或失败保留原判，独立远程环境缺失不得用回环抵扣。 正常路径使用 [D-218 离线来宾](../../DECISION.md#d-218--正常路径开发联验环境)。按 [D-219](../../DECISION.md#d-219--宿主-docker-管理权限的信任边界) 关闭测试工作区的 Docker 管理接口挂载，单列开关兼容回归，隔离结论不涵盖受信任管理员。
3. 完整安装版及主开发手测集中到 Preview V07，批内不逐票装机。订阅热加载、完整面板、全局 TUN、诊断与长稳归 Batch 4，整版配套及迁移归 Batch 5。Batch 1 的 U-112 不随本批核销。
