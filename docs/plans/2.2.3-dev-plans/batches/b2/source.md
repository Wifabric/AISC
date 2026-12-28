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
