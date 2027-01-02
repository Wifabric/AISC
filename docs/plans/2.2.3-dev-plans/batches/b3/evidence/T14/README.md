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

## 未完成项

[U-119](../../../../DECISION.md#u-119--本机工作区私有授权回调) 尚待主开发裁定，涉及生产本机 Workbench 与 CLI 子进程间私有授权、续期、撤销和启动发现。当前保持生产启动拒绝和能力不声明。受控来宾直接调用 CLI 命令函数，生产进程间贯通 **NOT RUN**。不得判 T14 整票通过。异常注入沿用 [T12 范围](../T12/README.md)，重启验证边界同 [T13](../T13/README.md)。独立远程实测、三工作区矩阵、独立应用与安装版联验未在本票执行。
