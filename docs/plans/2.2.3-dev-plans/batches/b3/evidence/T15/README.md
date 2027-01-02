# T15 · 三工作区并发请求唯一送达

2027-01-02 · [#209](../../owners/wangyuncepu/tickets/T15.md) · [D-207 三方计数](../../INTAKE.md#代理-p04-接收方核验) · [D-212 入口二](../../SPEC.md#三工作区接收方核验) · [工单依赖](../../TICKETS.md)。基点 ab2ac2f1，承接 [T14 本机私有授权](../T14/README.md#d-223-本机私有授权)。

## 入口和判据

- [Rust 离线入口](../../../../../../../workbench/src-tauri/src/host_proxy/matrix.rs) 在独立空目录启用测试核心。C 工作区由受管本机 CLI 走 D-223 私有管道预检、启动、停止和移除。A 与 B 由 [来宾驱动](../../../../../../../tests/integration/docker/host_matrix.py) 分别调用 CLI 预检和启动命令函数。三者均使用临时作用域和关闭管理挂载的独立配置。逐一读取工作区、运行时、容器 ID 和网络选择，核实镜像 ID 相同且管理接口均未挂载。
- A 通过 Docker 的宿主映射访问来宾回环接收方。B 使用临时合成配置、镜像内原有订阅转换和 TUN。C 使用专用通道。B 与 C 发往同一 TEST-NET 目标，分别由容器和宿主选点送达两个独立回环 SOCKS 接收端。三个接收端只在本机应答，按监听入口记录实收，不依据标记选择路径。
- 每轮在三个同时运行的容器中分别启动 Python 客户端，核对运行时身份并清除代理环境变量，全部就绪后才统一放行。首轮每个接收端必须恰好收到自己的阳性对照，次轮使用另一组合成标记，各自发出一次请求。等待客户端和监听线程结束再按标记交叉计数。任何接收端异常、缺失、迟到校准、漏收、重复或错投均判失败。
- 对三条工作区路径与三个运行时 ID 逐对执行容器节点选择。仅 B 对本运行时允许，其余八种组合应在执行容器代理命令前拒绝。按完整容器 ID 从 Docker 事件核对实际执行次数，要求每个容器均有客户端执行记录，B 有一次节点命令，A 和 C 均为零。前端切换和丢弃过期结果另由面板回归覆盖。

## 本机合成回归

Windows x64、Python 3.12.7、Rust 1.100.1、Node 22.24.0。首次运行缺少驱动。仅实现计数时阳性通过，[十个反例](../../../../../../../tests/test_host_matrix.py) 全部未满足预期，补齐缺失、校准、唯一送达检查后通过。回环记录、Docker 事件计数和 Rust 入口先因缺少对应实现失败。补齐后 14 项本机测试通过，含真实回环同标记进入两个不同监听端。未指定离线来宾时驱动退出 2，Rust 入口默认忽略。

用仓内转换脚本核查合成配置，转换后 TUN 已开启，受控目标规则和末条 REJECT 均保留。另测管理挂载兼容 5 项、节点诊断和控制归属 34 项、代理面板 31 项，全部通过。没有在日常宿主启动容器或更改网络。

~~~powershell
. ./scripts/agent-env.ps1
python -m pytest -q tests/test_host_matrix.py --tb=short
python -m pytest -q tests/test_runtime_lifecycle.py -k socket --tb=short
python -m pytest -q tests/test_proxy_node_diagnostics.py --tb=short
cargo test --offline --manifest-path workbench/src-tauri/Cargo.toml --lib host_proxy::matrix
$env:VITEST_MAX_WORKERS='3'
Push-Location workbench
node 'C:/Program Files/nodejs/node_modules/npm/bin/npx-cli.js' vitest run src/features/usage/__tests__/proxyNodes.test.ts --maxWorkers=3
Pop-Location
pwsh -NoProfile -File scripts/agent-gates.ps1 -Scoped -Base ab2ac2f1
~~~

## 离线来宾

按 D-218、D-219 使用 [b3-proxy-001 与 T12 镜像](../../guest.md#t12-离线恢复)，沿用 T14 的受控开发资源和 CLI。AISC_TEST_ROOT 指向包含 src 和 tests 的离线测试根，AISC_TEST_HOST_BUNDLE、AISC_TEST_IMAGE、AISC_TEST_PYTHON 分别指向核验过的 Windows 资源、来宾镜像和 Python。仅主实施者操作离线来宾。

~~~powershell
$env:AISC_TEST_OFFLINE_GUEST='b3-proxy-001'
./t15.exe --ignored --exact host_proxy::matrix::guest_matrix --nocapture
~~~

| 冻结文件 | SHA256 |
|---|---|
| 镜像 | 13f8ad6388534e24da57dbd7edd367882a31eaaaabfbf3dea19ca77fc67d4c12 |
| t15.exe | 97edd2311ea53e544e961f6921d180399a5ff64709658cb810f96e8720a591f9 |
| host_matrix.py | 4e41cdf1cd10b211f6bfbdafe12fb1ea815b5d0ee402eaded57d1e073d0509d8 |
| 首次传输包 | c2de009be2f8b73b1056a45a52f0cf5c4707fc1720e86afa0605cdb1d97f165d |

主实施者首测 **PASS**，111.21 秒，退出 0。三个工作区分别读回，镜像 ID 一致，管理挂载 0。三次阳性对照分别实收一次。业务请求预期和实测一致，按请求来源逐行统计如下。

| 工作区 | 直连接收方 | 容器代理接收方 | 宿主代理接收方 |
|---|---:|---:|---:|
| A 直连 | 1 | 0 | 0 |
| B 容器代理 | 0 | 1 | 0 |
| C 宿主代理 | 0 | 0 | 1 |

B 的合法选择成功一次，跨工作区拒绝 6 次，非容器代理工作区对自身的选择拒绝 2 次。按 A、B、C 顺序，容器节点命令实执行 0、1、0 次。三个运行时均已移除，C 撤权并释放 TCP、UDP 端口，临时目录已清理，容器和核心进程残留均为 0。

## 证据范围

本票验证同时存在的三个本机工作区的 TCP 出口、命令层控制和容器节点执行次数。界面切换沿用合成 IPC 回归。远程禁用和派发拒绝见 [T08](../T08/README.md) 及 [T14](../T14/README.md)，专用通道身份拒绝和管理隔离见 [T11](../T11/README.md)。本次未运行独立远端、身份拒绝、故障、安装版或 Preview V07，不覆盖受信任的 Docker 管理员。P03 独立应用及 P05 的其他判据分别取证，不能由本矩阵推断。

## 门禁

实现 817ace25。基点 ab2ac2f1，范围门禁 602be5391d20 **PASS**，613.86 秒。Python 2820 项和 310 个子测试通过，76 跳过，2 预期失败。Rust 471 通过，25 忽略。Vitest 1177 通过，4 跳过。vue-tsc、计划一致性和本地链接检查通过，保留已有 i18n 孤立键提示。
