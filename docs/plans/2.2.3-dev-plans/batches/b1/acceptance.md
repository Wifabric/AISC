# b1 内部候选验收记录

2026-12-25 · GitHub 托管的隔离 Windows 运行器，均为手动无标签构建，发布任务跳过。以下运行均为 attempt 1。不同包分别记账。

| 构建 | 提交 | 首测结果 | 处理 |
|---|---|---|---|
| [2.2.2 构建验证](https://github.com/Wifabric/AISC/actions/runs/51795152379) | 0928cc03 | 下载复算通过 | 只验证 T10 构建路径 |
| [internal.535](https://github.com/Wifabric/AISC/actions/runs/51797693841) | 413c6555 | build 失败，runner already in use，其余 8 项未运行 | 构建探测和安装维护会写默认日志，55e8614e 隔离探测并修正维护行为 |
| [internal.536](https://github.com/Wifabric/AISC/actions/runs/51799722184) | 55e8614e | 前四项通过，confirm_uninstall 在 worker 超时，后四项未运行 | [最小复现](evidence/T12/ci1.md)发现注册表枚举后的错误标记残留会误入旧版分支。原远端日志不足以确认唯一原因。d181f5b4 修正状态、语言识别和诊断 |
| [internal.537](https://github.com/Wifabric/AISC/actions/runs/51803536345) | 77c20a60 | 9/9 首测通过，无人工干预 | 仅确认同包 CI 迁移路径 |

## 安装包 SHA256

- 构建验证 `52310c144853e7a69328437b5e0e9f61548501d8d6b2856c855a2ff5477a3f20`
- .535 `467a0830704286640f38b820854546942f27b07123591631ba6e828532118e3d`
- .536 `64ab69ff10ada59ccde3fb706101863995ac315dde08346a3a80819ffa0e09a6`
- .537 `aba2593b085b86203f088a051b83fb2c1ffd902e4bc3667a6893e20319bf495d`

## 同包边界

提交 `77c20a608c90c4981d27793744df96c4cdfbbe1d`，Workbench 2.2.3-internal.537，CLI 0.3.2。完成同版、2.1.19、2.2.2 三组基线。previous_preview 为 NOT RUN。

通过项为 build、fresh、reject_overwrite、cancel_unchanged、confirm_uninstall、separate_install、data_restore、file_conflict、rollback。CI 为 PASS。整套 automation、desktop、recovery、manual 仍为 NOT RUN，decision 为 PENDING。不能据此放行发布。详见[手测计划](../../HANDTEST.md)与[剩余事项](../../BLOCKED.md)。

2026-12-26 · [Batch 1 验收整改、双线复核及未验边界](remediation.md)。原始结果保留。

2026-12-26 · [internal.538 的独立 Hyper-V 实测与后续入口](evidence/T12/lab.md)。保留上方 .537 历史结果，分包核验。Batch 1 验收仍未完成。
