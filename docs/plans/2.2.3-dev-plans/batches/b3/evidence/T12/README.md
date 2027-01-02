# T12 · 原容器断线保护与有限恢复

2027-01-02 · [#206](../../owners/wangyuncepu/tickets/T12.md) · [D-212 入口二、代理 P06](../../SPEC.md#testing-decisions--测试入口与成功标准) · [验收边界](../../TICKETS.md) · 开工基点 be4402a0，合入仅更新证据的 8657936b。Windows x64，Python 3.12.7，Rust 1.100.1。测试仅用独立夹具与合成身份。

## 实现与可观测结果

- [宿主监督者](../../../../../../../workbench/src-tauri/src/host_proxy/recovery.rs) 在启用后独立于设置窗口检查核心归属、控制响应、双协议入口与通道心跳。核心中断停掉自有实例并使旧出口失效。入口失效或认证中断时先撤销该入口，再经 T11 所有者恢复。每次仅重建核心或授权，业务请求不会进入重试队列。恢复间隔 1、2、4、8、15 秒，分别显示 Workbench 和受影响的工作区及运行时短标识、错误类别、次数。设置页沿用原启用操作提供手动重试，其他健康通道无需重新授权。
- [运行时](../../../../../../../src/aisc/application/runtime.py) 重新授权前后核对本地 Docker、登记、工作区路径、工作区键、运行时、容器完整 ID、标签、管理挂载和运行状态。身份变化撤回授权。沿用 [T11](../T11/README.md) 的一次性交付及撤权、[T10](../T10/README.md) 的 TCP、UDP、DNS 和 IPv6 接收方。[容器入口](../../../../../../../container/aisc-workspace-forward) 保留 PID 1、原工作区进程和默认拒绝，清空旧端口白名单后只替换转发子进程。健康目标仅在本次核心的专用验证地址应答。
- 受控驱动经私有管道装配，不对外声明能力，不改变 Serve 4、普通启动参数、版本或默认出站。主动关闭确认、重启后重新发现、生产入口分别归 T13 和 T14。真实终端标签与完整安装版手测归 Preview V07。

## 本机红绿记录

1. [运行时生命周期](../../../../../../../tests/test_runtime_authority.py) 首测缺少 reauthorize_host_runtime。实现后测试覆盖保留容器、拒绝身份变化、授权中归属变化后撤权。下列 pytest 通过 107 项及 6 个子测试。
2. Rust 首测缺 Recovery 和状态中的恢复进度。补齐后以临时时钟从受管出口和启用代次核对 1、3、7、15、30 秒的五次尝试，额外一小时无第六次，手动重试发起新代次。来宾驱动首编译缺 RuntimeOwner 和 T10 接收入口可见性，接线后本机模拟 1 通过，来宾 1 忽略。
3. [设置页](../../../../../../../workbench/src/features/settings/__tests__/SettingsForm.test.ts) 首测宿主仍可用时没有受影响工作区标识。接入恢复进度和手动重试后，设置页及 token、分层契约共 39 项通过。默认 npx.cmd 调用的全局 npm 依赖缺失，改用 Node 直接执行工具链的 npx-cli.js。当前工具链没有 rustfmt，未安装额外组件。

~~~powershell
. ./scripts/agent-env.ps1
python -m pytest -q tests/test_runtime_authority.py tests/test_runtime_lifecycle.py tests/test_runtime_host_proxy.py tests/test_runtime_commands.py tests/test_build_network_contracts.py
cargo test --offline --manifest-path workbench/src-tauri/Cargo.toml --lib host_proxy::recovery -- --nocapture
Push-Location workbench
node 'C:/Program Files/nodejs/node_modules/npm/bin/npx-cli.js' vitest run src/lib/__tests__/tokens.test.ts src/domain/__tests__/layerContract.test.ts src/features/settings/__tests__/SettingsForm.test.ts --maxWorkers=3
Pop-Location
$env:VITEST_MAX_WORKERS='3'
pwsh -NoProfile -File scripts/agent-gates.ps1 -Scoped -Base be4402a0
~~~

## D-218、D-221、D-222 离线开发复验

只在 b3-proxy-001 执行。按 [T09 增量层与环境](../T09/README.md#离线来宾复验) 重建当前入口，使用 [T01](../T01/README.md) 与 [T02](../T02/README.md) 的离线开发资源。关闭 Docker 管理挂载。复制同一工作树 src/aisc、[共享驱动](../../../../../../../tests/integration/docker/host_channel.py) 与 [恢复驱动](../../../../../../../tests/integration/docker/host_recovery.py)。程序与容器镜像均不入仓。以下为范围门禁前冻结的 Windows 工作树 SHA256。

| 制品 | SHA256 |
|---|---|
| t12.exe | 2ec54f1aee4d8e43bff3c204f7260d7605be3c13280811a3a9ce3fcba3e30ec9 |
| container/aisc-workspace-forward | 7ba35e8920d1f29a211d6f3550d05519bd238553617161ab95441a51616ca0d1 |
| host_channel.py | e3b755c872ebf91a8d25eb27a1f2aa39b2b7e739be604d6f672554ea91e7c3f7 |
| host_recovery.py | 3787f90510c3e3ea0c03a842de9c9d3de49fe27a35c5e24cae060ca3556e9696 |
| runtime.py | 4cce00253a2f8941fa1faf2a345537ffb6416f266f4f5f28631d447986348f95 |

~~~powershell
$env:AISC_TEST_OFFLINE_GUEST='b3-proxy-001'
./t12.exe --ignored --exact host_proxy::dual_stack::guest_workspace_delivery --nocapture
# 仅在以上正常路径通过后分次独立选择 rotation、core 或 port
$env:AISC_TEST_RECOVERY='rotation'
./t12.exe --ignored --exact host_proxy::recovery::guest::guest_recovery --nocapture
~~~

每个场景先确认四类正常送达，再单独改变自有测试入口的合成密钥、停止本次自有核心或占用已分配的回环端口。轮换场景前五次以不匹配的合成工作区身份复核，耗尽后手动恢复。预期失败流量无回应，独立宿主测试端口无法绕行，原 shell 和控制仍可用。恢复后核对同一容器和新密钥，四类新请求各一次且无额外请求，释放两组 TCP、UDP 端口，清理容器及夹具。冻结时来宾实测为 **NOT RUN**，随后由主实施者独立复验，见下节。P06 仍需 T13 的主动关闭与重启验证。

## 门禁与快照

本机工具链在 Git Bash 中直接执行 npx vitest run src/lib/__tests__/tokens.test.ts src/domain/__tests__/layerContract.test.ts，2 个文件共 7 项通过。独立执行 tools/vendor-verify.sh，618 项匹配。首次范围门禁 41be47df49a2 启动后因离线打包需要将驱动加入 Git 索引，输入快照发生变化。该轮各项检查退出 0，报告为 **UNKNOWN**，不作为签收依据。

实现与来宾证据提交 d0816074。以 be4402a0 为基点，固定快照门禁 5d8942a26cb3 **PASS**，用时 579.73 秒。Python 2793 项及 310 个子测试通过、76 跳过、2 预期失败。Rust 464 通过、21 忽略。Vitest 1168 通过、4 跳过。vue-tsc、618 项供应商摘要、计划与本地链接检查通过，保留已有 i18n 孤立键提示。

## 离线来宾实测

主实施者在授权离线来宾独立执行，沿用上表程序、驱动及容器入口，镜像 SHA256 为 13f8ad6388534e24da57dbd7edd367882a31eaaaabfbf3dea19ca77fc67d4c12。四组分别执行，均退出 0。

| 场景 | 用时 | 实测 |
|---|---|---|
| D-218 正常路径 | 36.18 秒 | PASS，私有交付和握手成功，TCP、UDP、DNS、IPv6 各 1 次，额外 0 次，清理完成 |
| D-221 合成身份轮换 | 72.95 秒 | PASS，检测为认证中断，连续 5 次拒绝错误身份，达到上限后以正确身份手动恢复 |
| D-222 自有核心停止 | 41.79 秒 | PASS，检测为核心中断，自动重启并重新授权 |
| D-222 占用自有入口 | 34.55 秒 | PASS，检测为端口失效，重新分配并完成授权 |

三次中断均确认失败请求没有得到响应，绕行到受控宿主端口被拒。原容器和 docker exec 启动的同一 /bin/sh 在中断与恢复后仍有响应，shell 进程和变量保持。恢复后换密钥，核对私有交付，TCP、UDP、DNS、IPv6 各实收 1 次，无额外请求，TCP 与 UDP 端口均释放。临时目录与容器已移除，另查容器、核心进程均为 0。此处证明 shell 连续性，Workbench 实际标签和安装版仍为 **NOT RUN**。
