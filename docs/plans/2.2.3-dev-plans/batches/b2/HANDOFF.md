# Batch 2 · wangyuncepu 实施交接（已正式签收，已合入 develop）

2026-12-28 · [规格 #176](https://github.com/Wifabric/AISC/issues/176) · [工单图](TICKETS.md) · [集成 PR #175](https://github.com/Wifabric/AISC/pull/175)

集成分支 2.2.3-wangyuncepu-integration。开发基点和双线审查起点均为 d9baf1ce。16 张工单集成到 336f9f96，修复前 Windows 验证提交 7c99d587，Windows 全量门禁 771f1c8b52fe。完整安装版及主开发手测按 D-190 归 Preview。**Batch 2 已按 [D-205](../../DECISION.md#d-205--batch-2-正式签收) 由用户／验收负责人正式签收（非 wangyuncepu 本人签字或 GitHub 审批），[PR #175 已合入 develop](merge.md)。** U-115 按 [D-204](../../DECISION.md#d-204--u-115-修复裁定与-linux-复验) 局部修复后，2026-12-31 本地已快进 6c11e5dc，Linux 全量门禁 PASS，T16 两原入口集成复验 PASS（18+4），U-115 本地技术阻断解除，见 [source.md](source.md) 与 [T16 README](evidence/T16/README.md)；远端 a1be4869 的 [Workbench CI](https://github.com/Wifabric/AISC/actions/runs/52930195870) 与 [Documentation](https://github.com/Wifabric/AISC/actions/runs/52930195855) 经 gh 核对 4 jobs 全部 success。T07 完整矩阵未跑，Preview 与发布前矩阵边界不变。历史 T16 与 T07 continuity-timeout FAIL 保留，Batch 1 延期未签收不变。Batch 3 仅开批准备、未开批。

2027-01-02 · [逐项验收](acceptance.md)。修复提交 `6c11e5dc`，Windows 验证提交 `e2eafc46`，全量门禁 `835f65bfb42e` 通过。两个 T16 原入口、身份交换和暂停隔离对照均通过。随后合入 8ee13135，合并后 9 个作业全部通过。 复盘后 [B2-R1 整改](merge.md#b2-r1-整改合入)单独合入 67e10168，合并后 6 个作业全部通过。

| 工单及证据 | 主实现 | 范围门禁 | 开发侧实测和边界 |
|---|---|---|---|
| [T01](evidence/T01/README.md) | d95a8907 | fbe48fc2f786 | 修正默认官方项第一次确认未清标记。双语 8 组临时标记及同名第三方对照，未操作真实登录。 |
| [T02](evidence/T02/README.md) | 6151da78 | f703d8044941 | 两引擎各自直连及路由，16 个隔离真实回合。含 U-114 主题桥接兼容，开发态使用 IPC 测试桥。 |
| [T03](evidence/T03/README.md) | a189d080 | 7b3a8d048ac9 | 按 D-203 校正认证副本，歧义行阻断。重启前后 8 个真实回合无错投，合并 T04 后复算 616 项。 |
| [T04](evidence/T04/README.md) | 41b0fd27 | 6f39e270be7e | 双标签热切、直连失败和按序回退，22 回合、26 次主请求。官方重试保留。原生状态栏可能缓存旧模型，跨供应商续接首测失败另见 T05、T06。 |
| [T05](evidence/T05/README.md) | 9f320451 | ded28f863d3c | 两引擎 A → 官方 → B 原 ID 继续，每轮各一次。无法确认旧 ID 可恢复时在关闭原标签前阻止。替代 Tauri 传输和确认框，保留真实引擎。 |
| [T06](evidence/T06/README.md) | 2278db1a、7423c878 | 09d945856682、68c44f223dbf | 旧对话保持，取消无外发。一次主请求带最终摘录，辅助请求无摘录。custom 仅在本运行时可证实原供应商时恢复。T04 追加首测异常未能归因。 |
| [T07](evidence/T07/README.md) | 51825624 | fe5501eaf2bc | 两轮真实快速 12/12 与四类负对照。完整模式含 16 组和专项，T16 单验旧 FAIL / continuity-timeout 保留；修复后[同一输出复算](evidence/T16/windows/t07-continuity.json) 18+4 通过。T07 完整矩阵未跑。 |
| [T08](evidence/T08/README.md) | f1d99257 | 383476c9f65f | 真实 CLI 验证 Claude 首问、分页、改名与分支。修正首行侧分支误归父会话。 |
| [T09](evidence/T09/README.md) | b04437a7 | 10bf9e1fa807 | Codex 真实输入与图片、技能顺序，v2.2.2 旧端只读对照。旧式 user_message 为合成样本。 |
| [T10](evidence/T10/README.md) | 2e237f02 | 0fad370c8821 | 完整标题、脱敏复制与嵌套技能。双语 Chromium 三种宽度共 12 组，展开 P95 最高 34.9 ms，剪贴板仅验参数。 |
| [T11](evidence/T11/README.md) | aefe86c5 | 138fd60a9464 | 双端各 4,051 条跨页回拼、27.2 万字首问及文件变更。500 MB 只验多行样本，缓存显示和强制刷新分列。 |
| [T12](evidence/T12/README.md) | c6620eb5 | d2cb3c8f2c65 | 双引擎同向和双向 Markdown 两轮往返，104 MB 样本各 410 页。导入副本隔离，旧标记和整文件输入限制见证据。 |
| [T13](evidence/T13/README.md) | ab2eb14c | 4a63f0408a25 | 独立滚动探针覆盖双渲染五阶段与六组负对照。无头 Chromium 无法证明硬件 GPU。 |
| [T14](evidence/T14/README.md) | af9a0954 | eb32f416f593 | DOM 6 组、WebGL 7 组恢复及两轮 Linux PTY。首轮门禁中 3 个登录用例超时，保留判据并发降至 3 后通过。 |
| [T15](evidence/T15/README.md) | c501cf27 | 194317539228 | 双端 F08–F12，Linux PTY 逐行核对 4 万行中文及 0、7、130。保留末屏覆盖重连后非零退出，普通退出规则未改。 |
| [T16](evidence/T16/README.md) | df5237f2 | 1aa70739464f | 旧业务 FAIL（原位重连遗漏新首屏）保留。按 D-204 修复后 6c11e5dc 集成复验两原入口 PASS（18+4），[Windows 复验](evidence/T16/README.md#2027-01-02-windows-复验)同样通过，U-115 阻断解除；Batch 2 已按 D-205 由用户／验收负责人正式签收，已合入。 |

## 交叉核验

[复盘整改 B2-R1](evidence/B2-R1/README.md) 单独交接。原 PR #175 合入后只补测试接线及相应记录，未调整产品行为。

- [T03 与 T15 的 CI 复验](evidence/CI/README.md) · 10cbae04 的 [Linux 与 Chromium 首测失败](https://github.com/Wifabric/AISC/actions/runs/52294202699)。18c02cee 补齐 MCP 测试库，退场动画期间按标签身份选择目标，保留产品行为及原时限。[891f8398 复验](https://github.com/Wifabric/AISC/actions/runs/52297067426) 三项通过。
- 共享协议继续使用 4。按 D-200 核验 providerIsolation、providerSwitch、conversationInput 和 conversationPaging，保留旧字段。T02 兼容 U-114 主题调用。T03 按 D-203 修正可证实归属的派生副本。
- [双线审查](review.md) · [最终源码验证](source.md) · [Preview 计划](../../HANDTEST.md) · [延期清单](../../BLOCKED.md)。本批未操作验收虚拟机，未发布、打标签或构建安装包。

- 审查修正分别为 ddba6380、21231960 和 35d860af。见[三轮修正证据](evidence/review/README.md)。实施工作树和临时缓存均按 D-201 处理，分支保留。
