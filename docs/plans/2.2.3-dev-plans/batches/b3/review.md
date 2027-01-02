# Batch 3 · 双线审查

[D-217](../../DECISION.md) 指定审查基点 `e89ef061`。首次审查至 `f468860f`，60 个提交、142 个文件，未跟踪文件为 0。按 `git diff --merge-base e89ef061`、`git ls-files --others --exclude-standard`、`git log e89ef061..HEAD --oneline`，由两名独立审查者分别检查仓库规范和 [#194](https://github.com/Wifabric/AISC/issues/194)、[#195 至 #210](TICKETS.md) 的要求。下列行号均绑定首审快照。首审结论保留，后续复核另记。

## Standards

首审 FAIL。五项规范问题和三项维护建议。依据 [编码标准](../../../../../CODING_STANDARDS.md)、[隐藏依赖](../../../../agents/hidden-dependencies.md)、[开发验证](../../../../agents/dev-test.md)、项目地图、ADR 及仓库指引。未将完整安装验收及 U-118 交付禁令作为违规。

| 编号 | 首审发现 | 核验要求 |
|---|---|---|
| H1 高 | `src/aisc/application/runtime.py:2178` 在 `mounted != enabled or managed` 时替换容器。`test_runtime_authority.py:94` 要求换 ID，前端只在挂载变化时提示。配置不变也可能静默丢失可写层。违反编码标准第 28 行及 2.2.2 D-25 | 复用同一容器，检查新授权、旧身份失效和可写层标记 |
| H2 高 | `tray.rs:47–50,94` 只通知一窗，`workspaces.ts:385,417` 提交该窗目标，`session.rs:1155` 未收齐其他窗口的临时环境。退出提示与清理行为不符。违反第 17–19、29 行和 runtime-lifecycle-ux 默认关闭清理约定 | 一次确认，按机器和运行时去重，双窗取消、确认及残留对照 |
| H3 中 | `container/aisc-extensions-adapter:1872–1887` 只试三个固定路径，遗漏唯一嵌套后缀及连字符、下划线别名。违反第 17–19 行、隐藏依赖第 24 行和 2.1.18 F7 | 复用归档匹配逻辑，歧义拒绝，不额外下载 |
| H4 中 | `recordContent.test.ts:16,48`、`onboarding.test.ts:264`、`SettingsForm.test.ts:47,122`、`managed_download_peer.py` 分别替换 IPC、预检或 Docker 分发，工单缺少与真实路径的逐项对应。见第 23 行 | T03、04、06、07、08 分列模拟边界及实测 |
| H5 中 | `SettingsForm.vue:1020–1054`、`ProxyNodes.vue:314–325`、`OnboardingWizard.vue:478–529` 缺窄面板、最长翻译和同前缀长名称的几何与操作证据。见第 29 行。尚未证实遮挡 | 用真实渲染检查可达性与点击 |
| J1 判断 | 可能重复代码。`runtime.rs:1810,1853,1906` 重复 `inspect_on_target` 和身份核验，`runtime.py:2066,2276` 重复 `_revoke_host` 与目标选择 | 评估按层复用校验 |
| J2 判断 | 可能重复代码。`host_proxy/windows.rs:41,72` 重复 `Vec::<u32>::new()`、缓冲重试与表遍历 | 评估共享表读取和边界检查 |
| J3 判断 | 可能存在数据簇。`host_commands.py:28` 和 `host_restart.py:12` 同时传入 `engine, registry, authority, audit, business, ping, original, identities, keys` | 评估测试上下文对象 |

本线共 8 项。风险最高的是 H1 可写层丢失。

## Spec

首审 FAIL。四项实现偏差、三项交付或验证缺口及一项超出原范围的改变。按[确认规格](SPEC.md)和 D-212 至 D-223 评审。Batch 4 用户选点和热加载、Preview 安装版及正式资源分发未计入缺陷。

| 编号 | 规格原文及首审发现 | 核验要求 |
|---|---|---|
| S1 高 | 第 77 行「复核工作区、运行时和当前容器，重新授权并确认通道可用」。`workspaceRuntime.ts:612–619,1201–1205` 生成新 ID 并跳过协调，`runtime.py:542,589–599` 会拒绝后台已恢复的同目录项目。T14 用原 ID 和临时作用域，未覆盖 | 复核本机登记，分别验证向导和常规重新打开项目 |
| S2 高 | 第 57、70 行「必要本地控制保持直连」「保留必要控制通信与终端标签」。`runtime.rs:1752–1758` 仍下发本地 host-tools MCP，`aisc-workspace-forward:30–49,60` 只放行通道，阻断已启用控制。Shell 可用不能证明 MCP 连通 | 只允许已核实的本机端点，分别测正常和中断 |
| S3 中 | 第 65 行「回环不可达显示不兼容」。`workspace.rs:208` 的分类被 `private.rs:215,234` 改为通用拒绝 | 固定脱敏错误传递至 UI |
| S4 中 | 第 29、76 行「各窗口显示同一实例的真实状态」「关联工作区继续显示中断」。`ProxyNodes.vue:158–179,320–325` 可能沿用其他窗口停用前的状态，或丢失 stale 状态 | 同步刷新并区分核心状态与通道断线 |
| S5 高 | 第 57 行「显式接入 Workbench 更新、订阅、扩展、技能、内嵌外部资源、常驻受管 CLI 和下载子进程」。`extension_downloads.rs:137–168` 拒绝插件安装、更新、搜索、更新检查及模块步骤 | 明确受管覆盖边界，无静默回退 |
| S6 高 | T14「贯通生产向导和工作区启动到真实容器」。`lib.rs:142–144`、`host_proxy.rs:75–78,104–110,120–127` 默认无出口，`private.rs:415–416,432` 需要解析器。受控入口仅测试编译可用，缺真实应用装配 | 开发验证不引入默认用户出口 |
| S7 中 | 第 90 行「用无 Docker 的 Windows 环境核对首次启用，再从多窗口和重启验证真实进程归属」。T06「在实际 WebView 渲染入口观测内嵌外部资源」。T03、04、06、12、16 证据保留桌面缺项 | 分列无 Docker、多窗口、托盘、WebView2 和真实标签 |
| S8 低 | 第 17、81 行「恢复启用前的网络方式」「保留已验证的旧操作」。`serve.rs:926–935` 对所有扩展指令停用重试，影响普通只读操作 | 安全读取与下载、写入分开验证 |

本线共 8 项。S1 存量恢复、S2 控制连续性、S5 下载覆盖及 S6 实际装配均为高风险。

首审合计 Standards 8 项，最高风险为 H1。Spec 8 项，最高风险为 S1、S2、S5、S6。
