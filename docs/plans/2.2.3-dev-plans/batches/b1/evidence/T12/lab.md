# T12 · internal.538 隔离验收记录

**[当前环境与退役记录](#当前环境与退役记录)** · D-198 已退役 fresh-001 至 fresh-004。以下为历史现场。D-152 时 fresh-005 正在受限联网运行，前四台均已保存。

**历史网络（D-122）** · 2026-12-26 19:20 起 fresh-001 持续连接 Default Switch。后文的限时联网与断开均为历史记录。已移除与 Meta 合成地址冲突的出站拒绝规则 918，保留 Meta 本地网段、宿主地址和内网直连限制。现有 55 条规则允许公网 TCP 80、443 及必要的 DHCP、网关 DNS。未设断网计时器。复核网卡 Connected=True、Status=Ok，来宾显示有线连接，IPv4 为 `172.31.121.5`。见宿主 `fresh-net-online-01.log`。持续联网后的复测见下文。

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
| fresh-002 | `4c6a32b7-c5d5-439b-8ddf-284926eeced6` | `E00DC388-26B7-4699-8E1D-4111BA1C843C` |
| fresh-003 | `8f7d2912-e085-4185-b42d-0228622c0869` | `5A1BD602-6854-42E5-866D-B8E3A91010BF` |
| fresh-004 | `ddbe1f3e-17c2-4d6e-afc4-9f0e615eabfc` | `BDCFAE66-3671-444B-8AAB-4AEF0219A3E8` |
| fresh-005 | `7dec8b8f-c049-4e59-80a0-ef94d601024a` | `365FF35C-F46E-4108-822B-E1BF8B309214` |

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

18:57:03 继续同一次构建，依赖目标临时例外共 11 条。主包安装已完成，随后下载 `zsh-autosuggestions` 时报告名称解析失败，下载 `zsh-syntax-highlighting` 时报告 403，目标为 `198.18.0.191:80`。构建步骤 3/70 退出 100，界面总耗时 589.7 秒。18:58:40 断开，18:58:46 回收例外，复查剩余 56 条。见 `fresh-net-build-05.log`、`fresh-538-recheck-zsh.jpeg` 和 `fresh-538-recheck-failure.jpeg`。

两处待核对的问题归在 U-95 下。

- [Dockerfile](../../../../../../../container/Dockerfile#L88) 对更新和安装主包有三轮重试，随后单独执行的两个 zsh 插件下载没有这层重试。尚不能确定 403 的响应方或名称解析错误的起因。
- 中文首装时原目标镜像不存在，界面仍显示英文 `Build failed; original image preserved. See the build log.`。[失败分支](../../../../../../../src/aisc/application/image_rebuild.py#L136)没有区分是否曾有旧镜像。不能凭此提示判定旧镜像保留通过。

## Fresh 构建复测 2

18:59:26 仅该克隆在构建开始时接入受限网络，一次性准备镜像源和依赖目标的 14 条单地址、单端口例外。原安装和默认无缓存选项不变，直接进入本地固定摘要基础镜像构建。见 `fresh-net-build-06.log` 和 `fresh-538-second-recheck-base.jpeg`。

构建 48.3 秒后失败。第一轮和第三轮 apt 获取软件包时收到 403，第二轮请求 InRelease 同样收到 403。步骤 3/70 用尽三轮重试后退出 1，未到达 zsh 插件下载。见 `fresh-538-second-recheck-apt.jpeg`、`fresh-538-second-recheck-failure.jpeg`。19:00:41 断开，19:00:49 复核断开，19:00:53 删除临时例外，独立读回 56 条规则，权重 960 至 973 均为空。基线仍关机，Clean 和原验收介质核验通过。

首装脚本仍等待构建成功和 Workbench 完全退出。未按回车，未生成完整检查报告，D-120 的离线容器测试已授权、未执行。恢复、镜像重试、限额盘以及人工签收未完成。不记整批通过。

## D-121 · 来宾侧 HTTP 与 HTTPS 对照

只在 fresh-001 使用来宾 Windows 的 HEAD 请求，不跟随重定向，不下载软件包。目标为清华镜像和 Debian 官方源的 bookworm InRelease、xclip、zsh-syntax-highlighting。每次对照在原 56 条规则上添加默认出站拒绝和两个地址各 80、443 的四条例外，保留 DHCP 与网关 DNS，限时 90 秒。

离线时脚本误把残留路由当成网络可用，12 条解析失败均作废。19:04:10 接通后重跑，清华源 InRelease HTTP 返回 403，确认此现象在 Docker 外也出现。首个 HTTPS 等到断网，其余请求不用于跨源比较。19:05:41 断网，重复写同一日志导致自动清理中断。19:05:55 另行撤回 5 条诊断规则，复核离线且剩余 56 条。见 `fresh-net-head-01.log`、`fresh-538-head-first.jpeg` 和 `fresh-538-head-cutoff.jpeg`。

经主开发确认补测，19:07:32 再次按相同规则接通。改为等网关 DNS 响应后并行发起 HEAD，HTTPS 使用 Python 默认验证。清华源解析为 `198.18.0.191`，官方源为 `198.18.0.199`。以下为各站点 `/debian/` 下同一路径的状态码。

| 路径 | 清华 HTTP | 清华 HTTPS | Debian HTTP | Debian HTTPS |
|---|---:|---:|---:|---:|
| dists/bookworm/InRelease | 200 | 403 | 200 | 200 |
| pool/main/x/xclip/xclip_0.13-2_amd64.deb | 200 | 200 | 200 | 200 |
| pool/main/z/zsh-syntax-highlighting/zsh-syntax-highlighting_0.7.1-2_all.deb | 403 | 403 | 200 | 200 |

官方源两条 HTTP 日志并发交错，两条都是 200。清华源 InRelease 的 HTTP 两次结果不一致，同一插件的 HTTP 与 HTTPS 均出现 403。仅切换协议无法覆盖这次失败。样本不能区分镜像站或中间网络环节返回了 403，也不能替代容器内实际下载和验签。未修改候选或手动补包。

19:07:46 断网，19:07:48 回收全部临时规则，独立核验剩余 56 条；已移除临时光盘，仅保留原首装介质。见 `fresh-net-head-02.log`、`fresh-net-head-02-stop.log` 与 `fresh-538-head-pair.jpeg`（SHA256 `43eb634a4c777b85bf46698a5f7383f581ea6a97539b4355f24bde539888d9f4`）。下一步待裁 U-97。

## Fresh 构建复测 3 · D-122 持续联网

2026-12-26 20:32（UTC+8）复核克隆身份和 Default Switch 连接，在原 Workbench 的 b1 工作区重新检查，`super-claude:latest` 仍缺失。20:33 保留默认无缓存选项重新构建，未重装、换源、改随包文件或运行限时断网脚本。desktop-linux 加载已校验的 Node 基础镜像。apt 取回 138 MB 主包并解包。见宿主 `fresh-538-online-start.jpeg`、`fresh-538-online-apt.jpeg`。20:39 两个 zsh 插件均已解包，步骤 3/70 完成。20:40 GitHub 下载源探测可用 4 个，预置文件复制完成。见 `fresh-538-online-zsh.jpeg` 和 `fresh-538-online-mirrors.jpeg`。

同期在 `d675542e` 运行 `python -m pytest -q tests/test_clone_hyperv.py tests/test_guest_acceptance.py tests/test_nsis_candidate.py tests/test_agent_release.py tests/test_worktree_tools.py`，93 passed，宿主 `b1-T12-host-20261226203827.log`。这些测试仅覆盖工具及其拒绝路径，不替代来宾实机验收。

Claude Code 2.1.346、Codex CLI 0.177.4 均与锁定版本匹配。构建耗时 581.3 秒，在 50/70（71%）失败。Python 依赖层三轮后退出 1，末轮主仓、更新和安全索引均为 HTTP 403。后续 apt 签名提示出现在获取索引失败之后，不能据此认定签名损坏。见 `fresh-538-online-cli.jpeg`、`fresh-538-online-inrelease.jpeg`、`fresh-538-online-python.jpeg` 和 `fresh-538-online-failure.jpeg`。

## Fresh 构建复测 4 · 启用缓存

20:43 重新检查仍显示无旧镜像。仅取消勾选「不使用构建缓存」，其余条件保持。28.0 秒后仍在 50/70 失败，末轮索引可用但 Python 软件包多次返回 HTTP 403，三轮后退出 1。两次界面均保留 Workbench 和重新检查入口，仍误称保留原镜像。见 `fresh-538-cache-option.jpeg`、`fresh-538-cache-python.jpeg`、`fresh-538-cache-python-exit.jpeg`、`fresh-538-cache-failure.jpeg`。20:44 复核来宾仍联网，基线关机。未运行 D-123 测试，未签收。整改见 D-124。

## D-126 · fresh-002 离线克隆

2026-12-26 20:59 至 21:37（UTC+8）。使用仓内 clone-hyperv.ps1 从同一关机基线的 Clean 检查点导出，目标 F:\AISC-QA\fresh-002。先做 WhatIf，再复制导入。独立 VM ID 为 `4c6a32b7-c5d5-439b-8ddf-284926eeced6`。U-96 再次复现，原始 BIOS UUID 与基线相同。只修改本次关机副本，读回新 UUID `e00dc388-26b7-4699-8e1d-4111ba1c843c`，与基线及 fresh-001 不同。仓内克隆脚本未改。

核验独立 VHDX 无父盘和共享挂载，磁盘有效。6 个虚拟处理器、12 GiB 静态内存、嵌套虚拟化开启，自动启动和自动检查点关闭。无网络连接、无挂载光盘。基线关机，fresh-001 保持连接 Default Switch，55 条扩展 ACL。记录见 `fresh002-clone.log`、`fresh002-bios.log`、`fresh002-verify.log`。截至 D-126 新克隆未启动。

## D-127 · .539 来宾预检

2026-12-26（UTC+8）。从已核对的 [Actions 51953925398 第 1 次](../../acceptance.md) 取回原始身份参数，复验安装包、独立清单摘要和 614 项容器摘要。通过后于 22:18:19 确认 fresh-001 已 Saved，释放 12 GiB 内存，旧盘和网络规则保留，基线继续关机。

22:18:54 断网状态核对新克隆继承的 10 条规则，补齐当前网关 DNS、宿主与内网限制和公网 HTTP、HTTPS 等规则。回读 55 条出站规则，逐字段与旧克隆一致后接入 Default Switch。22:20:10 启动 fresh-002，22:21:25 已有心跳与 IPv4，连接持续保留。见 `F:\AISC-QA\Evidence\fresh002-network.log`。

只读光盘 AISC_PRE539 由原始安装器、候选清单和提交 `4420b8b4` 的预检文件生成，介质 SHA256 `c8096bd960208bc78414e122757d002a7e70b97c7e60c5195f1f0be0d136b235`。入口检查预检脚本与源文件压缩包摘要，禁止在其他 VM、增强会话或存在共享映射时继续。宿主从光盘回读五个文件，逐个与预检材料比对一致。入口只调用 readiness 与 guest Preflight，不请求安装。

22:25:36 AiscQA 在基本会话运行 `D:\go.cmd`。控制台报告 UUID 与 fresh-002 相符、Session=Console、Redirection=none，基线和 fresh-001 的 UUID 均被拒绝。Docker Desktop 4.103.0 显示 Engine running，本地镜像列表为空。引擎版本 29.10.2，Linux，运行容器数 0，内核 `6.18.58.1-microsoft-standard-WSL2`。来宾报告目录 `C:\AISC-QA\pre539-20261226222536`，由宿主基本控制台直接观察，不共享盘或剪贴板。

- `readiness.ps1` 返回 `Readiness=READY Fresh=AUTH_REQUIRED`。
- `guest.ps1 -Scenario Preflight` 返回 `Preflight OK 2.2.3-internal.539 Preflight. No changes.`。原始参数为运行 51953925398 第 1 次、提交 4420b8b4、独立清单摘要见[同包记录](../../acceptance.md)，目标 `C:\AISC Workbench`。未启动安装器或运行故障注入。
- 首测辅助联网检查访问 Debian 主仓 bookworm 的 InRelease，HTTPS 请求在 15.971 秒后超时，curl 28 未收到数据。同期宿主同一路径返回 200。该探针与项目两项预检分开记录。

22:29:54 主开发在新克隆启动只读光盘 AISC_NET539 上的 `net.cmd`，无网络配置变更。复查 `deb.debian.org` 的 bookworm 主仓 HTTPS、HTTP 及 bookworm-security 安全仓 HTTPS，三次 HEAD 均返回 200，分别约 1.46、0.57、1.33 秒。见来宾 `C:\AISC-QA\net539-24527-31633.txt`。此项核实来宾 Windows 对外访问，不验证 Docker 构建期下载或长期稳定性。

## D-128 · fresh-002 简体中文首装与首次构建

2026-12-26（UTC+8），[主开发授权](../../../../DECISION.md)仅限此克隆、此版本及安装目录。只读光盘 AISC_FRESH539 为 `F:\AISC-QA\Media\fresh002-install539-v2.iso`，SHA256 `9b53fe9987cca119a3c182a67b92c0e79acb082683d015f1521be9c807d119e7`。原始安装器及候选清单沿用[运行 51953925398 第 1 次](../../acceptance.md)，D-128 记录取自集成分支提交 `4e7bc51d`。

- 22:33:33 主开发在来宾基本会话启动 `D:\fresh.cmd`，确认「已启动 fresh.cmd，确认由你接手 .539 安装向导并启动」。来宾证据目录 `C:\AISC-QA\install539-20261226223333`。入口复核 Console、无重定向、排除基线和上一克隆，空闲 Linux 引擎、readiness、候选预检、目标标签为空和两次决策校验均通过。
- 安装语言中文（简体），目录 `C:\AISC Workbench`，向导显示需要 421.6 MB，可用 120.9 GB。检测出已有 Python CLI，提示跳过向 PATH 添加安装目录，路径提示仍有连续分隔符。未独立复查安装后 PATH。22:38 安装成功，保留默认启动和桌面快捷方式，桌面图标出现，Workbench 自动打开。
- 22:39 展开诊断，CLI 来自 `\\?\C:\AISC Workbench\aisc.exe`，0.3.2、随包、Serve 4、资源匹配。选择本机空目录 `C:\Users\AiscQA\Documents\b1-539`，Docker、工作区、网络和运行时冲突检查通过。仅镜像报 `AISC_ERR_IMAGE_NOT_FOUND`，启动按钮禁用。重建框明确本机 `super-claude:latest` 不存在，保留默认不使用构建缓存，确认构建。
- 22:40 回看控制台，仍停在第二次决策验证后。自动启动的 Workbench 可能使 `Start-Process -Wait` 继续等待。若退出时镜像已存在，`guest.ps1` 可跳过缺镜像的交互提示直接进入 `-Full`。在获得进一步裁定前保留 Workbench 运行，不操作原控制台。界面资源匹配不能替代脚本逐文件校验。

22:41 已使用固定摘要 `sha256:bc0a2afd3b74ce12222fc8bab99271e66257f021078f5f4a5d687a77d280c1d9` 的 Node 基础镜像，进入 desktop-linux 构建。22:42 传输上下文 380.14 MB，步骤 2/71 复制 `build-apt.sh` 完成。22:43 主包从清华源取回 138 MB（35 秒）并解包中。主开发已另行裁定 D-129，完整检查以本次镜像构建成功为前提。

## D-128 · U-97 来宾无缓存构建详情

以下为 fresh-002 的 Workbench 实时详细日志观察。沿用原始候选、原始 Dockerfile 和既有网络，未手动换源或补包。步骤为 71 步，较 .538 新增复制依赖脚本，按依赖名称对照。

- 22:45 构建约 344 秒时摘要仍显示「准备构建」和已完成的 380.14 MB 上下文传输，详情已在解包。记录显示滞后，未据此判定卡死。22:49 复核 BuildKit #8，清华源下载第 1/3 轮，两个 zsh 插件共 56.7 kB，均执行 `dpkg -x`，#8 DONE 378.4s。随后见使用版本及架构匹配的 npm 离线包。
- 22:51 至 22:52，.538 两次失败的 Python 层在本包为 51/71（#55）。清华源取回 5221 kB，完成 pip、venv 等配置并进入后续层。
- 22:52 至 22:53，zsh 编译依赖（#63）的清华源第 1、2 轮三个 InRelease 均报 HTTP 403。第 3 轮取得索引后，多个软件包仍报 403，含 gcc、make、build-essential 和 libncurses-dev。日志在层内 14.01 秒显示 `apt: mirrors.tuna.tsinghua.edu.cn failed, switching to deb.debian.org`，14.02 秒开始官方源 1/3。重新拉取 bookworm、bookworm-updates、bookworm-security 的 InRelease 及包索引（9427 kB），18 秒取回 63.4 MB 软件包并开始解包。来宾实际触发回退，未跳过签名验证。403 的响应方未定。

- 22:55 编译 zsh，22:57 见 71/71 DONE 后开始导出。23:01 见临时镜像命名。23:02 Workbench 报告 `super-claude:latest` 构建完成 100%，1389.2 秒，`sha256:f45c804a0bbb51fe0ff1a645513e200746d55455841a376d25d78d6469614ff7`，没有旧镜像需要清理。构建期间保留 cc-switch 使用 Dockerfile ARG 默认值的提示。
- 23:03 关闭构建结果后自动复检，五项均通过，启动按钮可用。未启动业务工作区。来宾 Docker Desktop 本地镜像详情核实标签和 ID 前缀 `f45c804a0bbb`，3.83 GB，107 层。此处通过的是首次真实无缓存构建，不覆盖保留旧镜像、手动中断与恢复或英文提示。

## D-129 · .539 Fresh 完整检查

23:03 镜像成功后从来宾 AISC Workbench 托盘菜单选择退出。保留来宾联网和原脚本进程，未在命令窗口输入。

23:04:18 至 23:13:42（本地时间）。脚本自动继续至 `preview.ps1 -Full`。来宾 `C:\AISC-QA\install539-20261226223333\scenario` 保留原始 `first.json` 和 `guest.json`，通过 VMConnect 来宾记事本核对。Docker Desktop 实际出现三个并发 preview-qa 容器，抽查 native/codex 的网络为 none、端口为空，/qa/accept 挂载 ro、RW=false。结束时容器列表为空。

安装进程退出码 0，安装器、注册表、产品版本和清单身份匹配。脚本通过 633 项资源校验，工作台程序 SHA256 `ae3493fe646526520914e9273c5066e63e03a110fdf84fae6950d679eda1a38d`。CLI 与资源包 0.3.2，artifact_verify PASS。镜像 ID 与构建结果一致，Claude Code 2.1.346、Codex 0.177.4、cc-switch 5.13.0、zsh 5.9.2、yazi 26.9.1、mihomo 1.19.33。

| full 首测 | 结果 | 观察 |
|---|---|---|
| Codex 和 manual 启动及默认项删除后启动 | 4/4 PASS | 15.45、31.56、15.58、34.12 秒 |
| 默认 GitHub MCP 保留自定义、禁用和删除状态 | 2/2 PASS | 16.55、21.58 秒 |
| Codex 安装锁占用、复制超时 | 2/2 PASS | 回退状态 71、72，分别 120443、120127 ms |
| native/claude | FAIL | 146.01 秒，exit_code=1，无 observed |
| native/codex | PASS | 354.42 秒，两轮命中 A/model-A、C/model-X，empty_queue_hits=0 |
| cold/fresh、implicit、single、empty | 4/4 PASS | 46.88、113.02、119.34、94.8 秒 |

总计 13/14，未运行项为空。首测 FAIL，无人工干预，unmodified_pass=false。guest.json 的 Fresh 状态为 FAIL。不得作为 Recovery 的 PENDING 输入。未执行卸载或桌面恢复。

**授权偏差**。执行前只核对了 full 增加的两项 Codex 故障，遗漏了常规 [原生路由回放](../../../../../../../tests/integration/docker/replay_native_route.py)内的故障模拟。两条原生用例随原脚本执行，已超出 D-129 所列两项范围。Codex 包含容器内端口占用、切换和回滚失败、状态不可读、配置偏差、队列变更和模拟上游失败。Claude 的停止点未知。未修改真实账号、宿主网络或安装文件。已向主开发说明，未重跑整套。后续执行前须核对默认与附加用例实际行为。

## U-98 · Claude 原生路由首测失败

[收集器](../../../../../../../scripts/acceptance/collect_evidence.py#L94)对原生回放要求退出码 0、成功标记和两轮 CLI 证据。失败时只在 JSON 给出通用原因和退出码，未保留异常类型和位置。本次非零退出不能单独证明官方登录隔离失效，也不能认定是工具超时。收集器对单次回放的外层超时为 690 秒，首测没有返回该超时分类。

[D-130](../../../../DECISION.md) 授权后准备单次入口 `AISC_D130\claude.cmd`。只读光盘 `F:\AISC-QA\Media\fresh002-d130.iso` 的 SHA256 为 `03517673991e0b3a58219b368a74455cdea0bc34efd465454d17a39cc8bc6f70`。诊断核对 UUID、控制台、空闲本地引擎、首测失败项目、镜像 ID 与原光盘脚本摘要。使用原 `run_case("native/claude", ...)`，省去与其他项目的并发，运行前独占创建单次标记。只从捕获的异常流选取异常类和白名单文件行号，禁止写入原始流，另存于首装证据目录。宿主仅用合成异常检查提取与重复启动拦截，未在宿主执行回放。

23:21 第一个入口从 E 盘直接加载 `guard.ps1` 时被 PowerShell 签名检查拒绝，未进入容器或消耗诊断次数。改用 `AISC_D130B\verify.cmd`，只读介质 `fresh002-d130b.iso` SHA256 `176963debe0c2a1a44553e952efe57097ac6e635880cebed2f3d26ba47a2694c`。沿用首装方式，在来宾临时目录逐项验证四个文件，保留原执行策略。两版诊断逻辑相同，`one.py` 的 SHA256 为 `327f0ec5579de1a28402afc2326252a9bbc917d3ab89daaaf6759c86b161f75c`。

23:22 主开发运行 `E:\verify.cmd`，基本会话观察到 `[D130] one isolated native/claude run started`。仅此一次回放。23:25 读到 `[D130] {"exit": 0, "frames": [], "errors": [], "status": "PASS"}`。单独结果位于来宾 `C:\AISC-QA\install539-20261226223333\D130-claude-only.json`。原镜像、命令和回放判据保持一致，独立运行未复现。并发负载、菜单等待或路由行为均未定位为根因。首测 FAIL 仍有效，未修改程序或测试，未追加第二次诊断。

23:26 Docker Desktop 容器列表为空，已恢复 E 盘 AISC_NET539，D 盘 AISC_FRESH539 未动。宿主 `F:\AISC-QA\Evidence\fresh002-network.log` 显示基线 Off，fresh-001 Saved，fresh-002 Running、Default Switch 已连接、IPv4 一条、出站 ACL 55 条。未操作日常主机 Docker。

后续建议先单独裁定默认用例内的故障范围和原并发条件下的诊断。保留首测，按候选、镜像和报告摘要关联新证据，至少保留失败类型与行号。若仍未复现，按本批门禁决定后续，单项成功不能抵消首测失败或代替 Recovery 前置条件。

## 2026-12-26 至 27 · D-131 原并发诊断

23:32:11 至 23:41:31，主开发启动 AISC_D131 的 parallel.cmd。fresh-002 原 .539 镜像执行完整三线程回放一轮，13/14 通过，唯一失败仍为 native/claude。重排与旧路由恢复场景的子进程等待超过 30 秒。详见 [U-98 脱敏报告、时序及调用栈](u98.md)。未启动第二轮，未改验收判据，首测 FAIL、guest.json 和 D-130 摘要未变。结束时无运行容器及验收容器、卷残留。次日 00:17 已恢复 E 盘 AISC_NET539，保留 D 盘及来宾联网。待裁定分步诊断，Recovery 仍阻塞。

## 2026-12-27 · D-132 单跑和三线程对照

00:27:22 至 00:37:31，fresh-002 原 .539 镜像先单跑 1/1，再按原三线程执行 14/14，全部通过。两组重排分别用时 6.819 和 7.095 秒，均命中退出码 91，复核旧路由及实际派发通过。首测、场景、D-130、D-131 摘要未变。见 [D-132 分步计时和报告摘要](u98.md)。未复现 D-131 超时，U-98 保持开放。结束检查确认无验收容器或卷残留，00:39 恢复 E 盘，保持来宾联网。未改候选或验收判据，Fresh FAIL 保留。

## 2026-12-27 · D-133 首轮失败后停止

00:47:38 至 00:54:40，原 .539 镜像三线程 13/14。09 native/claude 目标重排 7.310 秒，模拟故障、恢复和实际派发复核均通过。随后第 431 行等待 Claude 菜单选中标记满 12 秒，抛出 AssertionError。见 [D-133 时段关联和证据边界](u98.md)。未启动第二轮，六份历史报告摘要未变，保留首测 FAIL 和 D-131 超时证据。验收容器和卷已清理，00:54:51 恢复 E 盘，保持来宾联网。

## 2026-12-27 · D-134 菜单单次隔离诊断

01:01:57 至 01:04:57，原 .539 镜像单跑 native/claude 1/1 PASS，原按键和 12 秒等待不变。第 431 行实际匹配 B，第 438 行改序后匹配 A。首个箭头在菜单关闭时仍存在，逐键高亮位置无法还原。见 [D-134 菜单事件和摘要](u98.md)。七份历史记录不变，Fresh 首测 FAIL 保留。未重试，验收容器和卷已清理，01:05:18 恢复 E 盘并保持联网。D-131 重排超时单独跟踪。

## 2026-12-27 · D-135 原三线程单次对照

01:11:53 至 01:18:51，原 .539 镜像 13/14。09 native/claude 重排子进程 6.790 秒，回滚和实际派发验证通过。确认菜单内四次高亮移动、旧菜单关闭、重开选中 B 和改序后选中 A。随后模拟上游等待放行 20 秒超时，主流程请求记录断言失败。见 [D-135 记录及证据边界](u98.md)。八份旧记录摘要未变，保留 Fresh 首测 FAIL，未重试。验收容器和卷已清理，01:20:15 恢复 E 盘并保持联网。

## 2026-12-27 · D-136 单轮原三线程流式诊断

01:30:26 至 01:37:37，原 .539 镜像三线程 14/14。09 native/claude 192.933 秒通过，原重排 6.979 秒，菜单 B 到 A 通过。第 42 轮等待放行约 18.071 秒，四次路由操作合计 17.469 秒。两轮各一次请求，上游和模型均匹配。见 [D-136 分步计时及摘要](u98.md)。九份旧记录未变，保留首测 FAIL，未重试。无验收容器和卷残留，01:37:52 恢复 E 盘并保持联网。U-98 仍开放。

## D-140 · fresh-003 与 internal.540 预检

2026-12-27（UTC+8）按[主开发裁定](../../../../DECISION.md)复验 [Actions 51989777232 第 1 次](../../acceptance.md)的两份压缩包、安装器、清单及 614 项容器资源，迁移报告复算一致。宿主证据在 `F:\AISC-QA\Evidence` 下，文件名前缀为 `fresh003-`。

- 03:04:33 确认 fresh-002 已 Saved，释放 12 GiB，D、E 盘及 55 条规则保留。未重置旧克隆或修改 .539 首测。fresh-001 维持 Saved。
- 通过 `clone-hyperv.ps1 -WhatIf` 后从关机的 Clean 导出并复制，03:32:59 完成导入。新盘 `F:\AISC-QA\fresh-003\guest\disks\windows-native.vhdx` 有效，无父盘、无共享。6 个虚拟处理器，12 GiB 静态内存，开启嵌套虚拟化，关闭自动启动及自动检查点。U-96 再次出现，导入的新 VM ID 对应基线的 BIOS UUID。只为关机且断网的 fresh-003 分配新 BIOS UUID，回读结果见上表。见 clone、verify、bios 日志。
- 03:33:30 从继承的 10 条扩展 ACL 补齐至 55 条，逐字段与两台旧克隆比对，复核宿主地址、直连网段及网关。通过后接入 Default Switch，允许 DHCP、网关 DNS 及公网 TCP 80、443，保持宿主和内网限制，不设断网计时器。
- 只读光盘 `F:\AISC-QA\Media\fresh003-pre540.iso` 卷标 AISC_PRE540，SHA256 `0d1a03bc2efaec8b0ea50805fae138355feb9438685cdb844411e0bef84e9ce7`。回读五个文件与来源摘要完全一致。预检文件由 `7e4b4a4c` 导出，入口校验光盘脚本、源码摘要、来宾 UUID、基本会话及重定向状态，只调用 readiness 和 guest Preflight。独立清单摘要取自 Windows 作业日志。见 pre540、iso-readback 日志。
- 03:34:22 启动 fresh-003，03:35:20 读到心跳、网卡 Ok、IPv4 一条，55 条规则与光盘均匹配。见 network、boot、heartbeat 日志。

### .540 来宾检查结果

03:38:27 主开发在 fresh-003 基本控制台启动 `D:\go.cmd`，约 03:40:48 从同一窗口核验完成。原始记录保存在来宾 `C:\AISC-QA\pre540-20261227033827` 的 `preflight.txt` 和 `readiness.json`。以下为控制台观察结果，未通过共享盘或剪贴板导出原件。

- UUID 与 fresh-003 回读一致，Session=Console，Redirection=none。基线、fresh-001、fresh-002 三个不匹配的 UUID 均被拒绝。Debian bookworm InRelease 的 HTTPS HEAD 首次返回 200。此探测只证明来宾 Windows 的该次外网请求成功。
- 脚本先等待 Docker Desktop，随后在来宾桌面启动已有的 Docker Desktop 4.103.0，原脚本继续，未重跑。显示 Engine running。独立 desktop-linux 引擎 29.10.2，Linux 内核 `6.18.58.1-microsoft-standard-WSL2`，运行容器 0，镜像 0。
- `Readiness=READY Fresh=AUTH_REQUIRED`。提交、运行号、轮次和独立清单摘要沿用 D-139。来宾返回 `Preflight OK 2.2.3-internal.540 Preflight. No changes.`。未启动安装、镜像构建或故障测试。网络复核见 fresh003-postflight.log。

仅 .540 来宾预检通过。首次安装须另按版本、场景和路径裁定。U-98 保持开放，.539 Fresh 首测 FAIL 保留。

## D-141 · fresh-003 简体中文首装及首次无缓存构建

2026-12-27（UTC+8）。[D-141 授权](../../../../DECISION.md)仅限 fresh-003 的 2.2.3-internal.540、Fresh、`C:\AISC Workbench`，由宿主用 `scripts/acceptance/decision.py` 校验通过。原始安装器、清单和运行参数沿用 [Actions 51989777232 第 1 次](../../acceptance.md)。授权记录取自 `3ee4d50a`，已确认与 `7e4b4a4c` 的非文档文件一致。

03:44:42 核对 55 条出站规则、IPv4、旧来宾和基线状态，并在 fresh-003 的 D 盘挂载只读光盘 AISC_FRESH540。镜像 `F:\AISC-QA\Media\fresh003-install540.iso`，SHA256 `ba1262a9a2a844ad908a6da46bfa2da26d55bccedb120b7681f6a9914f7cbdd8`。回读五个文件与来源匹配，见 `fresh003-install540.log` 和 `fresh003-install-disc.log`。

光盘的 `fresh.cmd` 入口在安装前复核身份、隔离、Docker、readiness、候选及 D-141。为防止 Workbench 退出时脚本在镜像已存在的情况下自动进入完整检查，光盘入口在当前脚本作用域内为 `pwsh ... -Full` 增加人工确认。已用合成命令验证暂停及参数转发，未改动仓库验收脚本、安装器及系统设置。确认仅允许在构建成功且主开发另行裁定后输入。

### 安装向导与首次启动

03:52:28 主开发在 fresh-003 运行 `D:\fresh.cmd`，现场确认「已启动 fresh.cmd，确认由你接手 .540 向导、启动和无缓存构建」。来宾证据目录 `C:\AISC-QA\install540-20261227035228`。基本控制台无重定向，拒绝基线和两个旧克隆的 UUID。独立 Linux 引擎 29.10.2，运行容器 0、镜像 0。readiness 为 READY、Fresh 为 AUTH_REQUIRED，.540 Preflight OK，两次决策校验均通过。

- 03:53 通过中文（简体）向导首装到 `C:\AISC Workbench`，显示所需 421.6 MB，可用 120.4 GB。提示 PATH 已有 Python CLI，跳过添加安装目录，提示路径仍有连续的分隔符。未独立复查 PATH。
- 03:56 安装器报告成功，保留默认的启动与创建桌面快捷方式选项。Workbench 自动启动，展开诊断看到 `\\?\C:\AISC Workbench\aisc.exe`，CLI 0.3.2、随包、Serve 4、资源匹配。此处为界面观察，尚未确认原脚本安装后逐文件摘要。
- 本机空工作区 `C:\Users\AiscQA\Documents\b1-540` 的 Docker、工作区、网络、运行时冲突四项通过。镜像检查单独返回 AISC_ERR_IMAGE_NOT_FOUND，启动禁用。03:57:08 确认本机 `super-claude:latest` 不存在，保持“不使用构建缓存”勾选并确认构建。
- 基础镜像使用固定摘要 `sha256:bc0a2afd3b74ce12222fc8bab99271e66257f021078f5f4a5d687a77d280c1d9`。首源无法核验摘要，自动切换至第二源后进入 desktop-linux 构建，04:00 观察到传输上下文 380.15 MB 完成。

### cc-switch 提示与版本核对

界面出现 `cc-switch not pinned; using the Dockerfile ARG fallback`。对照同提交的资源摘要，`config/cc-switch-manifest.json` 声明 v5.11.4，`config/versions.env`、Dockerfile ARG 和随包预置归档均为 v5.13.0。构建逻辑在未得到解析结果时允许回退，预置归档有随包摘要，回退路径在未提供单项 pin 时不会再做该项校验。保留此差异供复核。镜像内实际版本待独立检查。

### U-99 · .540 首次无缓存构建 FAIL

04:00 传输结束后，主包安装及 Python 依赖步骤已越过。04:04 看到第 41 步复制 `aisc-cc-provider` 成功，随后从 Debian 官方源取编译依赖。首次无缓存构建最终在 504.6 秒、83%、第 59/71 步失败，BuildKit #63，Dockerfile 第 621 行开始的 RUN，退出码 1。以下按来宾 Workbench 详细日志记录，未导出原始日志。

| 阶段 | 现场证据 |
|---|---|
| 本地预置 | `/tmp/dl/zsh-5.9.2.tar.xz` 未命中。核对 `.540` 的 candidate.json 及 `7e4b4a4c` 的 container/downloads 均无该文件 |
| 主站 | `https://www.zsh.org/pub/zsh-5.9.2.tar.xz` 三次 curl 22，HTTP 404 |
| 备用站 | `https://downloads.sourceforge.net/project/zsh/zsh/5.9.2/zsh-5.9.2.tar.xz` 三次 curl 18，分别还差 195717、179333、179333 字节时连接关闭 |
| 失败位置 | #63 的 67.05 秒打印 zsh 源码下载失败并退出。尚未到源码长度、SHA256 或编译步骤。传输中断的具体网络原因未确定 |

同提交的 Dockerfile 和 config/versions.env 指定 3439480 字节、SHA256 `36fa734374b44783582cec09bcd67822e2f992c779ec1624ab5596df078d2f81`。源码归档下载与 U-97 的 apt 依赖及 zsh 插件下载分开。现有构建支持先用预置归档，仍严格验证长度和摘要。可考虑随包提供已验证源码，须主开发另裁。未改动包、镜像源或校验规则。

简体中文提示正确说明标签此前没有镜像，Workbench 已安装且无需重装。技术详情为英文并同样说明无旧镜像。保留原失败对话框、Workbench、安装等待窗口和只读光盘，未发起第二次构建。04:07:32 复核 fresh-003 Running、心跳可用、网卡 Ok、IPv4 一条，55 条 ACL 与原有规则一致，见 `fresh003-build-failed.log`。此状态不能排除某次外网传输故障。fresh-001 和 fresh-002 保持 Saved，基线关机。

构建条件未满足，未运行 Fresh 完整检查、故障注入或恢复测试。U-98 的真实派发及耗时仍未验证。.539 首测 FAIL 和本次构建 FAIL 分列保留。

## D-144 · fresh-004 与 internal.541 预检

2026-12-27（UTC+8）按[主开发裁定](../../../../DECISION.md)复核 [D-143 候选](../../acceptance.md)。两份压缩包、安装器、清单及 614 项依赖摘要再次通过，迁移报告复算一致。宿主日志位于 `F:\AISC-QA\Evidence`，文件名前缀为 `fresh004-`。

- 预演确认目标目录未占用，基线及 Clean 均为 Off。12:48:22 复核 fresh-003 已 Saved、内存释放，.540 原始光盘、Default Switch 和 55 条规则保留。fresh-001 和 fresh-002 保持 Saved。未重跑旧包或改写首测。
- 13:17:37 从 Clean 导出并独立复制导入完成。新盘 `F:\AISC-QA\fresh-004\guest\disks\windows-native.vhdx` 有效，无父盘或共享。静态内存 12 GiB，6 个虚拟处理器，嵌套虚拟化开启，自动启动及自动检查点关闭。U-96 再次出现，克隆继承基线 BIOS UUID。仅为关机断网的 fresh-004 分配新 UUID，13:18:03 回读确认与基线和三台旧克隆均不同。见 clone、verify 和 bios 日志。
- 13:18:12 核实宿主地址、直连网段、网关及继承的 10 条规则，补齐到 55 条。与既有隔离规则逐字段比对后连接 Default Switch。允许 DHCP、指定网关 DNS、公网 TCP 80 和 443，保留宿主和内网限制。见 network 日志。
- 只读光盘 `F:\AISC-QA\Media\fresh004-pre541.iso` 的 SHA256 为 `5e3d9caab8c2746db16c7b700b794a06811933693caffa2a2eb03a72091d2080`。回读五个文件均匹配，预检脚本取自提交 `5ed28c57`，绑定独立 UUID、运行 52006932601 第 1 次及作业日志中的清单摘要。入口只调用 readiness 和 Preflight。见 pre541、iso 和 iso-readback 日志。
- 13:18:45 启动 fresh-004，13:19:58 核实心跳、网卡 Ok、IPv4 一条、55 条规则和只读光盘。已关闭增强会话选择框。见 boot 和 heartbeat 日志。

### .541 来宾检查进度

宿主在本次集成分支复跑 `python -B -m pytest -q --tb=short tests/test_clone_hyperv.py tests/test_guest_acceptance.py tests/test_nsis_candidate.py`，43 项通过。13:23 观察到 fresh-004 处于 Windows 锁屏，待 AiscQA 在来宾基本控制台登录并运行 `D:\go.cmd`。来宾 readiness 和 Preflight 均为 NOT RUN。未安装、未构建镜像、未执行故障注入。

### .541 来宾预检通过

16:35:36 主开发在 fresh-004 基本控制台启动 `D:\go.cmd`，16:39 从原窗口核实脚本已结束。来宾证据目录为 `C:\AISC-QA\pre541-20261227163536`，按入口写入 `preflight.txt` 和 `readiness.json`。本次读取控制台输出，没有导出或独立复读来宾文件。

- 来宾 UUID `BDCFAE66-3671-444B-8AAB-4AEF0219A3E8` 与宿主回读相符。Session=Console，Redirection=none。基线及 fresh-001 至 fresh-003 四个错误身份均被拒绝。Debian bookworm InRelease 的 HTTPS HEAD 返回 200，仅证明该次 Windows 来宾请求可达。
- 入口先等待 Docker Desktop。通过来宾桌面打开已有的 Docker Desktop 4.103.0，面板显示 Engine running。原脚本继续完成，未重跑。来宾独立 desktop-linux 引擎 29.10.2，Linux 内核 `6.18.58.1-microsoft-standard-WSL2`，运行容器 0，镜像 0。
- `Readiness=READY Fresh=AUTH_REQUIRED`。使用 [D-143](../../acceptance.md) 的提交、运行号、轮次和独立清单摘要核对候选，返回 `Preflight OK 2.2.3-internal.541 Preflight. No changes.`。未首装、未构建镜像、未执行故障注入。
- 16:39:33 复核 fresh-004 正在运行，心跳可用，网卡 Ok、IPv4 一条，55 条出站规则和只读光盘摘要均匹配。基线及 Clean 关机，三台旧克隆保持 Saved。宿主证据见 `fresh004-preflight-host.log` 和 `fresh004-postflight.log`。

仅 D-144 预检通过。首装按版本、场景和路径另裁。U-99 的真实安装和插件表现、U-98 的真实派发和耗时仍待验证。保留 .539 Fresh 首测 FAIL 和 .540 构建 FAIL。

## D-145 · fresh-004 简体中文首装及首次无缓存构建

2026-12-27（UTC+8）。[D-145](../../../../DECISION.md) 只覆盖 fresh-004 的 2.2.3-internal.541，目标 `C:\AISC Workbench`。首次本地决策校验发现正文缺少带引号的原答复，按主开发原话补齐后通过。授权记录提交 `6ead86d9` 与 [D-143 候选](../../acceptance.md) 的 `5ed28c57` 已核对非文档内容相同。

16:42:12 向 fresh-004 挂载只读光盘 AISC_FRESH541，路径 `F:\AISC-QA\Media\fresh004-install541.iso`，SHA256 `edfcd00cd4d33e49407a2f096d6433f7c7c3b9d69e7504416b4411dc0cbe661b`。五份文件均已回读并与来源比对。核对独立来宾、原光盘、55 条网络规则及旧克隆状态后换盘。见宿主 `fresh004-install541.log`、`fresh004-install-iso.log` 和 `fresh004-install-disc.log`。

沿用首装脚本中对 `pwsh ... -Full` 的暂停保护。用合成命令核对旧候选确认无效、只向模拟目标转发。见 `fresh004-guard145.log`。本轮完整检查和隔离故障测试尚未授权。

### 安装向导及首次启动

16:42:52 主开发在来宾运行 `D:\fresh.cmd` 并现场确认「已启动 fresh.cmd，确认由你接手 .541 向导、启动和无缓存构建」。来宾证据目录 `C:\AISC-QA\install541-20261227164252`。基本控制台无重定向，基线和三台旧克隆的身份被拒绝。独立 Linux 引擎 29.10.2，运行容器 0、镜像 0。readiness 为 READY，Fresh 为 AUTH_REQUIRED，.541 Preflight OK，两次决策校验均通过。

- 16:44 选择中文（简体）和 `C:\AISC Workbench`。显示所需 421.6 MB，可用 117.5 GB。安装器提示已检测到 Python 目录中的 CLI，跳过将安装目录加入 PATH。提示中 Scripts 与 aisc.exe 之间仍有重复反斜杠。未独立核验系统 PATH。
- 16:46 安装器报告成功。保留默认的启动及桌面快捷方式选项。首次启动诊断显示 `\\?\C:\AISC Workbench\aisc.exe`，CLI 0.3.2、随包、Serve 4、资源匹配。此处仅记录界面观察，尚未核实原脚本的安装后逐文件校验结果。
- 本机工作区 `C:\Users\AiscQA\Documents\b1-541` 的 Docker、工作区、网络和运行时冲突检查通过。镜像检查返回 AISC_ERR_IMAGE_NOT_FOUND，启动禁用。16:47:52 确认目标 `super-claude:latest` 不存在，保留「不使用构建缓存」勾选，执行首次构建。
- 界面再次出现 `cc-switch not pinned; using the Dockerfile ARG fallback`。与 .540 的清单差异一起按 U-100 单独跟踪。此提示无法证明成品中的实际工具版本。

### .541 首次无缓存构建通过

17:01 观察到 Workbench 显示 `super-claude:latest` 构建完成 100%，耗时 794.6 秒，提示没有旧镜像需要清理。未重试。以下依据来宾界面观察，未复制来宾日志原件。

- 在 desktop-linux 上完成 380.15 MB 构建上下文传输。本次共 70 步，主依赖层 #8 通过 Debian apt 解包 zsh-common 5.9-4、zsh 5.9-4+b15、zsh-autosuggestions 0.7.0-1 和 zsh-syntax-highlighting 0.7.1-2。第 335.5 秒 `zsh --version` 输出 `zsh 5.9 (x86_64-debian-linux-gnu)`，该层于 335.9 秒完成。后续经过 51/70 Python 依赖安装及镜像导出。.540 的 zsh 源码下载失败未再出现。
- Workbench 完成页显示新镜像 ID `sha256:1b727986e3fa70ea582f41e37ea861b53d16c8d8e286bd9bd3557ea32f5e69d4`。Docker Desktop 本地详情独立核对 `super-claude:latest`，短 ID `1b727986e3fa` 相同，大小 3.81 GB。未从 Docker Desktop 启动容器。
- 17:01:30 宿主回读 fresh-004 运行中，心跳可用，网卡 Ok、IPv4 一条、55 条出站规则、UUID 和光盘摘要匹配。基线和 Clean 关机，三台旧克隆仍为 Saved。见 `fresh004-built541.log`。保留构建成功页、原首装脚本和受限联网。

本次验证 U-99 的构建路径及 zsh 版本命令。成品镜像包记录、受管配置、插件实际加载和终端交互表现仍待核验。未执行 Fresh 完整检查、故障注入或 U-98 实际派发复验，未签收。

## D-146 · .541 Fresh 完整检查与 Workbench 终端补验

2026-12-27 17:09 至 17:10。仅继续 fresh-004 的 `C:\AISC-QA\install541-20261227164252`。复核受限联网及 55 条规则，构建后 Workbench 启动摘要五项均通过。关闭唯一工作台窗口，原脚本已到 `PAUSED before -Full`，即已通过 [来宾环境复核](../../../../../../../scripts/acceptance/vm/environment.ps1)，无 Workbench 进程，desktop-linux 引擎空闲。未再次首装。

核对了 [14 项入口](../../../../../../../scripts/acceptance/collect_evidence.py)，包括两项 Codex 故障及两条 [原生路由回放](../../../../../../../tests/integration/docker/replay_native_route.py) 内置的端口冲突、守护进程异常、回滚和模拟上游失败等场景。三线程，按镜像 ID 执行，一次性容器断网、禁止拉取、测试挂载只读。原报告只记录每个原生用例的总耗时和请求计数，单步耗时不能用总时长推算。

17:12 原脚本收到区分大小写的确认串，首次大小写不符时仍在等待，未执行测试。随后仅放行一次 `-Full`。先出现成品镜像核验容器，再出现三个并发的 `preview-qa` 容器。17:14 至 17:15 在来宾 Docker Desktop Inspect 抽查 `07d737e4897f` 的 `test_fallback[copy]` 和 `225272d05429` 的 `native/claude`，均为 `NetworkMode=none`、无端口映射、`AutoRemove=true`，`/qa/{container,config,accept,tests,site}` 全部为 `:ro`。复制用例日志提示临时目录中的 CODEX_HOME 无法创建 PATH 别名，回退结果按原报告核验。

17:17 抽查 `4de07f839f0c` 的 `native/codex`，相同的断网、只读和自动回收设置。套件结束后确认 Docker Desktop 容器列表为空，再启动 Workbench 做交互补验。未更换安装文件或镜像，未执行卸载、恢复或追加回放。

### .541 原始结果

通过基本控制台在来宾记事本核对 `C:\AISC-QA\install541-20261227164252\scenario\first.json` 和同目录 `guest.json`，原件留在 fresh-004。2026-12-27 17:12:04.447 至 17:19:05.884（UTC+8），共 421.437 秒。full 首测 **14/14 PASS**，`first_status=PASS`、`intervened=false`、`unmodified_pass=true`、`not_run=[]`。安装进程退出码 0，guest 的 Fresh 状态为 `PENDING`，符合 [来宾脚本](../../../../../../../scripts/acceptance/vm/guest.ps1) 安装和完整检查成功后的约定，不代表人工签收。

[候选](../../acceptance.md) 运行 52006932601-1，提交 `5ed28c57`，安装器、注册表、产品版本和清单身份匹配，Workbench SHA256 `c494554de839f4d6be19cd12cb181bd2463e02579c6b615b34d0aaccd81be1fc`。CLI 和资源包均为 0.3.2，artifact_verify PASS。镜像与构建结果一致，Claude Code 2.1.346、Codex 0.177.4、cc-switch 5.13.0、yazi 26.9.1、mihomo 1.19.33、zsh 5.9（Debian 5.9-4+b15）。

| full 首测 | 结果 | 用例总秒数与核对项 |
|---|---|---|
| Codex 和 manual 启动、删除默认项后启动 | 4/4 PASS | 19.59、25.66、19.48、23.78 |
| GitHub MCP 自定义、禁用和删除状态 | 2/2 PASS | 10.48、12.16 |
| Codex 安装锁占用、复制超时 | 2/2 PASS | 138.34、142.98，回退计时 120230、120030 ms，状态 71、72 |
| native/claude | PASS | 158.38，HTTP 完成 39/39 |
| native/codex | PASS | 201.11，HTTP 完成 41/41 |
| cold/fresh、implicit、single、empty | 4/4 PASS | 37.20、62.80、59.55、44.05 |

[U-98](u98.md) 两引擎均通过原生路由回放。[U-99](u99.md) 成品镜像与受管 zsh 检查通过。保留 .538、.539、.540 原始记录及此前所有诊断结果。

### 安装版终端补验

17:25 重新打开原工作区 `C:\Users\AiscQA\Documents\b1-541`，使用随包 CLI 0.3.2，启动预检 5/5 通过。初始窗口显示约 51 列，低于提示的 60 列，最大化后出现工作台教学和 shell 提示符。17:31 主开发在 T1 输入 `print $ZSH_VERSION AISC541` 并回车，基本控制台观察到 `5.9 AISC541`。输入中命令为绿色，参数为常规颜色。实际运行 zsh 5.9，未回退到 bash。

另记 [U-101](../../../../DECISION.md)。17:25 至 17:31 多次观察到工作区为「就绪」、T1 显示「启动中」。该标签能输入、执行并显示输出，未据此认定卡死。

17:32 在同一 T1 新行只输入 `pri`，未按回车。主开发确认「已看到灰色建议，保留画面」。基本控制台独立观察到前缀为红色，光标后的灰色建议为 `nt $ZSH_VERSION AISC541`，与上一条历史记录相符。完整命令 `print` 呈绿色。自动建议显示和语法高亮均通过。保留工作台、输入和现场，未接受或执行该建议。此时 T1 仍标示「启动中」。

17:33 宿主复核 fresh-004 持续 Running，Default Switch 网卡 Ok、IPv4 一条、55 条出站规则仍在，旧三台克隆均为 Saved。未执行 Recovery、卸载或批次签收。

## D-147 · fresh-004 同包桌面、Recovery 与双语核验

2026-12-27（UTC+8）。[裁定](../../../../DECISION.md) 限 D-146 的安装目录、镜像和原始报告。[U-101 隔离诊断](u101.md) 已复现初始标签未清除启动状态。主开发确认「确认，关闭 b1-541 并清理其临时运行环境」。通过工作台关闭该工作区，退出应用。来宾显示分辨率从 1024×768 调至 1920×1080，原探针视口保持 1580×960。未启用增强会话或共享。

只读光盘 `fresh004-d147.iso` 的 SHA256 为 `a00b39cdc54ce8651ba86a351df2d9dca3f034428fc4f2720367086e53d45426`。测试源码取自 `5ed28c57`，归档摘要 `d1a09fa3eb481f9116d577524847a470fbb500e9df445b41733eb31a6570b949`。主开发启动 `E:\desktop.cmd`。入口复核 UUID、控制台隔离、原来宾报告、14 项未干预的全套结果、安装器、程序及镜像，预检通过。使用来宾预置 Playwright 1.66.0 及候选源码，报告另存来宾 `C:\AISC-QA\d147-541`。

17:44:28 启动 DOM，17:46:13 启动 WebGL，两个 `desktop.json` 均为 PASS，进程退出 0，实际渲染器各自匹配，窗口可见，候选提交、镜像和安装器一致。每组 6/6，覆盖供应商面板、Bash 中启动 Codex 和 Claude、直接打开 Codex 和 Claude 标签及普通 Bash。17:47:23 进入独立 Recovery。

来宾原 `guest.ps1 -Scenario Recovery` 依次完成 DOM 和 WebGL，未走失败补跑分支。两份原始报告均为 PENDING，各 6/6，目标和实测渲染器一致，窗口可见，身份匹配。单次写入、重复写入和关闭前写入故障命中均为 1/2/2，两组均记录 clipboard=PASS、scroll=True、closed=True。复核期间，DOM 可见同一会话的连续输出与按键计数变化，第二轮结束切回 T4 时短暂显示窄窗提示。保留原始状态，任务连续性和缩放等由同包汇总入口另验。17:51:22 进入中文刷新检查。

宿主独立复核 `5ed28c57` 与当前工作树的验收脚本及两份用例无差异，加载本仓源码后执行 `python -B -m pytest -p no:cacheprovider -q tests/test_migration_acceptance.py tests/test_preview_acceptance.py`，隔离临时目录 112 passed。结果在宿主临时目录 `AISC-147-review-6138b6dac3664034bd36f2b3199a3b68/result.txt`。单独的汇总演练拒绝缺身份的合成样本。这两项均不代替来宾实测。

### U-102 · 双语刷新入口首测

中文 17:51:22、英文 17:52:10 分别启动。两个独立临时目录都弹出 `AISC_DATA_ROOT` 的「无法识别数据目录」。两次均退出 1，各有一条 `desktop/setup FAIL Error`，候选身份匹配。此处 visible=True 也可能来自错误对话框。两语言各四个官方刷新用例均未进入，无法据此判断 Claude 或 Codex 刷新逻辑。未点击对话框，未改安装包或来宾原始报告。17:52:57 正常到达收尾检查，Workbench 已退出、专用引擎无运行容器，Fresh 原件摘要未变。

[run.py](../../../../../../../scripts/acceptance/desktop/run.py#L52) 在显式临时数据根中预写 `config/settings.json`，仅含 schema_version 和 ui.language。[恢复识别逻辑](../../../../../../../workbench/src-tauri/src/recovery.rs#L129)检查非空目录，没有历史或引导记录时要有可识别的配置字段。该脚本缺少[默认设置](../../../../../../../workbench/src-tauri/src/settings.rs#L288)中的 `aisc_cli_path` 字段，且未设置 hostProxy.enabled。两组普通桌面和两组 Recovery 均从空数据目录启动，不触发此路径。应让验收材料符合既有归属识别规则，保留原有目录保护。

### D-147 · 来宾原始报告合并复核

主开发运行只读光盘 AISC_D147V 的 `audit.cmd`。介质 SHA256 `4b678cc04f5ec3073dfbc61896ae45b297beeec79ea8dd7a3de6314cb2df9e6f`，CI migration.json SHA256 `672a846c30a6d3642099d9d6a2b5a1b69a57a7dabb407944e53b6e12a39e3648`。未重跑现场用例。原 `candidate.py` 读取同包迁移、首次 full、可见桌面与两份恢复报告，未提供人工报告。两份官方刷新独立于该命令，另核对均为 setup FAIL，完整断言各 0/4。

| 入口 | Bash 启动 Codex | Codex 标签 | Bash 启动 Claude | Claude 标签 | Bash |
|---|---:|---:|---:|---:|---:|
| DOM | 5718 | 3912 | 3606 | 3432 | 2747 |
| WebGL | 3351 | 3506 | 3080 | 4268 | 3055 |
| Recovery DOM | 3353 | 3399 | 2823 | 3954 | 2986 |
| Recovery WebGL | 3635 | 3522 | 3089 | 3621 | 2648 |

上表为启动至按键响应的毫秒数，均低于 30000。恢复各有 start、auto、repeatBefore、manual、end 五个连续采样，按键计数 1、1、2、3、3，任务结束和剪贴板均通过。汇总复核会话身份、进度、渲染器、缩放、滚动和关闭，CI、full、desktop、recovery 均为 PASS。原报告未改，首测 PASS、干预 none 指 full。manual=NOT RUN、decision=PENDING、evidence=BLOCKED，退出 1。未签收。

来宾 `C:\AISC-QA\d147-review` 中留存 inputs.csv、merged.json 和 36 张截图的本地索引。控制台抄录两份摘要分别为 `6fd8fbdbe29d4abb130e4c5f6aee8a40299e00b6a45c37a1b2277df09840a6c6`、`fd480ca995245219f5c69147074b7d5b12b7350e53453d1ec3047b274a0d9968`。汇总前后源文件摘要无变化。

### D-147 · 截图复核

通过 fresh-004 本地静态索引分九页查看 36 张截图。普通桌面 12 张，恢复两组各 12 张。两种渲染器均能看到供应商面板、两处 Codex 的登录选项、两处 Claude 的信任提示以及 Bash 的 QA-READY 和 QA-INPUT。流式任务滚动、放大及恢复原比例后画面有内容。重复故障和关闭前均显示三个恢复操作，关闭后从五个标签减为四个并回到 Claude 的 T4，提示已消失。未见整屏空白。静态截图不能排除采样之间的短时重绘，亦不能代替人工签收。

两组 WebGL 的 providers 和 bash-codex 画面均可见 T1 的启动状态文字仍在，同时终端已输出提示符或 Codex 页面。切到新的 T2 后，T1 已无启动文字。作为 [U-101](u101.md) 的补充观察，未定位到渲染器差异。

## D-148 · U-102 双语临时配置修正和原包复验

2026-12-27（UTC+8）。[主开发裁定](../../../../DECISION.md) 限验收工具。实施工作树 `a223-u102/AISC`，分支 `2.2.3-b1-u102`，基点 `f8091695`。两种语言的临时配置交付测试先在真实 `run()` 写出后、启动进程前截断。首次均因缺 `aisc_cli_path` 失败，2 failed。仅按 Workbench 默认值补 `revision=0`、`aisc_cli_path=null`，2 passed。未调用真实引擎。范围门禁 `3c52609b1a41` 通过，Python 2460 passed、76 skipped、56 warnings、292 subtests passed。无 Rust 和前端改动，对应检查 N/A。[双线审查](../../remediation.md)无阻塞。实施提交 `72fb7104`，本地集成 `3b5dd3fa`。合入后运行临时设置、迁移和旧报告三份测试，共 114 passed。

只读光盘 AISC_D148，`fresh004-d148.iso` SHA256 `7f8438250c3c67de69d2db68e567697c3feafc37cbb72784704925cccc0d7c2e`。测试材料从已审查的 Git 树 `8225fa85cf8cfd210a57fd3b409cbedbd4366ddf` 导出，与本地集成提交的树相同。相较 .541 归档范围仅 `scripts/acceptance/desktop/run.py` 有改动。归档 SHA256 `f0c885b925b8362a85215e36acdd611428a1a2a2b69463f36f4ac5f255131f9b`。三件文件回读通过，在解包目录重跑两例均通过。使用 D-147 的原提交、安装器和镜像身份核对产品，测试工具修正独立记录，未重装或重跑故障。

本地集成后运行 Windows 全量门禁 `a2fa574ffe6d`，基于 `3b5dd3fa` 及四份在编验收记录，457 秒 PASS。Python 2460 passed、76 skipped、52 warnings、292 subtests passed，Rust 库 442 passed、5 ignored，Vitest 117 个文件 1115 passed。类型、vendor 完整性、计划一致性通过，保留既有孤立翻译键提示。范围门禁的日志、结果与证据已逐份核对并归档至 `.tools/worktree-archive/a223-u102/72fb7104779bd309dfd11da4b8e7a19cf81aca1e/3c52609b1a41`。

### D-148 · 实机复测结果

全量门禁提示 Python CLI 变更。单独对照候选 `5ed28c57` 至本地集成 `3b5dd3fa`，`src/aisc`、`container`、`packaging`、`workbench` 无差异，文档外只改了验收脚本和测试。沿用原安装器、CLI 和镜像。

主开发在 fresh-004 启动 `E:\refresh.cmd`。预检通过，D-147 两份失败与程序身份匹配。18:07:40 中文启动，18:10:12 英文启动。两轮均进入工作区，原临时目录识别阻塞已解除。两份报告均 visible=True、identity=OK，退出 1。结果分别在来宾 `C:\AISC-QA\d148-541\official-zh-CN\desktop.json` 与 `official-en-US\desktop.json`。控制台抄录 SHA256 依次为 `3310461600b977b475111fce1d9bafcf571dbe21950faf107fe9cb8521afb849`、`e753859392f4a55377c3e61139a14331cd7eb639ed09215da10bf7decf907b28`。

| 官方行 | 中文 | 英文 | 列表刷新和取消 | 确认后当前端模拟标记 | 另一端标记 |
|---|---|---|---|---|---|
| Claude default | FAIL | FAIL | 保留 | 20 秒内未清除 | 保留 |
| Claude claude-official | PASS | PASS | 保留 | 已清除 | 保留 |
| Codex default | PASS | PASS | 保留 | 已清除 | 保留 |
| Codex codex-official | PASS | PASS | 保留 | 已清除 | 保留 |

两组各 3/4。默认行和显式行单独准备，未把显式行成功算作默认行重试成功。U-102 的工具整改已实测，D-147 的两份 setup FAIL 原件保留。两项行为失败复现[既有 U-10](../../../../INTAKE.md)。[官方目标解析](../../../../../../../container/aisc-cc-provider#L3219) 仅对 Codex 重定向到当前官方行，Claude 的目标为显式行。[清除条件](../../../../../../../container/aisc-cc-provider#L3348) 还要求目标是当前行。该差异可解释 default 首次确认未清除的现象。按 D-11 留给第二批 04 R1 修复，未提前改产品。只测合成标记，没有使用真实账号，未覆盖完整登录隔离矩阵。

18:11:53 入口完成。Fresh、D-147 双语失败和 merged.json 原件摘要未变，Workbench 已退出、专用引擎空闲。18:12 宿主复核 Default Switch 正常、一个 IPv4、55 条限制规则。保留来宾 1920×1080 显示和受限联网，未卸载、重建、注入额外故障或签收。

## D-152 · fresh-005 与 internal.542

2026-12-27（UTC+8）· [D-150 构建及迁移](../../acceptance.md)复算完成后依[主开发裁定](../../../../DECISION.md)执行。日志位于 `F:\AISC-QA\Evidence`，前缀 fresh005-。

- 宿主预演核验 Clean 独立关机检查点、目标未占用、F 盘可用约 217 GiB。19:03:50 fresh-004 已 Saved，内存释放，保留 .541 两张光盘、原磁盘、网卡和 55 条规则。其余三台旧克隆保持 Saved。未操作基线启动或还原。
- 19:34:02 完成 Clean 导出与独立导入。磁盘 `F:\AISC-QA\fresh-005\guest\disks\windows-native.vhdx` 校验通过，无父盘、无共享。第 2 代、12 GiB 静态内存、6 个虚拟处理器、嵌套虚拟化、禁用自动启动与自动检查点。首次断网关机核验复现 U-96，克隆继承了基线 BIOS UUID。仅为此克隆分配新 UUID，19:34:14 回读与基线和旧克隆均不同。详见 clone、verify、bios。
- 19:34:24 将继承的 10 条规则补至 55 条。核对网关、宿主地址和直连网段，逐字段比对原规则，通过后连接 Default Switch。保留 DHCP、指定网关 DNS 和公网 TCP 80/443，继续限制宿主和内网访问。见 network。
- 介质绑定 `66e02ff0`、运行 52095072310 第 1 次，安装器及清单摘要再次匹配。首次 git archive 受本机自动换行影响，nsis-candidate.py 的 CRLF 与 Git 存储不符。保留 fresh005-checks-crlf.zip，仅对单次导出使用 core.autocrlf=false 后 6 份脚本与 Git 逐字节一致。光盘 `F:\AISC-QA\Media\fresh005-pre542.iso` SHA256 `d7ba630c096a5346d5abb4f5813ab5632ebaff6b18ada375d9d3b62a1cd55789`，五个文件回读一致。只含预检入口。见 preflight-host、iso、iso-readback。
- 19:35:01 启动。19:35:40 首次心跳正常、尚无 IPv4，19:35:59 再查网卡 Ok、IPv4 一条、55 条规则和光盘均匹配。已关闭增强会话选择框，来宾脚本另验基本控制台、身份、无重定向及独立引擎。见 boot、heartbeat。

### 来宾预检结果

19:41:26 主开发在 fresh-005 运行 D 盘 go.cmd，控制台核对至 19:42。来宾证据目录 `C:\AISC-QA\pre542-20261227194126`。按来宾屏幕结果记录，未导出个人数据或启用共享。

- UUID 为 `365FF35C-F46E-4108-822B-E1BF8B309214`，Session=Console，Redirection=none。基线及 fresh-001 至 fresh-004 的五个 UUID 均被拒绝。Debian HTTPS 200。19:41:46 宿主再次确认一条 IPv4 和 55 条 ACL。
- Docker 29.10.2，OS=linux，内核 6.18.58.1-microsoft-standard-WSL2，Busy=0、Images=0。
- `Readiness=READY Fresh=AUTH_REQUIRED`，最终 `Preflight OK 2.2.3-internal.542 Preflight. No changes.`。D-152 通过。未执行首装、构建、完整检查、卸载或故障注入。[U-101](u101.md) 仍待同包 DOM 和 WebGL 复验。

## D-153 · .542 简体中文首装及首次无缓存构建

2026-12-27（UTC+8）· [D-153](../../../../DECISION.md) 限定 fresh-005、2.2.3-internal.542、简体中文和 `C:\AISC Workbench`。授权记录提交 `829e345f` 与 [D-150 候选提交](../../acceptance.md) `66e02ff0` 非文档内容一致。核对主开发原话和正式授权，校验脚本在主检出及介质归档内均通过。

- 宿主生成首装材料时，首次拼接脚本产生语法错误，解析阶段终止，未在来宾执行。改用字面量替换后校验成功。对原脚本即将调用的 `-Full` 保留暂停保护，合成调用核实旧候选确认无效、仅向模拟目标转发。见 `F:\AISC-QA\Evidence\fresh005-guard153.log`。
- 19:48:42 将只读光盘 AISC_FRESH542 挂到 fresh-005，`F:\AISC-QA\Media\fresh005-install542.iso` SHA256 `45d0935c3d81abd47d0c1c338d0f664a87fb33fb1dde6a6d01b4aaf470b78e9d`。回读五份文件一致，匹配清单及安装器摘要。挂载前确认原介质、UUID、55 条规则和其他克隆状态。详见宿主 fresh005-install542、fresh005-install-iso、fresh005-install-disc 日志。

### 安装向导及首次启动

主开发运行 `D:\fresh.cmd` 并现场确认「已启动 fresh.cmd，确认由你接手 .542 向导、启动和无缓存构建」。来宾记录目录 `C:\AISC-QA\install542-20261227194946`。基本控制台无重定向，基线及四台旧克隆身份均被拒绝。来宾 Docker 29.10.2，Linux / WSL2，Busy=0、Images=0，Readiness=READY、Fresh=AUTH_REQUIRED，Preflight OK 2.2.3-internal.542。两次授权记录校验通过。

- 19:51 在向导选中文（简体），核对 `C:\AISC Workbench`。所需 421.6 MB，可用 120.7 GB。提示 PATH 已存在 Python312 下的 aisc.exe，安装程序跳过加入 PATH。提示中的 Scripts 与 aisc.exe 间仍显示两个反斜杠。未独立检查系统 PATH。
- 19:52 安装器显示成功，已检测到 Docker Desktop。保留启动 Workbench 和创建桌面快捷方式的默认选项。启动页确认本机、随包、CLI 0.3.2、Serve 4、资源匹配，展开路径为 `\\?\C:\AISC Workbench\aisc.exe`。仅记录界面观察，未把安装后逐文件检查计作通过。
- 19:54 选择 `C:\Users\AiscQA\Documents\b1-542`。Docker、工作区、网络、运行时冲突四项通过。镜像缺失 AISC_ERR_IMAGE_NOT_FOUND，启动禁用。确认本机 `super-claude:latest` 不存在，保持「不使用构建缓存」勾选，仅发起一次构建。准备阶段再次出现 `cc-switch not pinned; using the Dockerfile ARG fallback`，按 U-100 单列，未据此推断实际安装版本。

### D-153 首次无缓存构建结果

首次构建 **PASS**。Workbench 完成页显示 `super-claude:latest`、100%、耗时 863.7 秒，没有旧镜像需要清理。未再次发起构建，未手工换源、改动网络或干预安装包。以下为来宾界面观察，未导出完整日志。

- Docker 使用 desktop-linux 引擎。构建上下文 380.15 MB。日志 #8 中清华 Debian 源多项 HTTP 403，之后可见包解压和配置。未截获完整的源选择过程，不据此判定是哪一源恢复。第 346.9 秒出现 zsh-autosuggestions 0.7.0-1 的配置记录，第 382.4 秒打印 `zsh 5.9 (x86_64-debian-linux-gnu)`，该层第 382.8 秒完成。
- Claude Code 2.1.346、Codex CLI 0.177.4 与 versions.env 匹配。57/70 的 pip 更新出现域名解析重试提示，该层随后完成。后续到达镜像导出。未做插件交互或模型回放。
- Workbench 显示新镜像 ID `sha256:e79902e02dfe9a748afcfce23b82ed3c612c0d10343c563b55da68512b131a5f`。20:09 在来宾 Docker Desktop 的本地镜像详情交叉核对名称、短 ID `e79902e02dfe`、3.82 GB、103 层。未从该页面启动容器。
- 20:09:36 宿主复核 fresh-005 身份、运行状态、网卡 Ok、一条 IPv4、55 条网络限制、光盘及摘要一致。Clean 和基线保持关机，其他四台克隆均为 Saved。见 `F:\AISC-QA\Evidence\fresh005-built542.log`。
- 保留完成页和原首装脚本窗口，未在该窗口按回车。未执行 Fresh 的 `-Full`、故障注入、U-101 双渲染实机复验或签收。后续各按主开发裁定执行，保留首测。

## D-154 · .542 Fresh 完整检查与 U-101 可见桌面复验

2026-12-27（UTC+8）· [授权](../../../../DECISION.md) 只覆盖 fresh-005 上 D-153 的原安装版、镜像和首测目录。宿主 20:13 及 20:19 再次核对来宾身份、心跳、单网卡 IPv4 和 55 条限制规则。Clean、基线关机，fresh-001 至 fresh-004 均保持 Saved。见 `F:\AISC-QA\Evidence\fresh005-full542-host.log`。

- 20:14 构建完成页关闭，Docker、工作区、镜像、网络、运行时冲突五项通过。未启动 b1-542，关闭唯一工作台窗口，托盘无 Workbench。20:15 [原脚本](../../../../../../../scripts/acceptance/vm/guest.ps1) 已通过引擎空闲和进程退出复核，停在 `PAUSED before -Full`。主开发输入 `FULL-542` 后仅执行一次。
- [采集器](../../../../../../../scripts/acceptance/collect_evidence.py) 使用三线程，以镜像 ID 启动短期容器，禁止拉取。冷启动用例另有独立的临时工作卷。观察到三个并发的 preview-qa 容器。20:17 至 20:19 在来宾 Docker Desktop Inspect 抽查锁占用 `082d3f24b59e`、Claude 原生回放 `365b7a63053f`、Codex 原生回放 `e04269bce3e1`，均为 NetworkMode=none、无映射端口、AutoRemove=true，/qa 下 tests、site、container、config、accept 均只读。锁占用时临时 CODEX_HOME 有 PATH 别名警告。其余用例依据脚本和首测报告判读，未逐个截图。
- 复验材料由候选提交 `66e02ff0a243dd76bd2087adae189ffb73f33bac` 导出，含同次运行的迁移报告。宿主解析脚本、检查 Playwright 1.66.0 与原探针入口、复核候选身份、回读四份文件后在第二光驱挂载 AISC_D154，保留原 D 盘。ISO SHA256 `5c38f7541f29e5e0500fc945140edd2ec45e0a794761738235368956f53a6e4c`，见宿主 Evidence 下 fresh005-d154-iso.log 和 fresh005-d154-disc.log。入口要求原始完整 14 项首测通过、结果无干预，独立检查版本、摘要、镜像、基本会话和空闲状态。

### .542 原始结果与复验介质更正

20:23 末个验收容器已自动回收，Docker Desktop 列表为空。原首装入口正常返回 `C:\AISC-QA\install542-20261227194946`。20:24 在来宾核对 scenario 下 first.json、guest.json。full 首测 **14/14 PASS**，`first_status=PASS`、`unmodified_pass=true`，未缺项。该目录与 D-153 相同，未重跑。

| 项目 | 首测 | 各用例总耗时（秒） |
|---|---|---|
| Codex 启动、删除默认项后启动 | 2/2 PASS | 16.33、23.22 |
| manual 启动、删除默认项后启动 | 2/2 PASS | 15.74、22.83 |
| GitHub MCP 自定义、禁用和删除状态 | 2/2 PASS | 10.72、13.86 |
| Codex 安装锁占用、复制超时 | 2/2 PASS | 139.97、140.59 |
| native/claude、native/codex | 2/2 PASS | 161.12、232.11 |
| cold/fresh、implicit、single、empty | 4/4 PASS | 37.64、92.23、80.34、45.47 |

桌面复验前将 **来宾** 显示调为 1920×1080、100%，与 .541 对照一致。主开发启动 E 盘 desktop.cmd。首份临时光盘漏带 status.py 间接依赖的 scripts/plan-phase.py，完成来宾 Preflight 后在导入阶段报 FileNotFoundError。末行 Fresh cases mismatch 为包装脚本的通用报错，未进入用例集合比较。保留 `C:\AISC-QA\d154-542`，此时两组桌面均未启动。未修改产品或仓内验收器。

补齐同一候选提交的依赖，归档文件名对比仅新增 scripts/plan-phase.py。宿主独立临时目录用模拟报告验证原始用例集合及两次汇总入口，缺 Recovery 和人工报告时均正确拦截。模拟结果不作验收证据。20:25 重新核对来宾和两个光驱后仅更换第二光驱，AISC_D154B 的四个文件回读一致，ISO SHA256 `f1d1472cf520b2408fb60bcfb7fb95fb764fd3ceb6c28459ee62011070aeb070`。

### D-154B · 原报告复算与常规可见桌面

主开发在 fresh-005 启动 AISC_D154B 的 desktop.cmd。来宾 `C:\AISC-QA\d154b-542` 保存原报告摘要、Preflight、before.json 以及两组独立探针输出。初始复算与候选绑定通过，用户态安装报告仍为 Fresh PENDING，[候选汇总](../../../../../../../scripts/acceptance/candidate.py) 以 CI migration 的 fresh 字段、full 原件和其他套件分别判定。before.json 为 CI、fresh、automation PASS，desktop、recovery、manual NOT RUN，evidence BLOCKED（退出 1）。未将历史 .541 的通过项带入。

- 原始 first.json SHA256 `5ABEE159A303CB67279DCE433FC3D6AA0F58183A74BBEC7D91CC415072316DA4`，guest.json SHA256 `EB49E40E7B936ED6C6587CD5AAD41A8FB23B84F2C002B36EDD490F787A9566D5`。
- 20:25:59 开始 `python -B scripts/acceptance/desktop/run.py <安装目录> <原包> <新目录> --visible --renderer DOM`。退出 0，6/6 PASS，实际 DOM，窗口可见，身份匹配，WebView 错误 0。20:27 在 T2 创建前看到 T1 已显示 OpenAI Codex 0.177.4，标签无「启动中」。按 [探针顺序](../../../../../../../scripts/acceptance/desktop/probe.mjs) 记录 bash-codex、tab-codex、bash-claude、tab-claude、bash 从启动至响应耗时 5988、4994、4607、4425、4270 ms。供应商面板单独计为一项。

20:27:36 同入口改用 `--visible --renderer WebGL`，6/6 PASS，实际 WebGL，窗口可见，身份匹配，WebView 错误 0。上述五项耗时依次为 3638、3662、3361、4066、3024 ms。20:28 现场可见首个 shell 提示符时只有 T1，标签无「启动中」。两组均未开启 Recovery、写入异常或剪贴板测试。隐藏窗口未运行。

20:29 至 20:31 复核。主开发处理 Edge 首启后，逐页核对来宾 review.html 的 16 张截图，并打开 summary.txt 确认报告。两组均在创建 T2 前完成 [U-101 核对](u101.md)。两个 desktop.json 分别保存在 desktop-DOM、desktop-WebGL，inputs.csv 收录报告与截图摘要。汇总结束时已通过来宾空闲及输入文件摘要复核。宿主 20:29:34 再验两张光盘摘要、心跳和 55 条限制，通过。未更改网络和旧克隆。

- 原件汇总时间为 20:15:40 至 20:22:52。Claude、Codex 的 HTTP 分别完成 39/39 和 41/41，active 均为 0，各自的 42 和 43 均为 1/1，按[原判据](../../../../../../../scripts/acceptance/collect_evidence.py) 核对模型、上游和唯一性。总时长不能推断单步耗时。
- 镜像 ID 与 D-153 相同，版本为 Claude Code 2.1.346、Codex 0.177.4、cc-switch 5.13.0、yazi 26.9.1、mihomo 1.19.33、zsh 5.9（Debian 5.9-4+b15）。U-100 仍须核对构建时的解析和回退路径。
- merged.json 为 ci、fresh、automation、desktop PASS，recovery、manual NOT RUN，evidence BLOCKED。按原汇总规则退出 1，保留全部旧候选失败、此次首测及第一次介质错误。未执行卸载、恢复故障或签收。

## D-157 · fresh-005 原 .542 双 Recovery 与终端交互复验

2026-12-27（UTC+8）· [主开发裁定](../../../../DECISION.md)。沿用 D-153、D-154 的 `2.2.3-internal.542`、CLI 0.3.2、运行 `52095072310-1`、提交 `66e02ff0a243dd76bd2087adae189ffb73f33bac`、安装包 SHA256 `3a748638976766b60dd56c7d71167b02f2c49e8de947e5a7ee3c176b7c8a5a94` 和镜像 `e79902e02dfe`。宿主集成分支 `202fb988bf96d964c755bee016c7c0157e09e567`，开始时工作树干净，与候选提交的非文档部分一致。

20:48:44 和 20:50:38 核对虚拟机、磁盘、来宾 UUID、心跳、Default Switch 和 55 条访问限制。单网卡、一条 IPv4，网关及宿主和内网排除范围匹配。Clean 和基线关机，前四台克隆 Saved。原 D 盘不动，E 盘由 AISC_D154B 切换到 AISC_D157，保留原 ISO。新介质 `F:\AISC-QA\Media\fresh005-d157.iso` 的 SHA256 为 `920da70d5afb6cfabba059bf4665c644ff2b3c40e09391c5826ad3b6b25d83b8`。宿主用 tar.exe 从介质逐个回读四个文件，结果在 `F:\AISC-QA\Evidence\fresh005-d157-disc.log`。沿用 D-154B 的 qa.zip，核对压缩包内 guest.ps1、run.py、status.py、candidate.py 和 plan-phase.py 与候选提交一致。

宿主加载本仓 agent-env，核实 Python 导入自当前工作树 src。执行 `python -B -m pytest -q -p no:cacheprovider tests/test_verify_image.py tests/test_guest_acceptance.py tests/test_migration_acceptance.py tests/test_preview_acceptance.py`，138 passed，退出 0。汇总演练首次误用宿主临时脚本的相对目录，在读取 migration 前停止。更正路径后用临时样本复核三份、五份报告，Recovery 分别 NOT RUN、PASS，manual 均 NOT RUN，evidence 均 BLOCKED，符合预期。宿主演练不计入来宾结果。

20:52:14 复核两张光盘摘要、虚拟机心跳和网络限制，结果在宿主 `F:\AISC-QA\Evidence\fresh005-d157-host.log`。来宾入口为 AISC_D157 的 `E:\recovery.cmd`，目标证据目录 `C:\AISC-QA\d157-542`。截至准备完成时尚未观察到入口启动，以下实测另记。

### D-157 来宾执行

主开发反馈「已在 fresh-005 启动 recovery.cmd，请核对 DOM、WebGL Recovery 结果，严格按照 version-cycle 继续 AISC 2.2.3 Batch 1 验收。」20:54 通过基本控制台观察到两个命令窗口。前景一份显示 Fresh 首测通过，14 项，未干预，两份 SHA256 与 D-154 一致，随后在解压时遇到 `New-Item` 提示 `C:\AISC-QA\d157-542\AISC` 已存在。此窗口在启动 Recovery 前即停止。另一份已进入 D-157，保留两窗口，未删除目录、重启或追加回放。20:54:50 宿主复核原克隆、心跳、两张介质、55 条网络限制正常。

20:55 第一组临时工作台出现，启动时被命令窗口遮挡，经来宾任务栏将 Workbench 切到前台。20:56 观察到 T5 的「终端显示恢复失败」提示，伴随「重新加载终端」「复制诊断信息」「关闭标签」，对应重复故障测试。[原入口](../../../../../../../scripts/acceptance/vm/guest.ps1)按 DOM、WebGL 顺序运行。第一组关闭后，20:58 观察到第二组工作台重新启动。未对探针窗口输入。第二组也在 T5 显示三项恢复控件。20:59 两组可见窗口均已关闭，20:59:58 宿主复核虚拟机、心跳、网络隔离及光盘摘要通过。

21:01 通过来宾资源管理器打开 `C:\AISC-QA\d157-542\summary.txt`，核对 20:59:36 保存的 696 字节摘要。原件留在来宾，以下为基本控制台可见内容转录。两份 `desktop.json` 分别位于 `recovery\DOM`、`recovery\WebGL` 下。

```text
DOM PENDING 6/6 actual=DOM visible=True id=True errors=0
faults=1/2/2 clipboard=PASS scroll=True bottom=True closed=True ended=True
samples=5 keys=1,1,2,3,3 steps=13,93,97,342,344 scales=1.20000004768372,1
sha256=48720E0B45C0C9A3A5284F1304A827312D9D9853C0C4BD34C9975D32964B332C
WebGL PENDING 6/6 actual=WebGL visible=True id=True errors=0
faults=1/2/2 clipboard=PASS scroll=True bottom=True closed=True ended=True
samples=5 keys=1,1,2,3,3 steps=14,93,97,311,312 scales=1.20000004768372,1
sha256=BC944E33D2356D2C87C16BE5AB0B3D69EC7307F640ACFCE2A9754CE2AF8353E0
ci=PASS fresh=PASS auto=PASS desktop=PASS recovery=PASS manual=NOT RUN evidence=BLOCKED
Evidence=C:\AISC-QA\d157-542 20:59:36
```

按[原始报告生成逻辑](../../../../../../../scripts/acceptance/desktop/run.py)和[汇总判据](../../../../../../../scripts/acceptance/status.py)核对。单组原始状态 PENDING，合并 Recovery **PASS**。两组均为指定的实际渲染器，候选提交、安装器与镜像匹配，终端检查各 6/6，错误为 0。每组单次、重复、关闭前故障分别命中 1、2、2 次。自动恢复和手动重载前后五个采样点通过会话、进程、按键计数和输出连续性校验。滚动、回到底部、缩放、专用剪贴板、任务结束及主动关闭均通过。未读取剪贴板正文。

现场另核对 `before.csv`、`merged.json`、`inputs.csv` 及摘要均已生成，before.err、merged.err、recovery.err 均为 0 字节。D-157 入口仅在同包复算通过、原始输入摘要复核一致后写出 inputs.csv。CI、Fresh、自动化、可见桌面和 Recovery 均 PASS，manual 仍 NOT RUN。候选汇总按预期返回 1 和 BLOCKED，未写签收，未借用 .541 的结果。

原窗口末尾可见另有红字，未完整读出。介质脚本在写完 inputs.csv 并复查空闲后尝试新建 `Documents\b1-542`。D-153 已使用这个目录，本轮从安装版文件夹选择器再次确认它存在。收尾脚本遗漏了复用已有目录的处理，不能据此宣称整条包装脚本无错退出。保留已有目录、脚本和原件，未为此重测 Recovery。

### D-157 · 安装版交互前置

21:01–21:04 从桌面启动原 Workbench，显示本机随包 CLI 0.3.2、Serve 4、资源匹配。选择器指向 D-153 已有的 `C:\Users\AiscQA\Documents\b1-542`。Docker、工作区、镜像、网络、运行时冲突五项预检均通过，直接启动，无重建。工作区就绪，只有 T1，提示符可见，标签未残留「启动中」。等待该终端实际输入 `print $ZSH_VERSION AISC542` 后新行键入 `pri` 的观察结果。D-154 成品镜像中函数已加载，交互颜色及历史建议仍单独判定。

### D-157 · .542 安装版终端交互 PASS

2026-12-27 21:10（UTC+8），主开发在 fresh-005 的 `b1-542` 工作区 T1 完成输入并停在 `pri`。通过基本控制台核对 VM 标识 `7dec8b8f-c049-4e59-80a0-ef94d601024a`，沿用 D-153 安装版及 D-154 验证的镜像，未换包或重建。

| 复验项 | 同一 T1 的实际画面 | 判定 |
|---|---|---|
| 运行版本 | `print $ZSH_VERSION AISC542` 输出 `5.9 AISC542`，与镜像实测版本一致。窗口标题显示 Bash，版本依据为终端实际输出 | PASS |
| 语法高亮 | 首行完整的 `print` 为绿色，下一行尚未补全的 `pri` 为红色 | PASS |
| 历史自动建议 | `pri` 后出现灰色 `nt $ZSH_VERSION AISC542`，拼接后逐字匹配上一条输入 | PASS |

保留输入，未接受建议或执行第二行。T1 标签无「启动中」残留。21:10:21 宿主复核来宾运行中，受限联网、55 条 ACL 和两张只读介质核验通过，Clean 关机，前四台克隆保持保存状态。宿主记录见 `F:\AISC-QA\Evidence\fresh005-d157-host.log`。交互结论来自控制台观察。

## 当前环境与退役记录

2026-12-28 · [D-198](../../../../DECISION.md#d-198--hyper-v-验收克隆退役与中间副本清理) · Clean 母机关机，fresh-005（.542）已保存，p04-001 运行中。Clean、D187-Desktop-clean、D188-Preserve-2.1.19 三个检查点及现用磁盘链、三份已挂载介质路径均已复核。宿主 Evidence 目录保留 341 个文件。

先清理六份独立导出，释放 203.67 GiB。再按 VM ID、目录、Saved 状态、检查点和磁盘引用逐台核对，退役 fresh-001 至 fresh-004，另释放 201.35 GiB。F 盘可用空间由 34.65 GiB 增至 439.67 GiB。四台旧机及其保存状态已移除，未保全的来宾专有原件随盘删除，包括 .539 和 .541 部分报告。以下来宾路径和现场均为历史记录，原始结论、失败、摘要及宿主记录保留。
