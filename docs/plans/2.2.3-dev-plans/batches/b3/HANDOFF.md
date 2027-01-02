# Batch 3 · 开发交接草稿

[AISC 2.2.3 规格 #194](https://github.com/Wifabric/AISC/issues/194) · [16 张工单及依赖](TICKETS.md) · [草稿 PR #211](https://github.com/Wifabric/AISC/pull/211) · [逐轮源码证据](source.md) · [双线审查](review.md) · [离线联验](guest.md)

**阶段 2，尚未签收。** 目标分支 `develop`，开批基线 `67e10168`，实施及审查基点 `e89ef061`，集成分支 `2.2.3-wangyuncepu-integration`。第一轮 16 张工单集成至 `2d5d31fb`，首审快照 `f468860f`。整改代码 `47622046`，最终验证快照 `24f08bfc`。本地全量和远端 CI 通过，[规格复审](review.md)仍有三项未关闭。仅进行快进推送并维护草稿，不合入、不打标签、不发布。工单按 PR 的关联关系保留开启。

## 开发验证和限制

| 工单 | 已有证据与待验事项 |
|---|---|
| [T01](evidence/T01/README.md) | 核对 Windows 核心、清单、版本和损坏提示。资源分发待 U-118 |
| [T02](evidence/T02/README.md) | Linux amd64、arm64 离线核验。arm64 为跨架构执行。保留旧镜像差异 |
| [T03](evidence/T03/README.md) | 后台受控启用、健康与归属。无 Docker 独立 Windows 首启待验 |
| [T04](evidence/T04/README.md) | 偏好保存、退出分流及管理器重建。多窗口、系统托盘与整进程重启待实测 |
| [T05](evidence/T05/README.md) | 更新、订阅的受控出站、关闭及异常，T16 同场对照。未用真实订阅 |
| [T06](evidence/T06/README.md) | Rust 获取与独立 Edge 出口有实收。实际 WebView2 内嵌资源仍需核验 |
| [T07](evidence/T07/README.md) | 受管技能和 MCP 的分段及 T16 常驻 CLI、子进程实测。U-120 九项已纳入本批，待整改和复验 |
| [T08](evidence/T08/README.md) | 网络选择、旧端和远程拒绝。向导与常规入口另有浏览器回归，独立远程未测 |
| [T09](evidence/T09/README.md) | 实际 TCP 首次投递、工作区通道和释放。仅本机受控环境 |
| [T10](evidence/T10/README.md) | 实际 UDP、DNS 和 IPv6 透传。仅使用合成目标 |
| [T11](evidence/T11/README.md) | 9 次正向和 7 次拒绝，含跨入口、撤销与轮换。Docker 管理员不属于隔离对象 |
| [T12](evidence/T12/README.md) | 认证失败五次停止、手动恢复、端口冲突和核心异常停止。仅证明容器与 Shell 连续性 |
| [T13](evidence/T13/README.md) | 影响确认、原容器续接、禁用状态。管理器重建未代替桌面整进程重启 |
| [T14](evidence/T14/README.md) | D-223 私有通道与真实本机 CLI，D-224 本机控制复验见[整改证据](evidence/review/README.md)。用户真实入口仍需 U-121 |
| [T15](evidence/T15/README.md) | 三工作区并发投递与控制隔离，三端校准后单位矩阵。直连零节点查询 |
| [T16](evidence/T16/README.md) | 同场四类出口、策略 DIRECT、关闭和测试核心异常停止，受控接收计数与网络快照。保留所有首测失败 |

完整安装版、主开发手测集中到 [Preview V07](../../HANDTEST.md#batch-3-宿主代理与通道手测草案)。用户选点、订阅热加载、全局 TUN 和长稳归 Batch 4，整版配套与迁移归 Batch 5。安装版联验前须重建 CLI sidecar，旧宿主转发开发容器需重建。Batch 1 的 U-112 延期未签收不变。

## 当前阻断与接续

运行 `check-batch.sh docs/plans/2.2.3-dev-plans/batches/b3/steps.txt b3 plan`，校验按预期停在 `code-review`。未写入 HANDOFF 签收、验收、合入或复盘通过记录。

- **U-120 / S5** 根据[受管下载的实测边界](evidence/T07/README.md)，插件搜索、安装、更新、更新检查及模块步骤等仍被阻断。[D-225](../../DECISION.md#d-225--u-120-九项受管扩展整改范围) 已确认九项均纳入本批。[D-226](../../DECISION.md#d-226--插件安装与受控下载) 已定原生安装、一次性环境与失败恢复原则。下一步讨论镜像复用、启动性能、专用下载通道、资源交付和凭据隔离。无法安全实现的逐项另裁，S5 未关闭。
- **U-121 / S6、S7** 当前普通应用未配置用户上游时保持阻断，受控开发联验不能证明普通应用端到端可启用。真实开发应用的隔离装配、WebView2、多窗口、系统托盘及中断后的可见标签待裁定。宿主只有已包含 Docker 的 Clean 检查点，无 Docker Windows 首启未验，没有另建或卸载。
- **U-118** 核心和 Geo 资源交付许可、清单及源码交付要求仍未放行。开发二进制未进入正式候选。真实独立远端未提供，不用回环替代。

## 工作树与权限

17 个登记工作树（16 个工单及 1 个审查整改）归档退役，保留分支和本地回归材料。T07 两份开发快照改为移入专用归档。自动审批以策略阻止递归删除 T16 工作树外的编译副本，保留该副本。离线联验不改变宿主网络或 Docker 引擎配置，b3-proxy-001 保留运行与离线状态。PR 保留 #194 和 #195 至 #210 共 17 条关闭关联。尚未申请 Ready、批准合并或正式签收。不执行验收放行、合入或复盘。裁定和整改后以新源码为准复验。
