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

## 2026-12-31 U-115 本地集成 Linux 复验

本地集成分支 `2.2.3-wangyuncepu-integration` 提交 `6c11e5dc52c47fad97dd8d0c19d382ca42ecb89c`（含 U-115 `PaneTree.vue` 一行 key 修复及文档，合入时 T16 既有历史 FAIL 段落保留）。独立 worktree `u115` 运行，起止 Git 工作树干净，验证未再改动产品源码。上文历史 Windows FAIL、T07 `continuity.json` FAIL 及首轮未取得的 `18+4` 记录均保留，本节只记 2026-12-31 Linux 实测。

Linux 非 scoped 全量门禁执行 `bash scripts/local-gates.sh`，完整日志存 `/tmp/opencode/u115-integration-gates.log`（1,834 行，SHA-256 `3e639feee47ebd7fcf75cfbcfffd73f78fd1a913c9c8fb2a8d6c3083fa026d24`），日志末尾为 `LOCAL GATES: PASS`：

| 阶段 | 本次 Linux 结果 |
|---|---|
| Python 全测（排除 integration） | 2,679 通过，147 跳过，316 子测试通过，54 warnings，81.22 s（无 failed 报告） |
| Rust `cargo test --lib` | 426 通过，0 失败，5 忽略，0.72 s |
| Vitest | 118 文件通过、2 跳过（共 120）；1,154 通过、4 跳过（共 1,158），22.00 s |
| 类型、vendor、计划一致性 | `vue-tsc --noEmit` 无报错进入后续步骤；vendor 616 项校验通过、0 缺失/不匹配；`check-plan-consistency` 输出 `OK`（当时 891 Markdown、2,925 链接、637 fragments）；日志末行 `LOCAL GATES: PASS` |

门禁保留既有 jsdom Canvas `getContext()` 提示与 i18n 孤儿 key 非阻断黄字提示，以及 Python CLI sidecar 重建提醒。Linux Python/Rust 通过数与第 39–40 行 Windows 数字不同（跳过和平台门控测试差异），不跨平台互相替代。

同一提交另跑 T16 原始两个入口（`workbench/` 下未加专项 flag，产品源码零替换）：`node src/features/terminal/__tests__/resumeView.mjs` 退出码 0，输出 `New PTY first output visible, split peer intact`；`node src/features/terminal/__tests__/nativeContinuity.mjs` 退出码 0，输出 `native continuity PASS`。程序解析日志确认实收 `arrivals` 为 **18 + 4**（主工作区第 6 位含 `codex a 22`），Bash 计数 `Bash 1 to 494` 且首尾同 SID/PID，`codex` 与 `claude` 均 `exit 0` 自动关页。两份完整日志分别为 `/tmp/opencode/u115-integrated-resume.log`（SHA-256 `911a570bc150cc85d73b2f3784d8561c85c9727e04f0dc93b30c6a606d501053`）和 `/tmp/opencode/u115-integrated-native.log`（SHA-256 `edb5e21050f4ccfabf448f540d35bae9da82bb52dd80176b0940883417d18f33`），隔离及环境替代细节见 [T16 证据](evidence/T16/README.md) 同名日期复核段。

环境限制：本段为 Linux 无头 Chromium 加 mock Tauri IPC 与断网一次性合成容器结果；浏览器用缓存 `1255` 替代 `1259`，临时 bundle 取自本地不同镜像 ID 的同版本二进制（用后已删），全量门禁日志在文档追加前生成。未跑 `--isolation`、`--exchange-keys` 与发布前完整矩阵；未覆盖 Windows、WebView2、安装版和真实 Tauri IPC；未跑远端 CI。本节不构成主开发正式签收、安装版验收或发布通过结论。

## 2027-01-02 Windows 集成验证

从 `2f61a7cf` 快进至 `e2eafc46fa6678f56ad10977f80c39747aa744b5`，与 U-115 修复提交 `6c11e5dc` 相比只有文档差异。检查起止工作树均干净。PowerShell 在仓库根执行以下命令，Python 导入指向本树 `src/aisc/__init__.py`，命令均退出 0。

```powershell
. ./scripts/agent-env.ps1
python -c "import aisc; print(aisc.__file__)"
python -m aisc --help
$env:VITEST_MAX_WORKERS = "3"
pwsh -NoProfile -File scripts/agent-gates.ps1
```

非 scoped 全量门禁 `835f65bfb42e` PASS，北京时间 13:08:14 至 13:18:26，612.31 秒。Windows x64，Python 3.12.7、Node 22.24.0、Cargo 1.100.1、Docker 29.10.1。

| 检查 | 结果 |
|---|---|
| Python | 2,752 项及 310 个子测试通过，76 跳过，2 预期失败，52 条警告 |
| Rust | 448 通过，6 忽略，22 条警告 |
| Vitest | 118 个文件共 1,154 项通过，2 个文件共 4 项跳过 |
| 类型、依赖与文档 | vue-tsc 通过，依赖 616/616，892 份 Markdown、2,987 个本地链接、678 个片段通过。保留已有 i18n 孤立键与 jsdom Canvas 提示 |

本地 `.tools/gates/835f65bfb42e/gate.log` SHA-256 为 `add02b9fd5c902c5f9b8921002712e154698b2f985b88d6e6d0f8a8fcf6224c9`。门禁与 [T16 单独实跑的四组入口](evidence/T16/README.md#2027-01-02-windows-复验)输入摘要均为 `78d5d3f5bcfe9e24df398378a9eda803f0f6272428fce597e0ccd94d4d694dae`。同一提交的 [Workbench CI](https://github.com/Wifabric/AISC/actions/runs/52935306217) 三项和 [Documentation](https://github.com/Wifabric/AISC/actions/runs/52935306215) 一项均成功。此记录对应补写文档前的源码，完整安装版和发布前完整矩阵未执行。

## 2027-01-02 · B2-R1 增量验证

[修复前后的完整命令对照与门禁](evidence/B2-R1/README.md)已验证新增用例失败会传递至命令退出码。
