# T12 · 执行前复核与同包恢复

2026-12-26 · Windows 原生 · 分支 2.2.3-b1-qareview · 基线 6d541f4b90dbd556f980b13d703ccfa6d7d1fe8a。源码来自独立工作树 a223-qareview/AISC/src，Docker 29.10.1。按 D-115、D-116 复核[来宾预检与安装](guest.md)。

## 操作约束

- readiness 与 guest 执行前重新检查同一组现场条件。空目录目标在无安装注册、空间可读且高于 256 MiB 的普通卷上才允许 Fresh。LowSpace 只允许非系统、AISC-QA 卷标且剩余不超过 256 MiB 的专用盘。ImageRetry 需要唯一匹配的前版安装、较低的有效版本及对应镜像状态。
- 内部候选须先完成 Fresh 安装和全套安装检查，保留对应 guest.json。使用该安装的隔离快照，在原参数上增加 `-Scenario Recovery -FreshReport <Fresh目录>/guest.json -IsolatedClipboard -Execute`，另用新的输出目录。执行前重新核对候选注册、镜像、真实版本、安装程序与已装 workbench.exe 摘要、运行与轮次、提交、清单和全部随包资源。普通预检仅报告现场条件，不验证 Fresh 记录或授权执行。
- Fresh 的 PENDING 在安装与检查成功后才写入，仅表明等待人工签收。不能将其用作发布通过凭据。旧记录缺少身份字段时需重新执行 Fresh。Preview 的标签、摘要与授权校验仍保留。

## 首测与复验

| 场景 | 首测 | 复测 |
|---|---|---|
| 同版 ImageRetry | 模拟安装器启动两次 | 同版、高版、缺版本或无效版本 0 次启动，前版在确认清理后才重装 |
| Fresh | 低空间卷误调用安装器 | 低空间、保留测试卷、不可读卷、已有注册均在启动前被拒绝 |
| Recovery | 不提供 Fresh 记录亦启动恢复 | 缺记录、改任一候选身份、换安装文件或更换随包资源均未启动探针。有效条件启动 DOM 与 WebGL 两项 |

`python -m pytest -q tests/test_guest_acceptance.py tests/test_agent_release.py tests/test_worktree_tools.py tests/test_nsis_candidate.py tests/test_preview_acceptance.py tests/test_migration_acceptance.py` 退出 0，165 passed。使用临时材料，实际运行 PowerShell 和 Python 校验。来宾环境、磁盘、注册表、进程和桌面边界使用替身。真实来宾机、安装和故障场景仍为 NOT RUN。
