# T14 · 三种工作区网络选择与控制边界

2027-01-02 · [#208](../../owners/wangyuncepu/tickets/T14.md) · [D-212 入口二，代理 P04、P05、P06](../../SPEC.md#testing-decisions--测试入口与成功标准) · [工单依赖](../../TICKETS.md)。基点 4ea15521，Windows x64，Python 3.12.7、Rust 1.100.1。开发联验使用临时数据根、独立回环出口和合成身份。

## 接线范围

- 向导和常规启动共用原有网络选择和预检。宿主启动先核对运行时、工作区和完整容器 ID，再独立读回；重启拒绝过期或错误身份。宿主轮询使用完整观察。直连和独立容器保留旧值，显式的网络不一致会阻止打开终端。
- 代理查看可在当前工作区和宿主状态间切换。切换只影响显示。直连零容器查询，过期观察清空控制；丢弃迟到节点、宿主和连通探测结果。节点命令按工作区绑定选择机器，在同一 Serve 连接核查运行时、工作区和容器代理模式，Python 执行前再检查登记、容器身份和归属标签。
- Serve 4 保留 D-213 能力名和值。裸 restart、stop、remove 在实际派发连接先 inspect，缺能力、远程宿主、工作区错配和过期观察均拒绝。变更结果不明不自动重发。通用 reconcile 不回收关联中的宿主运行时。
- [Python 命令层](../../../../../../../src/aisc/cli/commands/runtime.py)接受进程内可信所有者。预检不发放通道，启动、复用、停止、重建、移除走已有授权与撤销接口。运行中复用时重新核对原容器和授权。普通参数及日志不携带密钥。

## 本机首次失败与复测

1. 命令层最初不接受私有所有者。预检首次改动因前向类型引用导致收集失败，修正后通过。已有实例起初拒绝复用，通用清理可能回收关联容器，容器替换后原登记仍显示运行中，错误工作区标签能进入节点操作。逐项补拒绝与复核后，[运行时授权](../../../../../../../tests/test_runtime_authority.py)、生命周期、命令、reconcile 和节点测试 146 项及 6 个子测试通过。
2. Rust 初编译缺少同连接读回校验。补齐后两项宿主能力与归属测试、三项恢复测试通过。来宾专用用例默认忽略。
3. 面板起初缺少宿主查看入口。首版下拉框与既有单击选点测试冲突，改为两个查看按钮。过期轮询仍能控制、迟到探测弹错、启动未检查二次读回和轻量轮询使用短 ID 均先复现后修正。向导、预检、启动、面板及分层和令牌检查共 73 项通过。

~~~powershell
. ./scripts/agent-env.ps1
python -m pytest -q tests/test_runtime_authority.py tests/test_runtime_lifecycle.py tests/test_runtime_commands.py tests/test_workspace_reconcile.py tests/test_proxy_node_diagnostics.py --tb=short
cargo test --offline --manifest-path workbench/src-tauri/Cargo.toml --lib serve::tests::host_proxy
cargo test --offline --manifest-path workbench/src-tauri/Cargo.toml --lib host_proxy::recovery
Push-Location workbench; node 'C:/Program Files/nodejs/node_modules/npm/bin/npx-cli.js' vitest run src/stores/__tests__/layoutRestore.test.ts src/stores/__tests__/workspaceReconcile.test.ts src/features/usage/__tests__/proxyNodes.test.ts src/features/onboarding/__tests__/onboarding.test.ts src/stores/__tests__/network.test.ts src/lib/__tests__/tokens.test.ts src/domain/__tests__/layerContract.test.ts --maxWorkers=3; Pop-Location
$env:VITEST_MAX_WORKERS='3'
pwsh -NoProfile -File scripts/agent-gates.ps1 -Scoped -Base 4ea15521
~~~

## 隔离来宾实测

主实施者依 D-218、D-219 在 b3-proxy-001 离线执行，关闭 Docker 管理挂载。复核构建上下文一致，复用 [T12 镜像与环境](../../guest.md#t12-离线恢复)，镜像 SHA256 13f8ad6388534e24da57dbd7edd367882a31eaaaabfbf3dea19ca77fc67d4c12。[测试入口](../../../../../../../workbench/src-tauri/src/host_proxy/recovery/guest.rs) 调用 [命令驱动](../../../../../../../tests/integration/docker/host_commands.py)，复用 T13 的受控所有者。下表为首次冻结文件。

| 文件 | SHA256 |
|---|---|
| 来宾传输包 | f2badc15443753df1a05ba54a56f781902dc92f6402b6b774cd92609b1b10cbe |
| t14.exe | c16c85725228ab44a2954eb0f2eb0af77c221c802bafad0af2e3d2ac3984ea50 |
| host_commands.py | 4115a964aef9816d58c80057112e5da6163da6a9c56145c68b06f8a9ec5c15be |
| host_recovery.py | 9dbb06ee792e5121197736e30119f848a19dea531526b2ae8289fafbcb32b341 |
| application/runtime.py | 4f50beb13661e33133f16b0b0f423de3cff7d2505516d04aacf42852386850a5 |
| cli/commands/runtime.py | 55e71fc3af883bbd13bc24abd8461a4c4e59dab3cee187df0ddaf830c0572020 |

~~~powershell
$env:AISC_TEST_OFFLINE_GUEST='b3-proxy-001'
./t14.exe --ignored --exact host_proxy::recovery::guest::guest_commands --nocapture
~~~

受控命令层首测 **PASS**，104.65 秒，退出 0。未授权预检拒绝，受管预检通过。启动及两次恢复均读回同一容器和 host_proxy；每轮 TCP、UDP、DNS、IPv6 各实收 1 次，额外 0 次。影响列表 1 项，未确认时保持运行，关闭和启用偏好各重建一次管理器。两次中断均拒绝业务与直连绕行，原 shell 存活；两次恢复均更换密钥。最终释放 TCP、UDP 端口，测试容器、目录和核心清理完成。

## 更新后的复跑与范围门禁

加强复用、读回和归属核验后，主实施者在同一来宾复用上述测试入口与镜像，更新 Python 文件复跑 **PASS**，99.45 秒。三次读回、两次换密钥、双栈送达次数、中断时的拒绝和清理结果与首测相同。未在来宾制造错误标签和容器替换，这些拒绝场景由本机合成执行器覆盖。

| 复跑文件 | SHA256 |
|---|---|
| 来宾传输包 | b3843fd1e3103bae43cd0a283b6f9241eb637f59ed88c8e79e8d326cfa74a9e3 |
| application/runtime.py | f63abc92c3f1947b1c1e04b8b4dc78cd59d05a4d3b87fbc6fb552bcbc0b00a95 |
| application/workspace_reconcile.py | 3a75b158b5425c8de5b27afc46b9093ac326b0a88a75e4f6d5abc61a25438a66 |
| cli/commands/runtime.py | 4a8ca7540f2d2af3b0df3a5a862b9a995d78f42df65e53fdbc17f9566895b80e |

实现 46da59ab。以 4ea15521 为基点的范围门禁 28fbf32d3ecf **PASS**，446.48 秒。Python 2799 项及 310 个子测试通过，76 跳过，2 预期失败。Rust 467 通过，23 忽略。Vitest 1177 通过，4 跳过。vue-tsc、计划一致性及链接检查通过，保留已有 i18n 孤立键提示。单独执行主题令牌和分层契约测试 7 项通过。

合入计划记录 abb24cda 后补测容器消失但仍有宿主登记的 stop、remove。首测旧连接误过能力检查。将幂等豁免限定为容器和登记均不存在且无宿主选择，仍有登记时继续检查同一连接的精确能力。

补测与修正提交 0ab43b64。以合入计划后的 7ee61688 为基点重跑范围门禁，6da2e85542eb **PASS**，120.75 秒。含上述回归的 Rust 467 项通过，23 忽略。Vitest 1177 项通过，4 跳过。vue-tsc、计划与本地链接通过，保留已有 i18n 提示。第二轮未修改 Python，沿用首轮结果。

## D-223 本机私有授权

[U-119](../../../../DECISION.md#u-119--本机工作区私有授权回调) 已按 [D-223](../../../../DECISION.md#d-223--本机私有授权通道) 获批。基点 5e9608a4，合入裁定 65fa0f02。向导和常规启动共用同一批 Tauri 命令。仅本机显式宿主选择使用[独立子进程](../../../../../../../workbench/src-tauri/src/host_proxy/private.rs)，每次操作独立绑定请求 ID、协议 4 及 hostProxyForwarding 精确值。[本机 CLI](../../../../../../../src/aisc/cli/commands/workspace_owner.py) 在授权前核验运行时身份，密钥只通过私有标准输入传给容器。普通 Serve、终端、公开 CLI 和默认网络值不变。启动发现只考虑验证过的本机运行中实例。缺出口、失去通道或身份不符时禁止报告就绪。停用保留关联，续接经 T12、T13 管理器重新授权。

### 本机开发回归

- 首次补测发现私有 stop、remove、restart 能接受已换回直连的登记。三例先失败，补同连接登记、机器、所有者和路径复核后通过。Rust 接收私有错误原文的用例先失败，去除原文回传后通过。rustfmt 在当前离线工具链中缺失，未安装组件。
- [Python 测试](../../../../../../../tests/test_host_proxy_private.py) 与此前五组共 153 项及 6 个子测试通过。真实本机 CLI 子进程拒绝旧协议、终端输入、混入的普通输入和远程参数。合成 Docker 执行器验证交付中断、交付后登记前取消会清理未登记容器，以及续接时拒绝更换过的容器。
- Rust 以真实本机合成子进程验证缺能力、错误版本、旧连接回执、取消后接到 EOF 并清理退出、私有错误文本不回传。3 项通过，独立来宾用例默认忽略。另有远程目标派发拒绝 1 项通过。取消覆盖尚未提交登记的操作，登记提交后收到不确定回执时拒绝报告成功，不自动重发。

~~~powershell
. ./scripts/agent-env.ps1
python -m pytest -q tests/test_host_proxy_private.py tests/test_runtime_authority.py tests/test_runtime_lifecycle.py tests/test_runtime_commands.py tests/test_workspace_reconcile.py tests/test_proxy_node_diagnostics.py --tb=short
cargo test --offline --manifest-path workbench/src-tauri/Cargo.toml --lib host_proxy::private
cargo test --offline --manifest-path workbench/src-tauri/Cargo.toml --lib managed_dispatch
$env:VITEST_MAX_WORKERS='3'
pwsh -NoProfile -File scripts/agent-gates.ps1 -Scoped -Base 5e9608a4
~~~

### 离线来宾生产进程路径

主实施者仅在 b3-proxy-001 复用上述 T12 镜像、独立测试根和合成出口。Rust 管理器实际启动 Python [来宾入口](../../../../../../../tests/integration/docker/host_private.py)，由真实 CLI main 进入私有命令。驱动关闭 Docker 管理挂载。读回和业务观察由独立进程执行。

~~~powershell
./t14q.exe --ignored --exact host_proxy::private::guest::guest_private --nocapture
~~~

| 文件 | SHA256 |
|---|---|
| 首测传输包 | bdc6ab1ddd96a59e41327e21a2e68b5ab51fc3ff99dc3ad1386a0c9194e2c5f5 |
| t14p.exe | 8357a164ceb8ce100b7872299efc6469f734186c638168e2630a2eec57c7364f |
| 首测 host_private.py | 39b614ec45ac8ee94eb38947871fa085a12ac08c2dc2c959e638849c75768966 |
| t14q.exe | 27dd6a9b67376113e38ce626526f7de2d7d4c7391c012b80ad1d900c90da454f |
| 复跑传输包 | e7574c91dbbb5ca59f161dd150875a66ca2732f24313487a43830600695c33fd |
| 复跑 host_private.py | 11f90f8f257fa223a25b035271d67cefd2a3cdfc335b33097f28821866e8396d |
| application/runtime.py | 2fef76e59d0a6a66f36c219d788fed2b588973c42d2a427187082f5f6bb325d6 |
| cli/main.py | 5d4d9e066fd3301f9742225be6fbac0ac7b465e5c9c9a69fef1b77515317660c |
| 前两轮 cli/commands/workspace_owner.py | b4ecb39d905d04805fb7929e64e71cb8007ad15d3550f42cb0adb97ed919f3f3 |

首测 **FAIL**，0.01 秒，退出 101。测试根已有工作区，启动时缺少数据归属标记，未启动容器或核心。将管理器设置放到独立空目录，并修正观察进程参数数量。复跑 **PASS**，103.44 秒，退出 0。未启用时拒绝，启用后预检成功，收到授权请求、准备登记和最终回执。首次启动、重新启用及同进程重建管理器后各读回一次原容器，TCP、UDP、DNS、IPv6 每轮各实收一次，额外 0 次。自动续接 2 次，停止和移除分别确认撤销并返回，释放 TCP、UDP 端口，容器和核心残留 0。

### 最终快照复验

补同连接裸命令复核、私有错误脱敏和撤销结果核查后，主实施者以相同入口及镜像复跑。其余脚本同上次复跑。

| 文件 | SHA256 |
|---|---|
| 最终传输包 | 3838cf66cff22bd94be0d2d5299bf1f1103a41f1a8d5c33a2e1122e9ee432ff5 |
| t14r.exe | 603e3143a080cce43763e8d15c0856bf3c795c43ed1cefd7c6aacf07ef02eda5 |
| cli/commands/workspace_owner.py | 6dae1ededa4cac5ed2916f65a4f1a581abf559e6b53cafc44d72da03e0d1d17e |

~~~powershell
./t14r.exe --ignored --exact host_proxy::private::guest::guest_private --nocapture
~~~

最终复验 **PASS**，61.32 秒，退出 0。停用时拒绝、启用后预检通过，读回 3 次，续接 2 次，TCP、UDP、DNS、IPv6 每轮各实收 1 次，额外 0 次。两次撤销回执、TCP 和 UDP 端口释放、测试容器移除均通过，残留容器及核心均为 0。

### 范围门禁

实现 d400da8f，以 5e9608a4 为基点，范围门禁 10a842767fa2 **PASS**，484.91 秒。Python 2806 项及 310 个子测试通过，76 跳过，2 预期失败。Rust 471 通过，24 忽略。Vitest 1177 通过，4 跳过。vue-tsc、计划一致性及本地链接检查通过，保留已有 i18n 孤立键提示。安装版联验前需重建 CLI sidecar。

### 验证边界

开发联验使用受控出口，生产未配置有效上游时继续阻断。来宾仅验证正常关闭、恢复、重建管理器和撤销。没有在来宾注入取消、崩溃或宿主控制异常，异常覆盖沿用 [T12 范围](../T12/README.md)，重启边界同 [T13](../T13/README.md)。真实远端、三工作区矩阵、独立应用和安装版界面联验未在本票执行。
