# T13 · 关闭前确认影响与存量恢复

2027-01-02 · [#207](../../owners/wangyuncepu/tickets/T13.md) · [D-212 入口一、二，代理 P02 与 P06](../../SPEC.md#testing-decisions--测试入口与成功标准) · [工单边界](../../TICKETS.md)。基点 30d9d2e3。Windows x64，Python 3.12.7、Rust 1.100.1，临时数据根和合成身份。

## 操作与判断

- [设置页](../../../../../../../workbench/src/features/settings/SettingsForm.vue) 从宿主状态显示受影响的工作区名称和工作区、运行时短标识。取消不发关闭命令。前端只把确认过的列表版本传回本机 Tauri 命令，关联增删或另一窗口关闭后须重新确认。中英文提示分别说明应用恢复原网络、工作区停止重连、保留会话和断线保护。
- [宿主管理器](../../../../../../../workbench/src-tauri/src/host_proxy.rs) 复用 [T12 关联表](../../../../../../../workbench/src-tauri/src/host_proxy/recovery.rs)，与重连和退出串行核验列表。主动关闭保存关闭偏好、清除待重试任务、撤销入口并保留工作区身份和所有者。完全退出释放关联，保留启用偏好。重新启用只经所有者换发授权，工作区切换网络仍需明确操作。
- [Python 运行时](../../../../../../../src/aisc/application/runtime.py) 只读遍历当前数据根已有登记，跳过重解析路径和非关联项，核对本机 Docker、工作区、登记名、运行时、完整容器 ID、容器标签、入口、管理挂载和运行状态。发现本身不发授权。每次恢复再次通过 reauthorize_host_runtime 执行交付前后复核，宿主核对新通道握手和身份。发现的关联在禁用偏好下继续保护，启用时才申请授权。
- T13 使用受控私有驱动，生产启动和 CLI 串接归 T14。Serve 4、默认能力、出站策略、容器入口和网络设置未改。独立工作区、其他应用的实际出口矩阵分别归 T15、T16。完整安装版、进程级退出与可见会话标签归 Preview V07。

## 本机红绿与复跑

1. [运行时回归](../../../../../../../tests/test_runtime_authority.py) 初测夹具因 Windows 双摘要锁路径过长未进入断言，改用短临时数据根后确认缺少存量发现函数。接线后检查发现不授权、管理挂载不匹配和容器归属变化均拒绝。相关 Python 用例共 108 项及 6 个子测试通过。
2. Rust 初编译缺少存量恢复、影响列表和按列表确认的接口。补齐后验证无确认、过期确认、主动关闭保留关联和退出后拒绝恢复。临时时钟推进至 1、3、7、15、30、3600 秒未产生新代次，首次发现已关闭状态再退出后仍有旧影响列表。修正退出清理后 3 项通过，2 项来宾专用测试忽略。异常中断实测另见 [T12](../T12/README.md)。
3. [设置页回归](../../../../../../../workbench/src/features/settings/__tests__/SettingsForm.test.ts) 首测关闭时未弹出影响列表。接线后验证两项关联、取消不关闭、确认后保护提示、重连中关联变化重审。含主题令牌和分层契约 41 项通过。另在 Git Bash 单独运行 npx vitest run src/lib/__tests__/tokens.test.ts src/domain/__tests__/layerContract.test.ts，7 项通过。

~~~powershell
. ./scripts/agent-env.ps1
python -m pytest -q tests/test_runtime_authority.py tests/test_runtime_lifecycle.py tests/test_runtime_host_proxy.py tests/test_runtime_commands.py tests/test_build_network_contracts.py
cargo test --offline --manifest-path workbench/src-tauri/Cargo.toml --lib host_proxy::recovery -- --nocapture
Push-Location workbench
node 'C:/Program Files/nodejs/node_modules/npm/bin/npx-cli.js' vitest run src/lib/__tests__/tokens.test.ts src/domain/__tests__/layerContract.test.ts src/features/settings/__tests__/SettingsForm.test.ts --maxWorkers=3
Pop-Location
$env:VITEST_MAX_WORKERS='3'
pwsh -NoProfile -File scripts/agent-gates.ps1 -Scoped -Base 30d9d2e3
~~~

## 离线来宾正常路径

仅由主实施者按 D-218、D-219 在 b3-proxy-001 执行，复用 [T12 环境与镜像](../../guest.md#t12-离线恢复)。[Rust 入口](../../../../../../../workbench/src-tauri/src/host_proxy/recovery/guest.rs) 使用独立临时偏好目录，[重启驱动](../../../../../../../tests/integration/docker/host_restart.py) 使用独立数据根、关闭管理挂载。仅使用合成请求和测试核心，未安排故障注入。冻结时来宾结果 **NOT RUN**，后续实测以[来宾记录](../../guest.md)为准。

| 文件 | SHA256 |
|---|---|
| t13.exe（首次冻结） | f454732d5dedf6738c760bacdf44ece303792613f83f86125311cb5e69281150 |
| t13b.exe（补退出后影响列表清理及回归） | 0067e0e1bdd0873a76d0757816634c656c11f9dde860c9dda0341ca383ab6116 |
| host_channel.py | e3b755c872ebf91a8d25eb27a1f2aa39b2b7e739be604d6f672554ea91e7c3f7 |
| host_recovery.py | 052ac979424cb930af792c9b622c7fd85305127f30ded123330f126b443b1449 |
| host_restart.py | 0d63b3c9c81307f8b7c58b2594cad887ef2720cc62533dc52a411b4593bf2a69 |
| runtime.py | 9aedaf11a3d93e677d5a1b0d44c9cd546bd3b5272d00a846d5bb7709ffbf3096 |
| data_root.py | f50991c4ee45ebbc0d0d9589da40b9cd04bcb1b08ca839993e916afa0fbfeb8b |

~~~powershell
$env:AISC_TEST_OFFLINE_GUEST='b3-proxy-001'
./t13b.exe --ignored --exact host_proxy::recovery::guest::guest_restart --nocapture
~~~

预期未确认时原通道正常，确认关闭后再启动保持禁用，手动启用后重新授权，完全退出再启动按偏好重新授权。三轮 TCP、UDP、DNS、IPv6 各实收一次，额外为零。两次中断均验证原 shell 存活、受控业务和直连绕行失败、端口释放。同一容器内两次更换合成密钥，最后核对测试容器、目录和核心清理。启动测试在同一测试进程内重新构造应用管理器。

## 来宾实测和范围门禁

主实施者使用上表 t13b.exe 和传输包 SHA256 aa206f63650165c00e934a6f50341dfaaafd4f070730c015d9f4ed74a2ce7520，核对构建上下文一致后复用 T12 镜像 SHA256 13f8ad6388534e24da57dbd7edd367882a31eaaaabfbf3dea19ca77fc67d4c12。首次运行 **PASS**，99.91 秒，退出 0。

| 观察点 | 结果 |
|---|---|
| 影响列表与取消 | 一个关联项，未确认时原授权保持，四类请求各送达 1 次 |
| 主动关闭与关闭偏好重启 | 业务和直连绕行均失败，原 shell 可用，重启保持禁用。手动启用后原容器换密钥，四类请求各送达 1 次 |
| 完全退出与启用偏好重启 | 中断期间业务和直连绕行均失败，原 shell 可用。重启后复核同一容器并换密钥，四类请求各送达 1 次 |
| 交付与清理 | 私有交付通过，重新授权合计 2 次，额外送达 0 次。原 shell 一致，TCP、UDP 端口释放，夹具已清理，容器和核心进程均为 0 |

实现提交 73d3b618。以 30d9d2e3 为基点，固定快照范围门禁 629737522421 **PASS**，用时 439.03 秒。Python 2794 项及 310 个子测试通过、76 跳过、2 预期失败。Rust 466 通过、22 忽略。Vitest 1170 通过、4 跳过。vue-tsc、计划与本地链接检查通过，保留已有 i18n 孤立键提示。

本轮核实了受管出口句柄的恢复与失效。没有对 Workbench 实际外部请求、其他独立应用及可见标签作安装版判定。取消动作由设置页测试核对，来宾从宿主管理器核查未确认时原通道送达。
