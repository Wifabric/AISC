# T12 · 内部候选与独立 Windows 来宾验收

2026-12-26，分支 2.2.3-b1-qa12，基点 31cb602f88d19842f30b7b802a1ff10d4109dd3b，Windows 原生。按 T12 整改，测试与本文同提交。源路径检查确认来自独立工作树 a223-qa12/AISC/src，Docker Server 29.10.1。未在日常系统安装、启动候选或执行故障注入。

## 来宾入口

使用专用 Windows x64 快照、本地基本控制台、独立且空闲的 desktop-linux、断开共享剪贴板及宿主目录。Hyper-V 增强会话和远程桌面均不可用。核对来宾机实际 UUID 与专用基线记录。安装前从受信任的 Actions 运行单独取得完整提交、运行号、尝试次数和 candidate.json 摘要。按原样携带候选目录中的清单及唯一安装器。在对应仓库根运行，以下变量由验收人员按本次候选赋值。

~~~powershell
pwsh -NoProfile -File scripts/acceptance/vm/readiness.ps1 -Version $version -GuestUUID $guestId -InstallDir $install
$check = @{
    GuestUUID = $guestId
    Installer = $exe
    InstallDir = $install
    OutputDir = $newReportDirectory
    Commit = $expectedCommit
    RunId = $expectedRun
    RunAttempt = $expectedAttempt
    ManifestSha256 = $expectedDigest
}
& ./scripts/acceptance/vm/guest.ps1 @check -Scenario Preflight
~~~

- 未通过身份、引擎和同包校验即停止。预检不执行安装。Preview 仍用原先的标签、标准文件名和摘要文件，不传内部候选四个参数。
- Fresh、LowSpace、ImageRetry 每次执行必须另有主开发明确授权。内部候选的 DECISION.md 记录为 `decision|D-N|guest|完整内部版本|主开发|场景:C:/AISC Workbench|原话`，替换为实际值，标题和原话须匹配。检查原始答复后才可在该克隆的预检参数上给出实际场景、`-Decision D-N` 和 `-Execute`。不接受发布或覆盖升级裁定。旧 Preview 保留原有 upgrade 授权方式。
- Fresh 使用未注册且无安装目录的克隆，首次缺镜像时先在 Workbench 构建镜像。LowSpace 使用独立限额卷 AISC-QA，剩余空间不超过 256 MiB。Recovery 要求已安装同一版本且镜像就绪，确认剪贴板物理隔离后才加 `-IsolatedClipboard`，分别执行可见 DOM 和 WebGL。
- 2.2.3 起 ImageRetry 使用已安装前版、合成工作区及标记、无 super-claude:latest 的独立基线。新安装器只卸载，不再负责重建。先交互确认卸载并保留数据、工具链。旧文件或卸载注册仍存在时停止。确认后另行安装同一包，在 Workbench 中触发缺失镜像构建，仅在该来宾中按授权中断 Docker。先保存失败界面、重建入口与保留程序的证据。恢复 Docker，重建同一标签，核对工作区标记并彻底退出。旧版本的 DockerHint 逻辑只用于旧目标。
- 新目录留存 guest.json、截图和首测报告。观察到的首次构建失败单列。脚本成功仍为 PENDING，须人工核对，不能将故障重试作为干净首测。缺环境或未授权保持 NOT RUN。

## 首测和复验

| 入口 | 初测 | 复验 |
|---|---|---|
| readiness.ps1 -Version 2.2.3-internal.537 | 仅收 Preview，退出 1 | 退出 0，宿主四项 MISSING_ENV。非来宾控制台执行 guest 预检退出 1，未生成报告 |
| check-identity.ps1 | Hyper-V 身份被拒绝 | 模拟 CIM 下接受匹配的 Microsoft Corporation / Virtual Machine 及 VMware。错误厂商、型号、UUID、远程会话和 CI 均拒绝 |
| guest.ps1 Preflight | 不认识内部参数 | 运行 51803536345 第 1 次，提交 77c20a608c90c4981d27793744df96c4cdfbbe1d。真实 .537 清单摘要 e8758083469570ae7e140f2ca2e77479826c2e745577c6f4ca38607d5dda8a57。nsis-candidate.py verify 退出 0，模拟来宾与引擎后同一真实文件预检退出 0。变更提交、运行、轮次、清单摘要、选中程序或文件内容时拒绝 |
| 授权及执行 | guest 类型缺失，旧重试假设保留镜像并覆盖安装，Fresh 遇到已有注册仍可能调用安装器 | 临时夹具下核验场景路径授权、清理不完整阻断、独立重装、保留首次失败及预览标签。进程、注册表、Docker 和人工输入均为替身 |

`python -m pytest -q tests/test_guest_acceptance.py tests/test_agent_release.py tests/test_worktree_tools.py tests/test_nsis_candidate.py tests/test_preview_acceptance.py tests/test_migration_acceptance.py` 退出 0，156 passed。真实 Hyper-V、桌面、镜像重建、空间不足和恢复均 NOT RUN。
