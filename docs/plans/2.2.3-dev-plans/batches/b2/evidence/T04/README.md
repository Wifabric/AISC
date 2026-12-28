# T04 · 第三方热切换与按序回退

2026-12-28 · [#180 工单](../../owners/wangyuncepu/tickets/T04.md) · [SPEC A](../../SPEC.md) · D-23、D-28、D-37、D-38。分支 `2.2.3-b2-t04`，基点 `a3990ef1d13be929fae6da7948a96fb38e18dd1f`。Windows x64、Python 3.12.7、Docker Desktop 29.10.1。版本文件沿用 Workbench 2.2.2、CLI 0.3.2。每组使用断网一次性 Linux 容器、随包 Claude Code 2.1.346、Codex 0.177.4、cc-switch 5.13.0 和本地模拟上游。全部身份、密钥、对话和故障均为合成数据。

## 首测

预期直连失败只向指定目标派发一次，路由只在启用队列内各尝试一次，耗尽后终端明确报错。通过产品 `aisc-cc-provider add` 建立 a、b、x，模型分别为 `model-a`、`model-b`、`model-x`，各用独立密钥。路由把 x 夹在两个可用节点之间并显式禁用。按请求记录用户回合序号、接收方、模型和 HTTP 状态。引擎的标题等辅助请求也可能带同一段提示。对这两个随包版本，带工具列表的真实会话请求计入回合，所有请求均检查密钥归属及禁用项、官方兜底。

- 夹具调试。先完成 cc-switch 初始化再启动守护进程，显式切到官方直连后建第三方，解决新库迁移、重复创建官方行及旧端口等待迁移问题。Claude 终端的启动标记兼容权限提示。Codex 的自动标题和提问都含消息标记，按上述标准拆分。
- 第三方热切后两引擎均已向 b 派发，b 失败时路由按 b、a 成功回退。直连持续 503 时，Claude 首测已向 b 发送 3 次并仍提示重试，Codex 已发 5 次并进入重连。路由耗尽后 Claude 已发 `b a b a b a`，Codex 已发 `b a b a b a a` 后显示熔断。次数截至断言失败，未等满引擎全部重试。
- 仅设置通用 `API_MAX_RETRIES=0` 对随包 Claude 无效。改用本地代理地址及托管凭据双重识别，按进程设置 `CLAUDE_CODE_MAX_RETRIES=0`。Codex 只为当前配置指向托管代理的 Workbench 新建及续接命令传入请求和流重试上限 0。保留 cc-switch 选路，未修改官方配置、认证归属、持久重试参数或协议能力。

## 真实终端复测

[回放脚本](../../../../../../../tests/integration/docker/replay_provider_dispatch.py) 通过 tmux 启动产品会话包装器。每组同时保留两个不同会话，核对两标签的 PID、会话 ID、终端回显及模拟上游实收。表格中每个编号为一次用户输入，括号内为 HTTP 状态。每个第三方请求的模型与对应节点一致。

| 场景 | 标签 1、2 冷启动 | 两标签原位热切 | 失败路径及终端 |
|---|---|---|---|
| Claude 直连 | 10、20 各 a(200) | 11、21 各 b(200) | 12 仅 b(503)，显示 `API Error: 503` |
| Codex 直连 | 10、20 各 a(200) | 11、21 各 b(200) | 12 仅 b(503)，显示 `■ unexpected status 503` |
| Claude 路由 | 10、20 各 a(200) | 11、21 各 b(200) | 12 为 b(503) → a(200)，22 为 b(503) → a(503)，显示 `API Error: 503` |
| Codex 路由 | 10、20 各 a(200) | 11、21 各 b(200) | 12 为 b(503) → a(200)，22 为 b(503) → a(503)，显示 `■ unexpected status 503` |

两引擎的 22 个第三方回合共 26 次主请求。成功回合均显示对应 `REPLY<编号>` 且恢复空闲。无错误身份、禁用节点命中、官方兜底或登录内容变化。另在直连组的第三方测试前，对模拟官方做独立正对照，编号 9 首次 503、第二次 200，两引擎均在原标签完成。Codex 热切后原生状态栏仍可能显示旧的 model-a，表中模型取上游实收。菜单刷新与接收方分开判定。

### 复现

在本仓根目录执行，`$bundle` 指向 Linux x64 随包下载目录。每组必须独立运行。

```powershell
$repo = (Get-Location).Path
foreach ($agent in 'codex','claude') {
    foreach ($mode in 'direct','route') {
        docker run --rm --pull never --network none --platform linux/amd64 `
            --add-host api.anthropic.com:127.0.0.1 --add-host chatgpt.com:127.0.0.1 --add-host api.openai.com:127.0.0.1 `
            -v "$($bundle):/bundle:ro" -v "$repo/container:/product:ro" `
            -v "$repo/container/aisc-cc-provider:/usr/local/bin/aisc-cc-provider:ro" `
            -v "$repo/container/lib:/usr/local/bin/lib:ro" -v "$repo/tests/integration/docker:/tests:ro" `
            -v "$repo/config/versions.env:/versions.env:ro" `
            --entrypoint python3 super-claude:latest -u /tests/replay_provider_dispatch.py $agent $mode
        if ($LASTEXITCODE) { throw "$agent $mode failed" }
    }
}
```

## 接线、定向验证与门禁

- Workbench 开发态。独立临时 Vitest 4.1.10、jsdom、Pinia 探针驱动真实 `useCcSwitchUiStore.activate` 与 `routing`。用测试 IPC 将热切操作交给同一断网容器内的产品适配器。双标签经 U-114 的 `BRIDGE_SOURCE` 启动，原位提问及故障路径复用上表断言。每组只发一次变更，Workbench 直连列表的当前项为 b，路由调序保留 `has_open_tabs=true`，返回启用顺序 b、a 且无待同步。4/4 通过，139.17 秒。未启动 Tauri 壳或安装版。
- 定向检查。Windows 运行 `python -m pytest`，覆盖 `test_session_wrapper`、`test_cc_switch_runtime`、`test_cc_switch_provider_adapter`、`test_model_routes`、`test_route_upgrade`、`test_personal_capabilities`。首次本树缺少临时父目录，89 个夹具未建立。创建目录后，扩展路径前缀被 SQLite URI 解析为非法 authority，24 个失败、30 个错误。改用本树 `.tools` 内普通短路径并完整重跑，321 通过、26 跳过、17 个子测试通过。
- 代码与自动化提交 `41b0fd27221bacb146106b2d2bf5de7ee3949191`。Windows 加载 `. ./scripts/agent-env.ps1`，设置 `$env:VITEST_MAX_WORKERS='3'`，运行 `pwsh -NoProfile -File scripts/agent-gates.ps1 -Scoped -Base a3990ef1d13be929fae6da7948a96fb38e18dd1f`。首轮 `61374c289aa4` 在 Python 通过后发现两个改动的包装器与原校验值不符，记录 FAIL。更新对应两项后完整重跑 `6f39e270be7e` PASS，460.67 秒。Python 2658 通过、76 跳过、2 项预期失败、298 个子测试通过，615 项文件校验及计划检查通过。Rust 和前端全量不在本次范围门禁内。
- 合入集成 `4588c59d` 至 `1c3897eb`，无冲突，未改变 T04 的五个文件。证据文档单独核对差异及计划链接。T03 的归属核验独立集成后再做交叉回放。

## 额外对照与边界

- Codex 续接正对照。临时启用 `cc-switch settings codex-history enable`，两标签都留在 a。关闭第一标签后以其原 `conversation_id` 调用 `aisc-session-wrapper open --resume-id`。新回合 13 仍由 a 完成且原 ID 不变，再让 a 返回 503，只收到一次请求，原生终端显示失败。
- 复现跨第三方续接问题。保留统一历史，改为两标签在 a 各成功一轮，再通过产品切换到 b，各在原位成功一轮。此时将标签一关闭，再按同一原 ID 续接。初次探针未就绪，后续对照误把快捷键提示当作可输入，合成标记受原生交互影响。最终探针在输入前核实屏幕，分别挂载基点与本次 `aisc-session-wrapper`。两版均从 `model_provider=custom` 变成 `b`，旧历史可见，出现 `Model provider unavailable`，提示 `custom` 已不在配置中。未派发新消息。这一跨第三方关闭后续接仍然失败。
- [T05](../../owners/wangyuncepu/tickets/T05.md)、[T06](../../owners/wangyuncepu/tickets/T06.md) 需按旧 ID 和实际可恢复性判断，避免将原生锁定提示误判为可继续输入。此处没有把第三方原位热切改成重启，也没有自动重发或新建会话。
- 完整安装版、双语界面及主开发手测留在 Preview V06、V12。统一回归与发布检查由 [T07](../../owners/wangyuncepu/tickets/T07.md) 接入。未改动日常容器、真实凭据、虚拟机、版本和发布引用。
