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
