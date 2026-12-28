# T14 · 终端显示故障后保留原任务

2026-12-28 · [工单 #190](../../owners/wangyuncepu/tickets/T14.md) · [SPEC C](../../SPEC.md#c--06-终端滚动恢复与标签联验) · 工单分支 `2.2.3-b2-t14`，基点 `313bb8022788af778550e626d66990da468e8f87`。本记录和测试同一提交。只改开发验证，未发现需要修改产品的故障。

## 复验入口与边界

Windows x64，Node 22.24.0，Playwright 1.66.0 无头 Chromium，xterm 6.0.0，允许 SwiftShader。每组使用独立页面、860 × 400 CSS 像素容器、真实 [Terminal.vue](../../../../../../../workbench/src/features/terminal/Terminal.vue)、Pinia 和 xterm。模拟 Tauri IPC，按 [T13](../T13/README.md) 读屏，依可见 DOM 行或有效 WebGL2 上下文识别渲染器。故障限测试页当前终端及同一宿主节点的重建视图。每项清除注入，结束关闭页面。

```powershell
. ./scripts/agent-env.ps1
node --test scripts/acceptance/desktop/screen.test.mjs
Set-Location workbench
npm run build
npm run test:protocol
node src/features/terminal/__tests__/recovery.mjs --pty
```

- 默认 [组件回归](../../../../../../../workbench/src/features/terminal/__tests__/recoveryMatrix.mjs) 由 test:protocol 调用，使用 100 ms 合成计数器，SID、PID、任务标识均为夹具。保留原有窄布局中英文操作及解析部分回包后超时对照。
- `--pty` 每组启动独立 Linux 伪终端。Docker 29.10.1，`super-claude:latest`（`ef2baa4dbfbf`），禁网、禁止拉取、自动删除，仅只读挂载 [stream.py](../../../../../../../scripts/acceptance/desktop/stream.py)。脚本读取实际 SID、PID，任务标识来自随机测试会话 ID。输出送至组件流，真实 xterm 回包经模拟 IPC 写回该任务。结束发 q，两组进程均正常退出。
- 以故障前屏幕为基准，每次恢复须连续读到递增计数，SID、PID、任务标识一致，无会话重开、关闭或写错目标。ANSI 和私有模式的查询各仅收到一次正确回包。失败提示出现后再送入五批输出，提示仍在且命中次数不增加，才解除故障并点击重载。

## 首测与复测

保留 [T13 历史失败与对照](../T13/README.md#开发侧实测)。DOM、WebGL 单次下滚后 450 ms 均未追上移动底部，后续连续滚动对照独立留存。与显示故障分别判断。

本轮先红。原窄屏夹具没有递增计数，DOM 初测失败。接入计数后，通用 .terminal 选择器同时命中组件和 xterm，改按故障属性读值。未注入超时时等待提示 25 秒失败，刷新与重建尚无对应注入，WebGL 未丢上下文时等待 DOM 回退超时。用合成计数冒充 PTY 会被随机任务标识断言拒绝。并行检查曾遇 Vite 5173 端口占用，测试服务器改为在回环地址选择空闲端口。

接入隔离 PTY 后首次全程通过。DOM 计数从 2 增至 245，WebGL 从 2 增至 253，降级后到 289。加验五批输出和渲染器降级事件后复测如下。数字为同一任务的屏幕计数，按实测顺序列出。

| 操作与预期 | DOM | WebGL |
|---|---|---|
| F01 单次写异常，自动重建，无需操作 | 2→6 | 2→8 |
| F02 持续写异常，两次命中后停在 write-error | 6→15 | 8→19 |
| F04 聚焦刷新抛错一次，自动恢复 | 15→19 | 19→25 |
| F05 写异常后新视图打开失败，停在 rebuild-error | 19→28 | 25→36 |
| F03 两次写入不返回完成回调，明确识别 write-timeout | 28→238，20062 ms | 36→253，20508 ms |
| F06 WEBGL_lose_context 使实际上下文丢失 | 不适用 | 253→289，收到一次 fallback_to_dom，读到可见 DOM 行 |
| F07 在 F02、F05、F03 后解除故障并手动重载 | 3/3 | 3/3 |

F06 的 DOM 降级单列，未计为继续使用 WebGL。自动恢复通过视图更替和计数确认。失败时界面提示终端显示恢复失败，提供重载、复制诊断及关闭入口，具体错误枚举按 data-display-failure 核对。

## 检查与缺项

读屏探针 17/17，默认合成矩阵和 PTY 矩阵各通过 DOM 六项、WebGL 七项。生产构建与 test:protocol 通过。构建保留动态导入及大分块警告。

`pwsh -NoProfile -File scripts/agent-gates.ps1 -Scoped -Base 313bb8022788af778550e626d66990da468e8f87` 首测 `9d334f563ffc` FAIL。Python 2640 通过，76 跳过，2 项预期失败。Vitest 1125 通过，T01 的 ccSwitchUiTab.test.ts 第 502 行三项首次刷新回归超过 5000 ms，分别为 Claude 默认和显式官方英文、Codex 默认中文。相同环境单跑该组 `-t "reaches login guidance on first confirmation"` 8/8 通过。复测只设置本进程 `$env:VITEST_MAX_WORKERS=3` 降低并发，保留全部用例和原超时。jsdom 的 Canvas 提示保留在日志中。

范围门禁复测 `eb32f416f593` PASS。Python 2640 通过，76 跳过，2 项预期失败，298 个子测试通过。Vitest 118 个文件共 1128 项全部通过，vue-tsc 与计划一致性通过。既有 i18n 孤立键为非阻断提示，无 Rust 改动，Cargo 不适用。门禁后仅补录本段结果，另验暂存差异和计划一致性。

未运行安装版、虚拟机、真实 Tauri IPC、硬件 GPU 或系统剪贴板。F08–F12 由 T15 承接。Preview V11、V12 仍需获授权的隔离来宾按同一候选分渲染器做三轮实测，保留原始失败、复测及主开发手测。
