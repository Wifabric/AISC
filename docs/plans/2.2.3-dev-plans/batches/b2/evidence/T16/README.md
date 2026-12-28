# T16 · 供应商重连和终端连续性

2026-12-28 · [#192](../../owners/wangyuncepu/tickets/T16.md) · [SPEC A、C](../../SPEC.md) · D-38、39、93、166、195。分支 `2.2.3-b2-t16`，基点 `33c907defe56e525ed5909be6b233d68f86fcc29`，版本文件 Workbench 2.2.2、CLI 0.3.2。仅测试和本记录。

Windows x64，Node 22.24.0、Python 3.12.7、Docker Desktop Linux 29.10.1。两个独立的 `super-claude:latest`（ef2baa4dbfbf）断网一次性容器，各有独立工作区、运行时、历史、cc-switch 5.13.0、Claude Code 2.1.346、Codex 0.177.4。只读挂载 Linux 工具、适配器和测试材料。身份、消息和上游均为合成数据。未使用虚拟机、日常容器或真实凭据。

```powershell
. ./scripts/agent-env.ps1
$env:AISC_RESUME_BUNDLE = $bundle
Set-Location workbench
node src/features/terminal/__tests__/resumeView.mjs
node src/features/terminal/__tests__/nativeContinuity.mjs
node src/features/terminal/__tests__/recovery.mjs --pty
```

`$bundle` 指向随包 Linux x64 下载目录。独立运行上述入口，范围门禁本身不运行此项。

## 开发侧接线

[测试页](../../../../../../../workbench/src/features/terminal/__tests__/nativeContinuity.html)在无头 Chromium 挂载 Vue、Pinia、TabBar、PaneTree、Terminal 和 CcSwitchUiTab。[场景](../../../../../../../workbench/src/features/terminal/__tests__/nativeContinuity.mjs)点击标签和供应商卡片、向 xterm 输入。沿用 [T05](../T05/README.md) 真实包装器、供应商适配器和本地 HTTP/TLS 上游。独立 [PTY 桥](../../../../../../../tests/integration/docker/native_continuity.py)在启动、调整窗口、读写、终止和重开时操作真实进程。接收方按带工具的用户轮标记单独计数，核对身份、次序、原生对话及实际进程。

替代层为 Tauri 传输、对话框、历史预检和登录状态。部分恢复时仅在测试页对指定两次 open_session 分别模拟拒绝和退出 7，后者构造已退出未关标签。显示异常使用 [T15](../T15/README.md) 的 CDP 单次写故障。常规正常退出由 PTY 等待实际子进程，按既有约定自行关页。

## 首测

- 原 [T15 标签夹具](../../../../../../../workbench/src/features/terminal/__tests__/recoveryTabs.html)初始只有 Bash，Claude 标签数为 0。接入 PTY 后单轮成功，末行断言先因仅有短回复失败，改为长回复后通过。初始双引擎数据库在启用统一历史后才准备 Codex 默认项，临时配置遭密钥检查拒绝。对齐 T05，先准备 Codex 默认项再启用统一历史，未放宽认证判据。
- 首轮诊断遇到并发端口占用、分屏抢在异步开页前、选择器名称含空格、切换工作区后旧启动提示移出视口。允许回环端口自动选择，等候初始会话，上屏就绪仅针对每个 PTY 的首次输入。保留后续逐轮回复与进程断言。
- 实际产品基线下，Claude 空闲三会话确认切至官方，选择器已显示部分失败和新供应商，成功标签仍停在旧进程退出 143。等候 30 秒未见新首屏。独立[快速复现](../../../../../../../workbench/src/features/terminal/__tests__/resumeView.mjs)在分屏左侧旧 PTY 写两段，新 PTY 写一段，SID 已变化却仍显示旧输出和 user_close。右侧不变且继续显示新输出。重连时 workspaceRuntime 在原 pane 下把 streamCursor 归零，而既有 Terminal 实例继续按旧 consumed 计算新输出起点。仅在 Vite 进程内让终端视图随 PTY ID 更新，左侧立即可见 NEW-A，右侧 DOM 节点保留。

## U-115 对照与复测

临时对照仅在浏览器测试进程内替换 PaneTree 的 Terminal 视图标识，未替换接收方或引擎。Codex 首次复测在输入及切换面板时先后出现等待接收和等待切换超时，保留失败。待标签聚焦及供应商卡片过渡完成后再操作。整轮对照中，两工作区每个编号的工具请求均实收一次，未见身份串用。临时对照共通过两轮，第二轮额外核对部分失败重试前后打开尝试次数从 10 增至 11，Bash 计数 2 → 584。仅作定位对照。

| 位置 | 实收顺序与终端结果 |
|---|---|
| 主工作区 Claude 分屏左侧 | a 11、19、12，官方 13，b 14，热切 a 15，显示恢复 a 16 |
| 主工作区 Claude 其他标签 | a 31，官方重开失败后只重试本标签，官方 32，b 33。另一标签 a 41，模拟重连后退出 7，保留末屏和状态 |
| 主工作区 Codex | a 21、29、22，官方 23，b 24，热切 a 25，显示恢复 a 26 |
| 第二工作区 | Claude a 51、52，Codex a 61、62，切回后仍为各自原进程和对话 |
| 主工作区 Bash | 分屏右侧运行 Bash 递增计数器，保持原 PTY 和 PID |

每个首轮回复 200 行中文，检查可见中文末行、唯一回复标记及原生空闲。19、29 两次由测试上游发送首个 SSE 事件后保持等待，分别在忙碌时点选官方。须提示并保持 a，核对无写入，xterm Ctrl+C 后上游观测连接取消，12、22 由原进程完成。空闲互切分别确认 3、2、1、1 条对话。确认重连换 SID 和 PID，保留原生 ID。第三方热切和单次写故障后仍为原 SID、PID 和原生 ID。显示恢复重新创建 xterm，实收仍各一次。总打开尝试 15 次，供应商写入 6 次。最后向 Codex、Claude 发 /exit，包装器记录与子进程均为 0，两个对应窗格自行关闭。

## Linux 对照和缺项

原基线重跑 T15 的 recovery.mjs --pty，通过 DOM 和 WebGL 两组 Linux PTY 对照。两组中文 1 至 40000 逐行匹配，固定末标 END=42，实际正常退出 0、指定退出 7、中断退出 130。对照与本次双引擎的交互中断、正常退出分列。真实引擎测试只覆盖 DOM。未执行引擎异常断开、安装版、物理按键、真实 Tauri IPC 或主开发手测。Preview V06、V11、V12 负责双语、渲染器完整轮次与安装版，P01 交互体验另见 V14。保留 [Batch 1 T01](../../../b1/owners/wangyuncepu/tickets/T01.md) 和 U-112 的未签收状态。

## 交付状态

U-115 待裁，产品未改。原分支重连后新输出不可见，验收仍为 FAIL。临时测试入口均已清除。

## 范围门禁与集成复验

测试提交 `df5237f2c45f302d5b07a75762b988e4328f4e00`。在本树设置 `$env:VITEST_MAX_WORKERS='3'`，执行 `pwsh -NoProfile -File scripts/agent-gates.ps1 -Scoped -Base 33c907defe56e525ed5909be6b233d68f86fcc29`。

- `10feedeb01b4` 首轮 FAIL。Python、Vitest、类型检查通过。四个新测试文件未暂存，计划检查不能从 Git 索引解析对应链接。暂存后单跑计划检查通过。按 T07 调度入口要求增加末行成功标志，只有所有断言通过且两个容器正常结束才打印。
- `1aa70739464f` 重跑 PASS，382.39 秒。Python 2691 通过、76 跳过、2 项预期失败、298 个子测试通过。Vitest 118 文件 1147 项通过，另 1 文件 2 项跳过。vue-tsc 和计划检查通过。保留既有 jsdom Canvas 提示和孤立翻译键。范围未选 Cargo。
- 合入 `4b0906698d0e5bee57f8bce10367a486f57616ac` 得 `f4ea7bb6b86496f122ad73539f9b6ae48781dd1a`。快速复现仍为 FAIL，NEW-A 等待 1500 ms 未见，临时视图标识对照 PASS。完整脚本第一次复跑在页面初始化时超时，未开始会话。重跑两引擎均通过忙碌阻止和中断，再次切至 Claude 官方时已显示实际供应商与部分失败提示，脚本先检查模拟退出标签，可见 code 7，但未见新 PTY 首段 FIXTURE EXIT，30 秒超时，仍为 FAIL。临时对照下 18 + 4 个带标记请求按表实收，双引擎中断、退出和显示恢复通过，Bash 计数 1 → 595，脚本最后输出 `native continuity PASS`。诊断过程中未改产品文件，结束后删除临时测试入口。
- 范围门禁通过只证明所选自动检查通过。独立运行的两个 T16 场景因 [U-115](../../../../DECISION.md) 失败。门禁后只补录本段证据，单独执行差异检查与计划一致性检查。
