# T05 · 官方和第三方互切后原位续接

2026-12-28 · [#181](../../owners/wangyuncepu/tickets/T05.md) · [SPEC A](../../SPEC.md) · D-38、D-39、D-41、D-95、D-200。分支 `2.2.3-b2-t05`，集成基点 `10cbae049ce98adbb552604016ec565f8c95b20d`。版本文件保留 Workbench 2.2.2、CLI 0.3.2。Windows x64、Python 3.12.7、Node 22.24.0、Cargo 1.100.1、Docker Desktop 29.10.1。Linux 随包 Claude Code 2.1.346、Codex 0.177.4、cc-switch 5.13.0。所有登录、供应商、对话、密钥及异常均为隔离夹具。

## 首测和实现

| 入口 | 首测 | 复测 |
|---|---|---|
| 真实 stdio、Rust 对端、P02 严格能力集 | Python 读不到 providerSwitch，Rust 对缺少该能力的对端返回成功 | Protocol 4 保留原字段，声明 `providerSwitch = aisc.provider-switch/v1`。真实 ready、version、P02 对照相等。缺项和未知修订阻止切换、续接和另开。保留供应商列表和 Bash |
| 容器适配器、临时数据库 | 路由操作没有返回切换核验结果 | 只读 `switch-check` 校验唯一当前项、守护进程与监听端口、直连配置和目标密钥。Codex 统一历史还须核实原生 provider 确为 custom。拒绝仅有其他行密钥副本的配置，预检不改库 |
| Workbench 选择器 | 四个互切场景的 openSession 调用均为 0，旧逻辑要求关闭所有会话 | 逐个核对同工作区同引擎活动窗格、运行状态、原生空闲和历史 ID。确认后再次核对，取消、忙碌、能力缺失、确认期间换 ID 均不执行。保留分屏、后台和已退出标签，第三方之间热切 |
| 执行失败 | 实际已换供应商时界面仍指向旧项，未知时没有停发提示，部分失败只给通用提示 | 写入失败后核实实际连接，按原项或目标恢复。未知时阻止新开和续接，保留输入暂停，重新核实后才释放。部分失败显示原因和实际供应商，成功窗格继续，失败窗格手动原位重试。两窗格启动顺序为 c1、c2、c2，供应商只写一次 |

## 真机开发复测

[选择器测试](../../../../../../../workbench/src/features/ccswitch/__tests__/nativeProviderResume.test.ts) 挂载 Vue、Pinia 的实际选择器和工作区状态机。[测试桥](../../../../../../../tests/integration/docker/replay_provider_resume.py) 替代 Tauri IPC 传输及确认框，将列表、核验、写入、停止、续接操作交给断网一次性容器内的产品适配器和会话包装器。测试桥按原生记录文件核对 ID，Rust 和实际 CLI stdio 在定向测试里另验。没有启动安装版。tmux 驱动交互终端，本地 TLS 模拟官方，两个独立 HTTP 上游模拟 a、b。只读挂载随包工具、产品和测试材料。

要求每轮仅一次带工具列表的用户请求，终端收到对应回复后原生状态回到空闲，所有上游请求按接收方核对身份。切换后会话标签对象及原生 ID 不变，连接的 PTY ID 更新。第二、三轮请求均含第一轮回复，官方登录文件内容不变。Codex 夹具将 b 的传输副本改成 a 的密钥，保留 b 自有 TOML 密钥。检查实际接收方及身份，避免只看菜单。

| 引擎 | 第 1 轮 | 第 2 轮 | 第 3 轮 | 第 4、5 轮 |
|---|---|---|---|---|
| Claude | a × 1 | 官方 × 1 | b × 1 | 不适用 |
| Codex | a × 1 | 官方 × 1 | b × 1 | b → a 热切后 a × 1，阻止不安全互切后仍是 a × 1 |

[T04 基点对照](../T04/README.md) 记录跨第三方热切后关闭再续接出现 `Model provider unavailable`。本次对照发现，从第三方切回官方再选择第三方时，统一历史保留 custom。直接在第三方之间热切会把当前配置改为供应商 ID，旧 rollout 仍绑定 custom。此时无法保证切换失败能退回原 ID。第 4 轮后点击官方时在确认、关闭和写入前阻止，原 PTY 继续完成第 5 轮。未重写历史，未重发消息。

首轮两引擎完成互切并通过接收方断言，但测试桥的日志替身没有返回 Promise，Vitest 报 4 个未处理异常，记 FAIL。改为异步返回并补充上述负对照后两组均通过，耗时 73.20 秒。最终复测 2/2 通过，耗时 83.07 秒。

复验时在仓根加载环境，将 AISC_RESUME_BUNDLE 指向随包 Linux x64 下载目录。默认门禁不带该变量，实测需单独运行。

```powershell
. ./scripts/agent-env.ps1
$env:AISC_RESUME_BUNDLE = $bundle
Set-Location workbench
node node_modules/vitest/vitest.mjs run --reporter=verbose src/features/ccswitch/__tests__/nativeProviderResume.test.ts
```

## 定向检查与门禁

- Python 七模块覆盖适配器、宿主、会话包装器、模型路由、实际 stdio、CLI 快照和 P02。326 通过、25 跳过、40 个子测试通过。Rust `serve::tests::protocol_four` 4 项通过。
- Workbench 选择器、tokens 和 layerContract 共 101 项通过，vue-tsc 无错误。PowerShell 直接调用 npx 未实际启动测试，系统 npx.cmd 的 npm 缺模块。加载本树环境后使用 Git Bash 执行 npx vitest，另直接用 Node 运行 Vitest。
- 按 [T04 的复现命令](../T04/README.md) 补验双引擎、直连及路由，4/4 通过。各组双标签第 10、20 轮各 a(200)，热切后 11、21 各 b(200)。直连 12 仅 b(503)。路由 12 为 b(503) → a(200)，22 为 b(503) → a(503) 后停止，两终端均报错。未命中禁用节点或官方。另按 [T03](../T03/README.md) 复跑 replay_provider_migration.py direct，混合旧配置重启后两引擎均仍由 B 接收，保留原 ID，无身份错误。
- 代码和自动化提交 `9f320451a7d509e96782d2ec3567b63f7b1177c6`。本树加载环境，设置 `$env:VITEST_MAX_WORKERS='3'`，运行 `pwsh -NoProfile -File scripts/agent-gates.ps1 -Scoped -Base 10cbae049ce98adbb552604016ec565f8c95b20d`。`ded28f863d3c` 首轮 PASS，522.08 秒。Python 2679 通过、76 跳过、2 项预期失败、298 个子测试通过。Rust 447 通过、5 忽略。Vitest 118 文件 1146 项通过，另 1 文件 2 项为前述单独实测。类型、616 项校验及计划检查通过。保留既有孤立翻译键和 jsdom Canvas 提示。
- 合入 `891f8398` 得 `f0bcfadc`，解决 serve.rs 同一位置冲突，保留切换检查及 Markdown 输入和分页检查。首次 Cargo 两项筛选参数放错位置，未执行测试。修正为 `cargo test --manifest-path workbench/src-tauri/Cargo.toml --lib -- serve::tests conversation::tests` 后 22 项通过、外部 SSH 探针 1 项忽略。P02、serve、版本和会话 106 项通过、23 个子测试通过。Vitest 选择器、工作记录 CLI、标签和前端契约 5 文件 133 项通过，vue-tsc 通过。合并复核后仅补本文，单独检查差异和计划链接。

安装版、双语手测和系统级联验留待 Preview V06、V12。不可恢复的旧会话摘录另开由 T06 验证，多工作区、双引擎与 Bash 的长任务及显示恢复联验由 T16 验证。未操作日常容器、真实凭据、虚拟机、版本或发布引用。
