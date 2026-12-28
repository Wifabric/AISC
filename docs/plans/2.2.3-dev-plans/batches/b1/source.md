# b1 集成验证

2026-12-25，Windows 原生，集成分支 2.2.3-wangyuncepu-integration，源码 `77c20a608c90c4981d27793744df96c4cdfbbe1d`。先提交计划和环境基线 3f0e5981，再按依赖在独立工作树执行 T01 至 T12，按共享文件串行集成。工作树已归档，逐项提交和测试边界见[交接表](HANDOFF.md)。

在仓库根目录执行 `pwsh -File scripts/agent-gates.ps1`，报告 397a7a5c9d44，391.44 秒，PASS。

| 入口 | 基线 | 集成结果 |
|---|---|---|
| Python | 2198 通过，76 跳过 | 2328 通过，76 跳过，49 警告 |
| Rust | 437 通过，2 忽略 | 441 通过，5 忽略，22 警告 |
| Vitest | 1104 通过 | 117 文件，1107 通过 |
| 类型、vendor 摘要、文档及计划 | 通过 | 通过，保留既有孤立翻译键警告 |

[Workbench CI](https://github.com/Wifabric/AISC/actions/runs/51803541096) 和[文档 CI](https://github.com/Wifabric/AISC/actions/runs/51803541092) 通过。跳过和忽略项未计为通过。

## 失败与复测

- Windows 工作区测试有延迟写入串扰，491ce4d9 修正，集成复测通过。
- [Linux 首测失败](https://github.com/Wifabric/AISC/actions/runs/51793264930)时，Rust 用例创建的 CLI 权限为 0644。fa9df931 将测试文件设为 0700，保留生产校验，后续 CI 通过。
- [审查修正](review.md)和[真实安装包复测](acceptance.md)单列。这里的通过只适用于开发侧入口，不能替代整版验收。

2026-12-26 · [Batch 1 验收整改、双线复核及未验边界](remediation.md)。原始结果保留。

2026-12-28 · [U-108、U-109 源码与集成验证](remediation.md#u-108-与-u-109-迁移验收整改) · 5480cdee 范围和全量门禁 PASS。U-110 预期失败单列，远端 Windows 流程未运行。
