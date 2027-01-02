# T02 · 第三方认证与官方登录隔离

2026-12-28 · [#178 工单](../../owners/wangyuncepu/tickets/T02.md) · [开批诊断](../../diagnosis.md) · [D-200、D-202](../../../../DECISION.md)。Windows x64，Python 3.12.7、Node 22、Rust 1.100.1、Docker Desktop 29.10.1，未改 Workbench 2.2.2 与 CLI 0.3.2 的版本文件。分支 `2.2.3-b2-t02` 从 `a1dac1b851f01b853e42a29ee2c8f1584ae58672` 起步，快进吸收 T01、T08 和 D-202 至 `93dc04daa8fe8365dad4b8047a31065436ea8dcc` 后验收。只用临时数据和合成身份，所有真实引擎均在断网的一次性 Linux 容器运行。

## 首测与修正

| 入口 | 首测 | 复测 |
|---|---|---|
| Protocol 4 · 实际 ready 与命令派发 | 缺少能力的对端允许切换，真实 stdio 缺键，旧镜像仍会接到启动或写入请求 | 仅 `providerIsolation = aisc.provider-isolation/v1` 放行，缺键和错误版本均拦截，保留普通列表和 Bash。受保护的宿主调用要求镜像识别隔离参数，旧适配器报升级提示，无二次派发 |
| Codex 直连选择 | 临时库中登录字节、文件标识和时间变化。只隔离适配器文件写入时，真实 cc-switch 仍移除原登录 | cc-switch 命令和守护进程使用独立目录，模型配置原子同步，普通切换保留官方文件，显式刷新沿用 T01 |
| Codex 原生启动 | 只隔离代理时，直连进程仍持有原始 CODEX_HOME，路由实测仍访问官方账号检查。检测器也会将官方登录当作无密钥第三方可用 | 原生引擎从工作区隔离目录启动，仅有本地代理标记。通过实际进程、上游认证、会话与登录文件核对。未给 Claude 增加另一套认证逻辑 |
| 共享设置 | 路由重建配置时，合成 `tui.notifications` 偏好消失 | 补回丢失的终端偏好表，运行中的引擎能读到测试偏好、技能正文、禁用状态下的 MCP 配置和共享的会话目录 |
| 主题桥接 U-114 | 对起点源码单独回放，Claude、Codex 均在引擎启动前因四参调用三参函数而抛出 TypeError。新增四种组合中旧调用通过、新调用双失败 | 三参和四参均通过。传入目录用于续接配置与已有指令，未传入时保留原调用。两引擎四种模式组合均在官方超时阶段通过真实主题桥接，正常和恢复阶段用普通启动 |

## 真实回合及上游

复用 [原生切换](../../../../../../../tests/integration/docker/replay_native_switch.py) 的启动、PTY、TLS、登录、会话空闲及结束断言。用 [隔离回放](../../../../../../../tests/integration/docker/replay_provider_isolation.py) 分别运行 Claude Code 2.1.346、Codex 0.177.4 与 cc-switch 5.13.0。每个模式用独立容器，w1 和 w2 使用不同的合成密钥。先登录官方，再选择 B。控制请求独立证实模拟账号接口正常、超时、恢复，计数时扣除该控制请求。恢复阶段第一标签保持运行，再打开第二标签，核对会话标识不同且第一标签未退出。

| 引擎和模式 | 正常 B | 超时 B | 恢复 B（双标签合计） | 引擎官方账号检查 | 错误身份 |
|---|---:|---:|---:|---:|---:|
| Claude 直连 w1 | 3 | 3 | 6 | 0 | 0 |
| Claude 路由 w2 | 3 | 3 | 6 | 0 | 0 |
| Codex 直连 w1 | 2 | 2 | 4 | 0 | 0 |
| Codex 路由 w2 | 2 | 2 | 4 | 0 | 0 |

12 个场景、16 个真实回合均完成。表中为上游匹配的 HTTP 请求数，含引擎辅助请求，不据此推断用户消息重复。各模式下官方登录原件的内容、文件标识和修改时间未变。Codex 各标签复用同一运行时的隔离目录，原生历史仍写到数据根。Claude 未复现 #62。

PowerShell 复验从本仓根运行，先设置 `$bundle` 指向已备好的 Linux x64 内嵌软件下载目录。沿用开批诊断的镜像与只读挂载，补充主题桥接源码。

```powershell
$repo = (Get-Location).Path
foreach ($agent in 'codex','claude') {
    foreach ($mode in 'direct','route') {
        $workspace = if ($mode -eq 'direct') { 'w1' } else { 'w2' }
        docker run --rm --pull never --network none --platform linux/amd64 `
            --add-host api.anthropic.com:127.0.0.1 --add-host chatgpt.com:127.0.0.1 --add-host api.openai.com:127.0.0.1 `
            -v "$($bundle):/bundle:ro" -v "$repo/container:/product:ro" `
            -v "$repo/container/aisc-cc-provider:/usr/local/bin/aisc-cc-provider:ro" `
            -v "$repo/container/lib:/usr/local/bin/lib:ro" -v "$repo/tests/integration/docker:/tests:ro" `
            -v "$repo/config/versions.env:/versions.env:ro" `
            -v "$repo/src/aisc/application/topic_conversation.py:/topic_conversation.py:ro" `
            --entrypoint python3 super-claude:latest -u /tests/replay_provider_isolation.py $agent $mode $workspace
        if ($LASTEXITCODE) { throw "$agent $mode failed" }
    }
}
```


## 补充交叉验证

- Workbench 开发侧接线。临时 Vitest 4.1.10、jsdom 驱动真实 `useCcSwitchUiStore.list` 与 `useRuntimeStore.createTab`，用测试 IPC 桥接同一隔离容器里的 `aisc-cc-provider list`、`aisc-provider-inspect` 与会话包装器。首轮测试夹具导入路径错误，改正后 4/4 通过（55.44 秒）。每组均读到当前 B，调用一次启动，透传运行时、前端生成的标签会话 ID 和引擎。真实 PTY 完成下一回合，Claude 直连、路由各 3 次 B 请求，Codex 直连、路由各 2 次 B 请求，官方账号检查均为零。此为临时开发探针，未纳入默认测试或启动完整桌面。
- 官方故障对照。上表控制端点是 `chatgpt.com/wham/accounts/check`。另用同版本镜像二进制将 Claude 控制请求切到 `api.anthropic.com/v1/messages`，依次正常、超时、恢复。直连和路由各 4 回合，B 请求各为 3、3、6，扣除独立控制请求，官方命中均为零。
- 隔离目录回收。另建单个断网容器连续启动三次，合成登录和会话写在容器可写层，向临时认证目录写入过期标记。正常退出、进程异常 `os._exit(77)`、再次正常退出，实测退出码 0、77、0。每次启动前 `/dev/shm` 无上次目录，调用两次 `codex_home.engine` 复用同一目录，登录原件和历史一致。已移除测试容器。
- [三节点路由](../../../../../../../tests/integration/docker/replay_native_route.py)。首测旧夹具绕过包装器并将配置目录当作工程，原生终端停在引导页。改用独立工作目录和 `codex --no-daemon` 前台终端复测。Claude HTTP 39/39、Codex 41/41，均无超时、写入或处理错误。tmux 两次真实回合分别到 A 和 C，队列 ABC 与 BAC 的模型菜单分别为 model-A、model-B，空队列未收到请求。
- 原生切换复验。随包二进制复验通过，Claude 同会话 B → 官方 → B 共 3 回合。Codex 共 10 回合，先验证历史不被改写、旧会话跨供应商恢复被拒绝，再验证按用户选择带或不带摘录新建线程、托管会话切换后续接和官方原会话恢复。合成登录均留在原目录。临时路径下 Codex 的 PATH 辅助程序提示未影响回合判据。
- Protocol 4。Rust `cargo test --manifest-path workbench/src-tauri/Cargo.toml --lib serve::tests::protocol_four` 通过 3 项。Python 实际 stdio、版本快照、P02 探针、认证适配器、会话、主题桥接和路由等 15 模块合跑 523 通过、26 跳过、40 子测试通过。未启动 VM。

## 门禁与边界

- 代码与自动化提交 `6151da78ee8cdb57023041f17bb1c76e39cadad3`。在工作树根 `. ./scripts/agent-env.ps1` 后设置 `$env:VITEST_MAX_WORKERS='3'`，运行 `pwsh -NoProfile -File scripts/agent-gates.ps1 -Scoped -Base a1dac1b851f01b853e42a29ee2c8f1584ae58672`。
- 首轮 `c97319b06a3a` 于 Python 阶段失败（4 失败、16 错误，401.88 秒）。3 处旧参数序列断言、P02 精确能力快照及 Windows 路由夹具直接依赖 Linux 共享内存路径。保留旧参数顺序后追加隔离标记，同步 P02 探针和快照，Windows 单测定向替换运行时临时根并校验仅清理隔离标记。三文件 96 项复测通过。
- 复测 `f703d8044941` PASS，594.19 秒。Python 2647 通过、76 跳过、2 预期失败、298 子测试通过；Rust 444 通过、5 忽略；Vitest 118 文件 1128 通过；vue-tsc、615 个文件校验值和计划检查均通过。保留已有 i18n 非阻断提示，未重建发布 sidecar。
- 合并集成 `7713cd68` 至 `9dec6422`。仅能力表注释冲突，保留 `providerIsolation`、`conversationInput` 和各自的派发逻辑。Rust `serve::tests`、`conversation::tests` 19 通过、1 个 SSH 远端探针忽略。Python 的 P02、版本、真实 stdio、Codex 输入四模块首跑 67 通过，11 项在合成会话文件创建时超出 Windows 常规路径长度。改用本树 `.tools` 内带 `\\?\` 前缀的独立 `--basetemp` 路径，原样复测 78 通过、23 子测试通过。未调整判据。
- 本次仅用开发态、模拟上游和独立容器。完整安装版与主开发手测依 [工单](../../owners/wangyuncepu/tickets/T02.md) 留给 Preview V06、V12。旧数据的归属与直连失败路径另由 T03、T04 覆盖。未操作日常容器、真实凭据、虚拟机或发布引用。
