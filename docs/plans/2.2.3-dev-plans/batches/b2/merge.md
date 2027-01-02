# Batch 2 合入核验

[PR #175](https://github.com/Wifabric/AISC/pull/175) 于 2027-01-02 13:29:49（UTC+8）合入 `develop`。GitHub 返回 closed、merged。按[签收范围](acceptance.md)和[交接记录](HANDOFF.md)核对，合并提交与已验收分支的文件树完全一致。

| 对象 | Git 标识 |
|---|---|
| 合并提交 | [8ee1313529bc4272c4e8c5431fb8da26f38049e6](https://github.com/Wifabric/AISC/commit/8ee1313529bc4272c4e8c5431fb8da26f38049e6) |
| 第一父提交，合并前 develop | `6dc9282f40f3a16d051baa2237cf9404607e3442` |
| 第二父提交，2.2.3-wangyuncepu-integration | `d23bbd001cb047b07f0b0f7335f127fee5492927` |
| 合并提交和第二父提交的 tree | `cbfaeb7df1cd327eded3770c8943f90672ef59c8` |

`git fetch --no-tags origin develop` 后核对远端引用和父提交，`git diff --exit-code d23bbd00 8ee13135` 返回 0。Batch 2 审查基点是 `d9baf1ce`。PR 同时含 Batch 1 的代码，D-189、U-112 延期和未签收状态保留。

## develop 合并后 CI

按完整合并 SHA 和 push 事件查询 GitHub Actions，逐个核对工作流及其作业。下表只计合并后的运行。

| 工作流 | 实际作业 | 结论 |
|---|---|---|
| [Workbench CI](https://github.com/Wifabric/AISC/actions/runs/53254376367) | CLI、Rust、前端（含 Chromium 终端协议） | 3/3 成功 |
| [Bundle Linux/macOS](https://github.com/Wifabric/AISC/actions/runs/53254376372) | Ubuntu x64 deb、macOS arm64 dmg | 2/2 成功 |
| [CLI sidecar build](https://github.com/Wifabric/AISC/actions/runs/53254376368) | Linux x64、macOS arm64、Windows x64 | 3/3 成功 |
| [Documentation](https://github.com/Wifabric/AISC/actions/runs/53254376305) | 文档 | 1/1 成功 |

核验结果为 PASS，4 条工作流、9 个作业全部成功。未触发 Windows NSIS 安装包或发布任务。完整安装版和主开发手测仍归 Preview，T07 完整矩阵归发布前。合入后按 [S5 复盘](retro.md)逐项裁定，结果以[批次步骤](steps.txt)为准。

## B2-R1 整改合入

[PR #193](https://github.com/Wifabric/AISC/pull/193) 承载 [B2-R1 测试整改](evidence/B2-R1/README.md)和复盘记录。提交 `40747f795fee4a29d5aacfc1b77abd5833522fb3` 相比集成全量门禁提交 `275a865b` 仅补文档，文档范围门禁 `392c3d5519b5` 通过。

1. PR 的 [Workbench CI](https://github.com/Wifabric/AISC/actions/runs/53260637258) 3 项及 [Documentation](https://github.com/Wifabric/AISC/actions/runs/53260637273) 1 项全部成功。[前端日志](https://github.com/Wifabric/AISC/actions/runs/53260637258/job/164938619389)实见三段命令和新首屏通过标记。合入前核对 head、base、可合并状态、审查及讨论，未见阻断。按[授权](../../DECISION.md#d-208--b2-r3-步骤记录与复验移交)限定预期 head 合入 develop。
2. 2027-01-02（UTC+8）[合并提交 67e10168](https://github.com/Wifabric/AISC/commit/67e10168f290e325df7789b161a84b19abe171ed) 的两个父提交依次为 `8ee13135`、`40747f79`。GitHub 回读 merged，Git 核对合并树 `7de80bef7723aabf39dafd90cb90a6835a8e8de9` 与 PR head 一致，`git diff --exit-code 40747f79 67e10168` 返回 0。
3. 针对 `67e10168` 的 push 事件复核 [Workbench CI](https://github.com/Wifabric/AISC/actions/runs/53261099671) 3 项、[Documentation](https://github.com/Wifabric/AISC/actions/runs/53261099668) 1 项和 [Linux/macOS 打包](https://github.com/Wifabric/AISC/actions/runs/53261099676) 2 项，全部成功。[合并后前端日志](https://github.com/Wifabric/AISC/actions/runs/53261099671/job/164940080086)再次确认执行了 `resumeView.mjs` 并输出 `New PTY first output visible, split peer intact`。本次变更未命中独立 CLI sidecar 工作流的触发路径，不计入结果。

工单工作树已归档退役，保留分支。合并后结批记录按仓库规则写回集成分支。未构建 Windows 安装候选，未发布或开启下一批。
