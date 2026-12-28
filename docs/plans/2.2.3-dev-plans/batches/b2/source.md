# Batch 2 · 源码与复验记录

## 首次集成

2026-12-28 · Windows 原生工作树 `E:\projects\projects\AISC`，集成分支 `2.2.3-wangyuncepu-integration`，源码 `336f9f96ca125a9eee483a8e0a9fffe2806c94bf`。起止分支、HEAD、输入摘要相同，Git 工作树干净。独立实施树的输入、首测、复测与未覆盖项按 [16 张工单](TICKETS.md) 各自归档。首轮 Windows 全量结果只对应该次源码。

```powershell
. ./scripts/agent-env.ps1
$env:VITEST_MAX_WORKERS = '3'
pwsh -NoProfile -File scripts/agent-gates.ps1
```

期望所有默认阶段成功。门禁 `7b8a9fb4d44e` 返回 0，用时 506.36 秒，日志摘要核实通过，本机路径 `.tools/gates/7b8a9fb4d44e/`。限制本机前端并发度，保留既有超时及断言。

| 阶段 | 结果 |
|---|---|
| Python | 2,717 通过，298 子项通过，76 跳过，2 预期失败 |
| Rust | 448 通过，5 忽略 |
| Vitest | 1,149 通过，4 跳过 |
| 其他 | 类型、616 项容器校验、文档和计划检查通过 |

[文档](https://github.com/Wifabric/AISC/actions/runs/52307713923)和 [Workbench CI](https://github.com/Wifabric/AISC/actions/runs/52307713962) 在同提交通过。保留 [10cbae04 失败及复验](evidence/CI/README.md)。[fd5c51d8 前端首测](https://github.com/Wifabric/AISC/actions/runs/52305503728)出现两项字典引用检查超时、Claude 测试超时和 Codex 复制值为空。后续通过不改变当次判定。

## 独立行为证据

[统一入口](evidence/T07/README.md) 真实快速层两轮各 12/12。完整 16 组及全部专项按 D-43 留发布前。[T16 联验](evidence/T16/README.md) 使用隔离测试上游及断网容器，[原始连续性判定](evidence/T07/continuity.json) 为 FAIL。U-115 的临时诊断不计作产品通过。默认全量门禁不包含此项真实联验。

[初次双线审查](review.md) 要求修正。完整安装版、外部 SSH 和主开发手测未在本次执行。

## 审查修正后复验

- `547ae076` · Windows 全量 `2be328703994` 和 [Workbench CI](https://github.com/Wifabric/AISC/actions/runs/52315660372) 通过，断网快速 12/12。初次复核发现 S07、S09、S11、S14 仍有边界问题，保留原判。
- `4d883afa` · Windows 全量 `f2818059360f` 通过。[远端 Rust 系统依赖安装](https://github.com/Wifabric/AISC/actions/runs/52319288633/job/161809571633) 超时。Windows 实跑 `python scripts/provider-regression.py` 快速 12/12，16 次主请求和 24 次辅助均为 B、状态 200，官方实收为零，独立对照证明故障生效。4 个一次性容器皆为无网络、7 个只读挂载。脱敏报告在本地 `.tools/provider-regression/review-4d883afa-a4ca39ed/report.json`，SHA-256 为 `0ce0b4d70623efd8d35c4f9dcf9d138416f992270d0d311eb4da14fc197fe113`。
- 同一提交按 [T16 入口](evidence/T16/README.md) 用原始源码实跑两个场景，未引入临时变换。分屏对照右侧继续显示 PEER-B，左侧等待 NEW-A 1,500 ms 超时。真实联验两引擎中断后重连，能见退出码 7，等不到末行 FIXTURE EXIT，30 秒超时。两项均退出 1，未取得 18+4 完整实收。两工作区交换对照检出 4 项错配，暂停期间 PTY 与上游增量均为零，恢复后 8+4 次正确。原件位于本地 `.tools/provider-regression/t16-4d883afa-a4ca39ed/`，continuity.json 的 SHA-256 为 `1beb7a9ef5a60911747a55dff4a05f072e8c87e880730e80615408c04a461025`。
- `7c99d5873fe6a536b410cbf777745c2809aae478` · 相对上一提交只改变历史解析、测试与证据。快速与 T16 沿用上项实测，已复核原件摘要。不将其写成新运行。按本页相同 Windows 命令运行最终全量 `771f1c8b52fe`，519.41 秒，退出 0，起止工作树干净。输入摘要 `b148af2f503649ccb5b9f37ceec8ceacf9bca1ff8fa5612fd063b40aee7a96b2`，日志 SHA-256 为 `d0f31ccca13b89853ec0d2d1eef7fc133047616f7ce7572c239ecfb4a333c049`。[Workbench CI](https://github.com/Wifabric/AISC/actions/runs/52321316256) 和 [Documentation](https://github.com/Wifabric/AISC/actions/runs/52321316277) 均通过。

| 阶段 | 最终结果 |
|---|---|
| Python | 2,752 项、310 个子测试通过，76 跳过，2 预期失败 |
| Rust | 448 通过，6 忽略。真实取消测试另验 |
| Vitest | 1,154 通过，4 跳过 |
| 其他 | 类型、616 项校验及计划检查通过，保留已有 i18n 和 jsdom 提示 |

历史入口用实际协议 4 进程分别运行 4,000、3,999、4,000 条间隔的输入，每轮 90 个请求。352,890 字节的单窗样本原始 41 页、跨引擎导入 42 页，各 4,002 条，末技能唯一关联首问，导出摘要一致。默认临时长路径导致 38 项夹具创建失败，独立短路径复验历史 140 项通过。摘要记录 `.tools/history-7c99d587/compact.json`。100 MiB 普通 UUID 文件冷读 P95 为 64.57 ms，特殊长跨度样本单独留证。详见[三轮审查修正及复验](evidence/review/README.md)。

全部 16 个工单工作树和 2 个整改工作树已合入，按 D-201 归档并退役。复核 3,783 份额外文件和 215 份工具证据的清单及摘要。Git 保留分支，仅剩主工作树。当前不进入验收签收、基线合并或发布。
