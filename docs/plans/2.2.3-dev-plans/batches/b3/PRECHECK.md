# Batch 3 实施前检查

2027-01-02 · 2.2.3 · b3 plan · 07、08 · [D-214](../../DECISION.md#d-214--batch-3-工单及实施前检查) · [规格](SPEC.md) · [工单图](TICKETS.md) · [步骤记录](steps.txt)

## 范围与授权

主开发已确认两项单独豁免、纳入、开批、Matt 流程、测试分层、规格与共享契约、工单和依赖。核对 D-209 至 D-214 原话，范围与 b3 plan 07 08 一致。当前达到实施前检查节点。正式实施、快进推送、创建 PR、实机故障注入和发布均未在本次执行。Batch 1 按 U-112 保留原判。

## 已核验的事实

| 检查 | 结果 |
|---|---|
| 规格与工单 | [#194](https://github.com/Wifabric/AISC/issues/194) 开放，正文与确认版一致，仓内相对链接在 GitHub 显示为文字。#195–#210 按 T01–T16 顺序发布。逐张回读标题、正文、开放状态和 ready-for-agent 标签 |
| GitHub 关系 | 回读父规格原生子工单集合及每张子工单的 blocked_by 集合。16 张子工单与 20 条直接依赖精确匹配[本地逐单清单](TICKETS.md)，未修改父规格正文 |
| 流程与覆盖 | check-decision.py D-210 与 check-batch.sh --ready 通过。逐张核对前置、共享契约、生产入口、测试型验收和证据落点。拓扑排序无环，覆盖 19 个用户故事和代理 P01–P06 |
| 仓库 | check-configured.sh、check-boundaries.sh 均通过。Windows 主工作树仅一处，检查开始时干净。集成分支 2.2.3-wangyuncepu-integration，开检 HEAD 为 1d183d1c，setup-subagent-worktree.sh --check-only 匹配同一目标，差距 0/0 |
| 远端 | git ls-remote 核实 develop 为 67e10168，远端集成分支为 1605848f。两者均为开检 HEAD 的祖先，相对 develop 仅计划文档有差异。开检时集成分支领先远端 3 个本地提交。本次记录提交后，以实际 HEAD 及远端重新核对。未发现对应的开放 PR |
| Windows 工具链 | 已加载 agent-env。Python 3.12.7，pytest 9.2.0，aisc 从当前工作树 src 加载。Node 22.24.0、npm 11.14.1，Vitest 入口可用。Rust 与 Cargo 1.100.1，Windows x64 MSVC 最小程序编译、链接和运行通过 |
| 容器和资源 | Docker 客户端与服务端 29.10.1，Linux amd64 引擎可达，super-claude:latest 本地镜像标识 ef2baa4dbfbf。vendor-verify.sh 核验 616 项，缺失、摘要不符、格式错误各 0 |

## 执行边界与首次派工

- 无前置工单为 [T01 / #195](https://github.com/Wifabric/AISC/issues/195) 与 [T02 / #196](https://github.com/Wifabric/AISC/issues/196)。可以分别核对 Windows 与 Linux 制品。共用版本、Geo 数据与摘要清单由主开发协调串行合入。当前清单仍为 mihomo v1.19.33，已有摘要不能证明目标 v1.19.36 三平台资源、分发许可、离线运行或旧容器兼容。
- 任务 08 依赖 07 的实际宿主状态。D-213 的 host_proxy 与 hostProxyForwarding 只在实现完整后开放。网络选择、运行时、退出路径的共享写入见[依赖说明](TICKETS.md#依赖和合入顺序)。
- 建议按 S4 路径 B 执行整个主开发切片。正式开始时以当时已核验的干净集成提交为基点，每张工单使用独立工作树，依赖工单在前置合入并成功推送后派发。D-199 的推送授权仅覆盖 Batch 2。
- 此处只核验开发前置。尚未执行产品实现、三平台运行测试、隔离来宾操作、独立远程实测或故障注入。开发侧实测按 D-212 留证，完整安装版和主开发手测集中到 [Preview V07](../../HANDTEST.md#batch-3-宿主代理与通道手测草案)。
