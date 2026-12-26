# T12 · internal.538 隔离验收记录

2026-12-26 · [D-115、D-116](../../../../DECISION.md) · [克隆步骤](hyperv.md) · [控制台预检](guest.md) · [安装和恢复条件](guard.md)

## 同包依据

[Actions 51815232964，第 1 次](https://github.com/Wifabric/AISC/actions/runs/51815232964/attempts/1) 对应提交 `fcc1a8a1b32571a4b7ae0a191579d2a4f0d9b3af`、Workbench `2.2.3-internal.538` 和 CLI `0.3.2`。安装器与清单在来宾 `C:\AISC-QA\51815232964-1`，源码在 `C:\AISC-QA\AISC`。预检应使用从该次运行独立取得的参数。

| 文件 | SHA256 |
|---|---|
| candidate.json | `148426814de67e3cdf3c3aa80c2c92f51ae423ae0a7af8f09eb0458db181979f` |
| AISC Workbench_2.2.3-internal.538_x64-setup.exe | `7aacd245b2a0a72013c61f0e784f08d8b06c30e4d523a719528d8d4b4ff914ff` |

CI 迁移 9/9 通过。基线和宿主分别运行 `scripts/nsis-candidate.py verify` 成功。宿主在本工作树加载 `scripts/agent-env.ps1`，确认导入来自本仓 `src/aisc` 后运行 `python -m pytest -q tests/test_clone_hyperv.py tests/test_guest_acceptance.py tests/test_nsis_candidate.py`，43 项通过。模拟测试不能代替实机。

宿主集成分支在上述提交执行 `pwsh -NoProfile -File scripts/agent-gates.ps1 -Scoped`，退出 0，记录为 `.tools/gates/556d3899339b/gate.log`。Python 2373 通过、76 跳过，Rust 441 通过、5 忽略，Vitest 1107 通过。类型、文档链接及计划一致性检查通过。此次检查未在宿主运行安装器。

## 宿主与来宾

- 宿主工作目录为 `F:\AISC-QA`，原始日志只留本机 `Evidence` 子目录。基线 `AISC-QA-Win11` 为第二代虚拟机，6 核、固定 12 GiB、动态 160 GiB 磁盘，启用嵌套虚拟化、Secure Boot 和 vTPM。
- 验收账号为来宾本地管理员 `AiscQA`。宿主凭据存放在家目录仓根下的 `secrets/aisc-qa/AiscQA.clixml`，仅供该机保存凭据的 Windows 用户使用。用户名与受 Windows DPAPI 保护的密码由 PowerShell 保存。该目录已被 Git 忽略。不要把凭据文件复制到虚拟机、光盘、仓库或报告，不在命令行、日志或聊天中展开密码。登录克隆使用 VMConnect 基本会话。
- Windows 11 专业版 x64 10.0.26300，WebView2 159.0.4402.78，PowerShell 7.6.0，Python 3.12.10，Git 2.56.1，Node 22.24.0。离线安装 CLI 开发依赖，Workbench 的 `npm ci --offline` 安装 214 包。
- WSL 3.0.5、Docker Desktop 4.103.0、本地 `desktop-linux` 引擎 29.10.2。基线使用独占临时镜像在无网络、只读、无额外能力的 Linux 容器中运行 `uname -a`，内核为 `6.18.58.1-microsoft-standard-WSL2`。退出 0，已清理容器及镜像。见 `probe-20261226132539.log`。

## 首测和干预复核

1. 初查发现增强会话和一个 RDP 剪贴板进程。切换至基本会话后，来宾报告 `console`、零映射盘、零 RDP 剪贴板进程。仅在来宾内停止并禁用 `vmicrdv`，宿主全局策略未改。未读取剪贴板内容。见 `baseline-audit-20261226132649.log` 和 `console-guard-20261226133814.log`。
2. 断网、卸载 ISO、确认未装 Workbench 且引擎空闲后正常关机。建立唯一 `Clean` 检查点。首次即时读回报错，未重建。独立进程复核基线与检查点均为 Off，磁盘有效。见 `clean-checkpoint-01.log`、`clean-inspect-01.log`、`clean-readback-02.log`。
3. `clone-hyperv.ps1 -WhatIf` 通过且未写目标。正式导出和复制导入至 `F:\AISC-QA\fresh-001`。目标磁盘无父盘依赖，未共享，自动启动和自动检查点均已关闭。见 `fresh-dry-01.log`、`fresh-clone-01.log`、`fresh-verify-01.log`。
4. **身份冲突**。原生导入分配了新 VM ID，但两套独立配置的 BIOS UUID 一致。`check-identity.ps1` 检查的是来宾 `Win32_ComputerSystemProduct.UUID`。仅查 VM ID 无法阻止误用基线 UUID。初测 `identity-red-01.log` 退出 1，`identity-compare-01.log` 排除了读错检查点和磁盘共享。
5. 在关机状态下仅对这台克隆按[微软的 BIOS GUID 修改说明](https://learn.microsoft.com/en-us/windows-server/manage/windows-admin-center/use/vm-conversion-extension-faq)操作。辅助脚本首次解析失败，随后无花括号的参数被拒绝，使用带花括号的新 GUID 后成功。重新核验两台 VM 的 ID、磁盘和 BIOS UUID 均不同。仅启动克隆，约 38 秒收到心跳，基线仍 Off。见 `fresh-uuid-02.log`、`fresh-uuid-03.log`、`fresh-verify-02.log` 和 `fresh-heartbeat-01.log`。仓内克隆脚本尚未修复，每个新副本都需要重复核对。

| 对象 | Hyper-V ID | 来宾 BIOS UUID |
|---|---|---|
| AISC-QA-Win11 | `8a61ac19-9376-46c5-8eb4-4801c21b87ab` | `03AE47BF-3AB5-4604-A868-68615CB59ABF` |
| Clean 检查点 | `f2bb601e-6a09-4cb3-a5e0-ec6f7a3539dd` | 与基线相同 |
| fresh-001 | `68a333ab-d3f0-4857-98b1-fc7252407118` | `68E36CB5-CF49-4A8E-8067-1A428B9E94FB` |

## 来宾验收

首台克隆断网，基线保持关机。仅在克隆基本会话中启动 Docker Desktop，使用 PowerShell 7 运行只读数据光盘上的 `check.ps1`。先验证基线 UUID 被拒绝，再执行 `readiness.ps1` 和 `guest.ps1 -Scenario Preflight`。本机辅助脚本在 `F:\AISC-QA\Setup\fresh-media-01`，来宾报告在 `C:\AISC-QA\checks-<时间>`。预检后弹出光盘。

首测时 PowerShell 7.6.0 拒绝加载未签名的光盘脚本，尚未执行来宾预检。保留首测记录 `fresh-console-01.md`。在[主开发 D-117、D-118 裁定](../../../../DECISION.md)后，换入只读 `fresh-acceptance-02.iso`。仅在本克隆的基本会话运行 `D:\go.cmd`。入口将脚本复制到来宾临时目录并核验 SHA256，使用现有执行策略。核对预检、授权及安装路径后才可启动 Fresh。构建缺失镜像期间才允许受限联网，结束或中断后立即断开。

宿主执行 `scripts/acceptance/decision.py` 核对 D-117，允许 .538 的 `Fresh:C:/AISC Workbench`，拒绝 E 盘、ImageRetry、LowSpace 及 .537。该脚本不校验克隆身份，来宾入口另核对上表 UUID。

## 宿主控制台权限复验

1. 首次只授予当前宿主 Windows 账号对 fresh-001 的单机 VMConnect 连接权，记录由 0 变为 1。见 `fresh-console-access-01.log` 和 `fresh-access-02.log`。普通权限窗口通过名称、GUID 及实际宿主名查找该虚拟机均被拒绝。自动化工具可查看管理员基本会话，无法向它输入。
2. 三次失败在 WMI-Activity 事件 5858 中均指向读取 `Msvm_VirtualSystemManagementService` 时返回 `0x80041003`。同一账号、同一路径，普通权限读取被拒，管理员读取成功。见 `fresh-permissions-diag-01.log` 和 `fresh-permissions-diag-02.log`。
3. 2026-12-26 18:15 按 D-119 将当前宿主账号加入本机 Hyper-V Administrators 组（`S-1-5-32-578`）。独立查询确认成员资格存在，仅变更该账号，单机授权保留。当前普通进程的旧令牌仍未获得组权限，`Get-VM` 仍被拒绝。基线关机，克隆运行、断网，第二张只读光盘在位。见 `fresh-host-group-01.log`。光盘上的裁定副本只需 D-117、D-118，未替换候选或介质。
4. 18:21 重新登录后普通进程报告 `GroupListed=True TokenEnabled=True Elevated=False`。VMMS 和按 ID 查询均成功。首次检查在要求克隆运行的步骤停止，见 `fresh-after-signin-01.log`。宿主 18:19 重启后克隆为 Saved，光盘摘要一致。在保存状态下核对关机基线、Clean、克隆磁盘、UUID、网络和光盘，仅恢复 fresh-001，再运行原检查通过，见 `fresh-after-signin-02.log`。
5. 18:23 **普通权限控制台复验通过**。按克隆 ID 启动 VMConnect，关闭增强会话配置框，在基本会话的 AiscQA 桌面点击开始按钮打开菜单，按 Esc 关闭。选中 Docker Desktop 并按 Enter 成功打开。在节能模式点击 Resume 后，18:24 显示 Engine running、v4.103.0，本地镜像列表为空。界面观察见 `fresh-console-01.md`，来宾预检另行核实 UUID、本地 Linux 引擎和候选身份。

## fresh-001 控制台预检

18:26 在同一基本会话中由主开发启动 `D:\go.cmd`。仍使用 `RemoteSigned` 策略。控制台报告的来宾 UUID 与上表匹配，`Session=Console Redirection=none`，错误的基线 UUID 被拒绝。本地 desktop-linux 通过检查，Docker 29.10.2、WSL2 内核 6.18.58.1，运行容器 0 个。返回 `Readiness=READY Fresh=AUTH_REQUIRED`。

18:27 **来宾预检通过**。控制台显示 `Preflight OK 2.2.3-internal.538 Preflight. No changes.`，随后 D-117 的入口与执行复核均通过。来宾证据目录 `C:\AISC-QA\checks-20261226182638`，宿主观察记录 `fresh-console-01.md`。本次宿主重启改变了默认交换机网关，已按当前地址断网预演构建期规则，见 `fresh-network-dry-03.log`。

## 简体中文首装与首次启动

- 18:28 主开发现场确认简体中文安装并启动。语言框默认中文（简体），安装目录自动带入 `C:\AISC Workbench`。向导显示需要 421.4 MB，可用 124.5 GB。
- 来宾已有 Python 安装的独立 CLI。安装器提示为保留原环境而跳过向 PATH 添加 Workbench，界面中的 `C:\Python312\Scripts\\aisc.exe` 存在连续分隔符。18:41 来宾离线检查确认该文件仍存在，新进程解析 `aisc.exe` 仍命中该路径，用户和计算机 PATH 均未新增安装目录。见 `fresh-538-cli-check.jpeg`。文件内容是否不变、卸载后的共存及英文版仍待验证。
- 安装成功页检测到 Docker Desktop。结束页默认勾选启动和创建桌面快捷方式。为先让安装器退出并完成资源校验，取消自动启动，仅保留快捷方式。18:30 脚本进入缺镜像提示，按 `guest.ps1` 的执行顺序，安装退出码、程序版本、随包资源摘要已通过检查。
- 18:31 从桌面快捷方式启动成功。展开诊断可见 `\\?\C:\AISC Workbench\aisc.exe`、随包 CLI 0.3.2、Serve 4、资源匹配。18:32 新建来宾空目录 `C:\Users\AiscQA\Documents\b1`，本机工作区预检仅镜像一项为 `AISC_ERR_IMAGE_NOT_FOUND`，启动禁用，构建入口可用。
- 18:33 核对镜像不存在，目标为本机 `super-claude:latest`，保留默认不使用构建缓存。按 D-118 为该克隆加入构建期出站规则并读回，随后连接并在 Workbench 内确认构建。见 `fresh-network-03.log`、`fresh-net-build-03.log`。

## Fresh 首次构建失败

18:36 构建耗时 165.0 秒。首测依次尝试 `docker.1ms.run`、`docker.m.daocloud.io`、`dockerproxy.net`，均未取得符合固定摘要的 `node:26.13.0-bookworm-slim`。摘要为 `sha256:bc0a2afd3b74ce12222fc8bab99271e66257f021078f5f4a5d687a77d280c1d9`。另有 cc-switch 使用 Dockerfile 默认版本的提示。未执行故障注入。来宾仍显示 Workbench 保留和重新检查入口，18:36:53 断网，18:36:56 再次读回断开状态。

[构建实现](../../../../../../../src/aisc/cli/commands/build.py)将拉取失败、超时和未验证 RepoDigests 合并提示，不能单凭界面定性。宿主留存 `fresh-538-three-sources.jpeg`、`fresh-538-first-build-failure.jpeg`、`fresh-538-mirror-fallback.jpeg` 与断网日志。脚本在等待镜像，未将失败当作 ImageRetry 场景或补写成功证明。

18:41 离线检查报告本地镜像条目为 0，未找到指定摘要。首次日志采集按文件修改时间过滤，入选文件为 0，不能作为 Docker 没有报错的证据。来宾预检和等待状态见 `fresh-538-guest-check.jpeg`。

## Fresh 构建复测 1

18:47 核对离线 `read.cmd` 结果。重新扫描 3 个文件，匹配 30 行。三个源均出现 `failed to do request` 和 `dial tcp`。本地镜像条目为 0，指定摘要不存在。原 Python CLI 仍可解析，Workbench 未加入 PATH。见 `fresh-538-engine-errors.jpeg`。脚本的 `HTTP? 500` 仅匹配数字，不能据此认定远端响应码。已移除临时诊断光盘，保留原首装窗口和介质。

宿主解析三个镜像域名得到经 Meta 路由的三个合成地址，均落在克隆出站规则 918 拒绝的 `198.18.0.0/15`。首测来宾摘要未记录连接目标，不能单独认定根因。18:48 保留原安装、默认无缓存设置和固定摘要，仅为该克隆添加三个单地址 TCP 443 例外并重新构建。前两源仍失败，第三源 `dockerproxy.net` 后通过本地固定摘要检查，进入 desktop-linux 的 docker driver 构建，传输上下文 380.14 MB。见 `fresh-538-recheck-base.jpeg`。

18:52 按 Dockerfile 添加构建依赖的单地址、单端口例外。apt 下载清华源软件包时出现 403，自动重试后取回 138 MB 并开始解包。见 `fresh-538-recheck-apt-fetched.jpeg`。18:53:43 在解包期间断网收回两组例外。第一组清理时另一组还在撤回，总数检查报错。18:54:05 独立读回确认克隆断网、规则共 56 条且权重 960 至 973 均已移除。见 `fresh-net-build-04.log` 和 `fresh-net-deps-04.log`。

首装后的完整测试、恢复、镜像重试、限额盘以及人工签收未完成。不记整批通过。
