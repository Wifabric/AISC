# T06 · 旧 Codex 对话保护和摘录另开

2026-12-28 · [#182](../../owners/wangyuncepu/tickets/T06.md) · [SPEC A](../../SPEC.md) · D-39、41、195、200。分支 `2.2.3-b2-t06`，基点 `33c907defe56e525ed5909be6b233d68f86fcc29`，代码与回放提交 `2278db1a722c89f45e76a3123c2518d70477954b`。Windows x64、Python 3.12.7、Node 22.24.0、Docker Desktop 29.10.1。版本文件沿用 Workbench 2.2.2、CLI 0.3.2。断网的一次性 Linux 容器，随包 Codex 0.177.4、Claude Code 2.1.346、cc-switch 5.13.0，合成登录、密钥、对话及本地模拟上游。

## 首测

- [Workbench 选择器](../../../../../../../workbench/src/features/ccswitch/__tests__/ccSwitchUiTab.test.ts) 从活动旧官方标签切向第三方，预期解释不能直接恢复并提供摘录选择。首测无选择器。接入后取消保持原标签、原供应商，不读历史、不关闭会话。再把同 ID 的目的地址换掉，首测仍尝试关闭会话，增加确认时重验后阻止操作。
- 真实旧官方记录创建于统一历史启用前。单独调用 [原生拒绝对照](../../../../../../../tests/integration/docker/replay_native_switch.py) 的 `refuse_legacy`，确认 `thread/resume` 从 openai 改为 custom 返回 -32600，零外发，原文件及分支未改。回放调试先修正 Vitest 导入和上游读取。直连适配器把 Responses 的 input 转为 Chat Completions 的 messages，初次审计因读取 input 失败。
- 复现 [T04](../T04/README.md) 和 [T05](../T05/README.md) 的热切问题。第三方 a 创建的原生 custom 记录热切 b 后关页，切回 a 时当前原生配置只有 a，以原 ID 续接依旧显示 `Model provider unavailable`。

## 开发态回放

[旧会话选择和原位续接](../../../../../../../workbench/src/features/ccswitch/__tests__/nativeLegacyCodex.test.ts) 挂载真实 Vue 选择器、Pinia 工作区和窗格。用[断网测试桥](../../../../../../../tests/integration/docker/replay_provider_resume.py)替代 Tauri IPC 传输、对话框及终端键入，调用当前树 Python 原生记录读取和预检、供应商适配器、会话包装器、tmux 与真实引擎。只读挂载随包工具、源码和测试材料。旧官方原生记录旁另放一个标明父 ID 的合成分支。

| 操作 | 实测 |
|---|---|
| 原官方标签完成两轮，点 a 后选择第 2 条，编辑并取消 | 仍是原 PTY。无关闭、切换、新建或第三方请求。父记录、分支字节相同 |
| 再选第 2 条并改写，核对预览后确认 | 原窗格打开独立新 ID，未开始模型回合，第三方请求数为 0。组件测试还检查原主题和自动开场提示不会带入 |
| 在新会话提出第 3 问 | a 的 `/v1/chat/completions` 收到两次 POST。唯一带工具列表的主请求含 `selected final` 和第 3 问，另一条无工具的辅助请求只含第 3 问标记。全部第三方请求的路径、请求头和正文均检查未选、改写前、原回复和分支标记，全部未命中。请求正文无原 ID，b 收到 0 次。父记录和分支仍逐字节相同 |
| 关闭新会话，切回官方并按原 ID 提出第 4 问 | 模拟官方收到原对话上下文，无新摘录，回复完成。各轮均核对实际接收方及认证，官方登录未改 |
| 第三方 a 创建 custom，原位热切到 b 完成第 2 轮，关页后按原 ID 续接 | 在 b 拒绝，切回 a 后同 ID 第 3 轮含第 1 轮回复并由 a 完成。更换运行时 ID 后再次拒绝。另在隔离容器将 a 的地址换成 b 的端口，拒绝续接、零请求、原记录未改。还原地址后同 ID 由 a 正常续接 |

仅对能核实归属的热切记录，在当前容器的私有临时目录保留启动及切换时的证据，无凭据或凭据摘要。仅支持明确的 HTTP(S) 主机及端口、根路径或 /v1。核对工作区、运行时、供应商 ID 及地址、活动直连、原生空闲状态、会话 ID、原文件和统一历史。切回后只为该次显式续接向本地代理提供 custom 配置，不重写历史或持久配置。跨运行时、未观察到初始启动、已有旧记录归属未知、非空闲或缺证据时不补别名，保留原生限制。旧官方对话仍需切回官方。保留 T05 无法安全互切时的原位阻止。

## 复验及门禁

仓根加载环境，`$bundle` 指向随包 Linux x64 下载目录。

```powershell
. ./scripts/agent-env.ps1
$env:VITEST_MAX_WORKERS='3'
$env:AISC_RESUME_BUNDLE=$bundle
Set-Location workbench
node node_modules/vitest/vitest.mjs run --reporter=verbose src/features/ccswitch/__tests__/nativeLegacyCodex.test.ts src/features/ccswitch/__tests__/nativeProviderResume.test.ts
```

- 两个文件 4/4 通过，80.30 秒。T05 两引擎 a → 官方 → b 原 ID 均通过，Codex 从 b 热切 a 后仍阻止不安全的直接互切，原会话继续由 a 回复。
- 按 [T04 命令](../T04/README.md) 补跑。首次 Codex 直连第 10 轮 hits 中存在 official 或禁用节点，原断言未区分该次接收方及请求类型，保留 FAIL，原因未确定。未改判据原样重跑两引擎直连及路由 4/4 通过。双标签 10、20 各 a，11、21 各 b。直连 12 仅 b(503)，路由 12 按 b(503)、a(200)，22 按 b(503)、a(503) 后停止。另对 Codex 直连逐请求记录回合标记、接收方和是否带工具，连续 3 次通过。官方对照第 9 轮均含 1 个辅助请求及 2 个主请求，清空后仅 a、b 收到请求。无法据此断定首测失败来自迟到的辅助请求。
- Python 定向运行 test_session_wrapper、test_cc_switch_provider_adapter、test_cc_switch_runtime、test_model_routes、test_personal_capabilities、test_route_upgrade，328 通过、26 跳过、17 子测试通过。Git Bash 的 npx vitest 选择器、tokens 与 layerContract 共 103 通过。测试桥的初版 Mock 类型不可调用，修正后 vue-tsc 通过。Chromium 供应商卡片布局首轮端口占用，原样复跑双语双引擎 24 组通过。
- 另开已加载本树环境的 PowerShell，设置 `$env:VITEST_MAX_WORKERS='3'`，运行 `pwsh -NoProfile -File scripts/agent-gates.ps1 -Scoped -Base 33c907defe56e525ed5909be6b233d68f86fcc29`。门禁 `09d945856682` 首轮 PASS，533.06 秒。Python 2691 通过、76 跳过、2 预期失败、298 子测试通过。Vitest 118 文件 1149 通过，2 文件的 4 个原生回放另验。类型、616 项校验和计划检查通过。保留既有 i18n 孤立键与 jsdom Canvas 提示。Rust 不在本次范围内。
- Chromium 补测摘录页。240 px 面板中的英文确认按钮右边界曾达到 275 px。将中英文长摘录场景加入 [布局矩阵](../../../../../../../workbench/src/features/ccswitch/__tests__/providerLayout.mjs)，首轮在中文 240 px 检出横向溢出。约束表单和网格宽度、按钮按需换行后，在 workbench 运行 `node src/features/ccswitch/__tests__/providerLayout.mjs`，原有 24 组和两种语言各 240、320、600 px 均通过。确认按钮可点击，选择器与前端契约 103 项复验通过。以 `2278db1a722c89f45e76a3123c2518d70477954b` 为 Base 重跑面板增量门禁，`68c44f223dbf` 首轮 PASS，107.09 秒，Vitest 1149 通过、4 个原生回放另验，类型和计划检查通过。布局提交 `7423c87858343965d68f54251c6f51b2e055ab48`，另跑两个 T06 原生回放通过，79.06 秒。

合入集成 `30f25f4c` 得 `a372cdb2`，仅增 U-115 记录。原位验证使用实际 tmux 回显和 Workbench 窗格状态，未检验 WebView 的终端渲染，U-115 重连后旧末屏问题另行跟踪。证据文档增量单独执行差异、文档及计划检查。

未启动安装版或访问外部供应商。中英文安装版交互、独立 Windows 环境及主开发手测留待 Preview V06、V12。未操作日常容器、个人历史、凭据、版本或发布引用。
