# Batch 1 · wangyuncepu 切片交接记录

2026-12-25 · 目标 Workbench 2.2.3 / CLI 0.4.0 · [父规格 #162](https://github.com/Wifabric/AISC/issues/162) · [集成 PR #175](https://github.com/Wifabric/AISC/pull/175)

基线 develop@6dc9282f，计划与流程基线 3f0e5981。集成分支 2.2.3-wangyuncepu-integration。源码 head 77c20a60。源码及其验证见[集成验证](source.md)。下表记录已合入集成分支的实现，未合入 develop。安装候选结果以[验收记录](acceptance.md)为准。

| 工单 | 主实现提交 | 开发侧验证与待验边界 |
|---|---|---|
| [T01](evidence/T01/README.md) | 6347b08c | 断网容器、真实 serve 并发、显式输入和 PTY，7 个 ID 各响应一次。独立 session 退出时 Windows ReadFile(109) 在基线也能复现，另行跟踪 |
| [T02](evidence/T02/README.md) | aa4ce61a | 协议 4、目标能力与错误语义。补测本机 OpenSSH 回环，未连外部真实主机 |
| [T03](evidence/T03/README.md) | 0b69261f、fa9df931 | 来源优先级、真实 CLI、资源损坏及保存后重启。完整安装版切换与独立安装共存待验 |
| [T04](evidence/T04/README.md) | 2a8b0fbd、822de2b7 | 编译模板，独立入口非交互拒绝码 50。旧入口及非自有文件保护另补回归 |
| [T05](evidence/T05/README.md) | b265d5df、13738034 | 选项与取消、联接点、项目保护及确认期间目录变化。临时数据测试 |
| [T06](evidence/T06/README.md) | 7050f01e | 三开关八组合、资源归属与确认用替身验证，真实 Docker 清理需独立 Windows 虚拟机 |
| [T07](evidence/T07/README.md) | f8ee785a、491ce4d9、a7d5ec48 | 历史迁移与恢复，修复测试延迟写入串扰。旧自定义根无指针或环境变量时须首次手选 |
| [T08](evidence/T08/README.md) | 330e80d6 | NSIS 八种模拟路径，覆盖旧版识别、保留和残留检查 |
| [T09](evidence/T09/README.md) | 4aa7fcaa、822de2b7 | 事务故障、镜像失败提示、并发新增文件。备份位置无法写入时仍可能无法落盘诊断，须报告失败 |
| [T10](evidence/T10/README.md) | 4e8f48f9 | 无标签构建、摘要及发布隔离。首个真实内部产物已独立下载校验 |
| [T11](evidence/T11/README.md) | b7314754 | 归档 2.2.2 索引结论保留，旧原始报告缺失，以脱敏样本补测 |
| [T12](evidence/T12/README.md) | 430b3f7f | 同包迁移流程与七份报告回放，真实候选单列 |

## 共享改动与交接边界

CLI 能力、随包资源清单、安装器事务、数据根、报告结构按 [D-101 至 D-113](../../DECISION.md) 协调。共享文件串行合入。未调整版本事实源、未推标签、未发布产品。原始失败和复测分开记录。[双线审查](review.md)列出修正与复验。产品验收、主开发合入及复盘仍需分别完成。

自审结论为源码门禁通过，已处理审查发现，当前无未解决的共享文件冲突。U-94、U-95 见[待处理项](../../BLOCKED.md)。本次只交接实现与证据，人工签收待完成。

2026-12-26 · [Batch 1 验收整改、双线复核及未验边界](remediation.md)。原始结果保留。
