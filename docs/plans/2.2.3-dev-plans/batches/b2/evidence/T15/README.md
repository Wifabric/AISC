# T15 · 标签隔离、退出与诊断脱敏

2026-12-28 · [工单 #191](../../owners/wangyuncepu/tickets/T15.md) · [SPEC C](../../SPEC.md#c--06-终端滚动恢复与标签联验) · 分支 `2.2.3-b2-t15`，基点 `7713cd6804c186428108db7c6fe02181da49a655`，测试和本记录同一提交。Workbench 版本取自 tauri.conf.json，实测为 2.2.2。仅修改开发测试。

## 开发侧复验

Windows x64，Node 22.24.0，Playwright 无头 Chromium，启用 SwiftShader。继承 [T14](../T14/README.md) 的原任务计数、模式回包与恢复探针。新增 [标签联验](../../../../../../../workbench/src/features/terminal/__tests__/recoveryTabs.mjs) 在独立测试页挂载实际 TabBar、PaneTree、Terminal 和 Pinia。模拟 Tauri IPC，按会话分发输出，记录打开次数和关闭目标。按可见 DOM 行或有效 WebGL 上下文核对渲染器。故障仅在测试页目标终端及其重建视图有效。

```powershell
. ./scripts/agent-env.ps1
node --test scripts/acceptance/desktop/screen.test.mjs
Set-Location workbench
npm run build
npm run test:protocol
node src/features/terminal/__tests__/recovery.mjs --pty
```

默认快速层使用合成计数和退出事件。加 `--pty` 在 Docker 29.10.1 上执行断网、禁止拉取、自动删除的 Linux 容器，镜像 super-claude:latest（ef2baa4dbfbf）。原任务沿用只读挂载 stream.py，中文长输出对照无挂载。每次按顺序核对真实 PTY 子进程正常退出 0、指定退出 7、逐行匹配中文 1 至 40000 和末尾 END=42，在 xterm 发送 Ctrl+C，按进程退出码生成退出事件。

## 首测

- F09 初测按键后仍为 0。修正合成计数器，按 Tauri 写入统计，实测 1。真实 PTY 以进程回显为准。
- F11 原替身只记录复制动作，字段核验结果缺失。补齐合成敏感标记和复制边界检查。替身只返回核验结果。
- F10 初测缺多标签视图。接线后先后遇到缺默认标签设置、读屏对象跨探针失效、历史行不足、鼠标点击后尚无焦点。补 UI 配置、单独保留右侧读屏会话、预填 80 行并确认输入焦点。F08 原替身缺关闭目标，F12 原夹具缺卸载入口。退出对照初测缺保留标签入口和 Linux 过程，分别补齐后 DOM 首测通过。
- 普通进程自行退出按既有约定自动关页。D-93 的已退出未关页通过模拟 Claude 原会话重连后非零退出产生，使用真实会话通道回调，核对末屏、退出状态和再聚焦行为。真实引擎供应商验证归 04 和 T16。
## 复测及结论

读屏探针 17/17 通过，生产构建、test:protocol 和 --pty 通过。构建保留动态导入与大分块提示。并行运行时 Vite 遇 5173 被占用，自动另选回环端口。下表记录真实 PTY 运行及同轮标签组件结果。单独复跑标签联验时，两种渲染器再次通过长输出和中断。

| 场景与判据 | DOM | WebGL |
|---|---|---|
| F08 连续写故障后点击关闭，只有目标会话收到关闭请求，分屏继续输出 | 目标关闭 1 次，右侧底部 69→71 | 同左 |
| F09 自动恢复后按 k，原任务收到一次，后续显示重建无重复 | 计数 2→7→11，按键 1，后续到 248 | 计数 2→9→12，按键 1，后续到 259 |
| F10 后台恢复不抢焦点，右侧收到一次输入，左侧恢复不改变右侧历史内容 | 视口 65→65，底部 68→69 | 同左 |
| F10 第二工作区继续输出，输入仅到目标，返回时原会话仍在 | 输出 5→6，打开总数仍为 4 | 同左 |
| F10 Linux 对照与已退出未关页 | 40000 行逐行匹配，0、7、130，切回末屏仍有 END=42 和 code 130，无重启 | 同左 |
| F11 复制边界严格核对 version、renderer、error 的字段和值，无合成标记 | 通过 | 通过 |
| F12 无故障提示、注入还原、卸载后无 xterm 节点 | window 的 resize 和 focus 共 9→0，document 的 visibilitychange 3→0 | 同左 |

F09 同时核对 SID、PID 和测试标识未变，ANSI 与私有模式查询各收到一次回包。F06 WebGL 丢失上下文后降为 DOM，计数 259→295，单独记录。各场景关闭独立页面。未发现需调整产品的缺陷。

## 门禁和缺项

`$env:VITEST_MAX_WORKERS='3'`，运行 `pwsh -NoProfile -File scripts/agent-gates.ps1 -Scoped -Base 7713cd6804c186428108db7c6fe02181da49a655`。门禁 `194317539228` 首次 PASS，Vitest 118 文件 1131 项通过，vue-tsc 与计划一致性通过。jsdom Canvas 提示与既有 i18n 孤立键非阻断。未改 Python 或 Rust 生产目录，门禁未选 pytest 与 Cargo。门禁后仅补录本段和复测结果，另验暂存差异和计划一致性。

未运行安装版、真实 Tauri IPC、系统剪贴板、物理按键或硬件 GPU。Preview V11、V12 需在授权隔离来宾用同一候选对 DOM、WebGL 各跑三轮，核对真实窗口、实际渲染器、系统剪贴板和主开发手测。P01 的输入体验另按 V11、V14 补验。
