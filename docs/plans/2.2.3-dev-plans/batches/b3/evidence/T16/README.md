# T16 · 仅 AISC 四类出口联验

2027-01-02 · [工单 #210](../../owners/wangyuncepu/tickets/T16.md) · [D-212 入口二，代理 P03](../../SPEC.md#testing-decisions--测试入口与成功标准) · [复用条件](../../TICKETS.md#验收与跨批交接)。基点 ab2ac2f1，独立工作树 2.2.3-b3-t16，Windows x64，Rust 1.100.1，Python 3.12.7。增加出口联验并修复宿主转发容器的作用域目录，默认接入与发布版本不变。

## 观测口径

- [Rust 入口](../../../../../../../workbench/src-tauri/src/host_proxy/scope.rs) 按 [D-223](../../../../DECISION.md#d-223--本机私有授权通道) 使用真实本地 CLI 子进程建立临时关联工作区 C。两次启用分别给受控核心指定不同 SOCKS5 接收方。主动确认关闭后重建管理器，重新发现并授权同一容器。第二轮仍使用同一个常驻 Serve 连接。未测试 Batch 4 的在线切换。
- [受控驱动](../../../../../../../tests/integration/docker/host_scope.py) 仅响应合成请求，不转发到外部网络。每个受管轮次核对 Workbench 发出的 10 次 GET。更新元数据和内嵌 CLI 版本各 1，安装包摘要和经过校验的合成文件各 1，订阅导入与刷新各 1，历史图片 1，常驻 CLI 的 MCP 与技能搜索各 1，独立 CLI 的技能详情归档 1。C 再发一个独立 TCP 标记。逐轮分别核对源站、DIRECT 接收端和两个宿主选点的有序记录。规则指定 DIRECT 的订阅请求单独计数。
- [T15 驱动](../../../../../../../tests/integration/docker/host_matrix.py) 提供 A 直连和 B 独立容器代理工作区。A、B 每轮各发一个独立标记。所有工作区关闭 Docker 管理挂载，读回同一镜像，直连工作区通过 Docker exec 事件核对节点管理调用次数。没有复用其他轮次的计数或将不可观测结果当成零。
- 独立 Python 进程和无头 Edge 每轮各访问一次源站。Edge 使用新的临时用户目录，不传代理参数。系统观察在启用前、第二次启用后和清理后进行，只在内存比对 WinINET、WinHTTP、DNS 服务器、路由和 Docker 引擎 HTTP、HTTPS、NoProxy 配置。
- 启用前与主动关闭后验证更新和订阅恢复原路径。受管扩展派发返回未接管，不触发原生第三方联网。停用和核心异常期间检查 C 的业务失败、直接绕行失败及容器内控制命令可执行。异常后必须恢复成功，新请求重新计数，不得重放旧请求。

## 本机首测与自动化

接收器未实现时自测报 NameError，补 SOCKS5 接收后 HTTP 首测报 RemoteDisconnected。补入合成 HTTP 响应后通过。Rust 首测分别缺少 App 和来宾入口 run，接线后未配置受管出口时各请求均失败，源站无连接。两项 Python 回环回归通过，含错投、漏收、重复及接收端已停止的拒绝。Rust 专项 1 通过，来宾测试默认忽略。

~~~powershell
. ./scripts/agent-env.ps1
python -I -B tests/integration/docker/host_scope.py --self-test
python -m pytest -q tests/test_host_scope.py
cargo test --offline --manifest-path workbench/src-tauri/Cargo.toml --lib host_proxy::scope
$env:VITEST_MAX_WORKERS='3'
pwsh -NoProfile -File scripts/agent-gates.ps1 -Scoped -Base ab2ac2f1
~~~

## 主实施者离线来宾复验

依 [D-218、D-219](../../guest.md#环境与基线) 仅在 b3-proxy-001 使用合成数据和 [T12 临时镜像](../../guest.md#t12-离线恢复)。Windows 与 Linux amd64 核心均为 v1.19.36。镜像原适配器早于 D-220。对照摘要后仅在 C 的临时可写层换成当前 [T07](../T07/README.md) 适配器。镜像本身未修改。来宾目录、Python、镜像和资源环境变量沿用 [T14](../T14/README.md#d-223-本机私有授权)。正常轮次通过后才允许按 [D-222](../../../../DECISION.md#d-222--测试核心异常停止与端口冲突) 单独选择 core，停止本轮拥有的核心。

~~~powershell
$env:AISC_TEST_OFFLINE_GUEST='b3-proxy-001'
$env:AISC_TEST_SCOPE='normal'
./t16.exe --ignored --exact host_proxy::scope::guest_scope --nocapture
~~~

| 实物 | SHA256 |
|---|---|
| t16.exe | 9a08dea963a279211204acac0a79cae82f6f034f35fc463fec976c250704aaed |
| host_scope.py | fe0c3cdb3b97fd488c067670b6616a6f0a83eaf9b07d478216aabb8b2e2becb4 |
| host_matrix.py | 4e41cdf1cd10b211f6bfbdafe12fb1ea815b5d0ee402eaded57d1e073d0509d8 |
| host_private.py | 11f90f8f257fa223a25b035271d67cefd2a3cdfc335b33097f28821866e8396d |
| host_recovery.py | 9dbb06ee792e5121197736e30119f848a19dea531526b2ae8289fafbcb32b341 |
| Windows 核心 | 2f36ba5c4168001334f949a3017a6baed7a31dafe106a0d5ac3f492eb1cebcad |
| Linux 镜像 | 13f8ad6388534e24da57dbd7edd367882a31eaaaabfbf3dea19ca77fc67d4c12 |
| 原适配器 | 270ed38026273f91a584c182f22985269672061622d70034d10993d14a34542a |
| 临时适配器 | 76fdb4034ad20531dcc69dc16253dcdb566bb8cbf821e51327224209bd17aa7b |

## 首次失败与作用域修复

最初的 t16-a 传输包 SHA256 为 79effdfcde88befe3a4811f71def6bdcac36e6371146247553a99ff2aa31733d。[原运行时](../T14/README.md#离线来宾生产进程路径) 的 application/runtime.py SHA256 为 2fef76e59d0a6a66f36c219d788fed2b588973c42d2a427187082f5f6bb325d6。三次正常路径验证均失败，未进行故障注入。

1. 首测 **FAIL**，退出 101，113.75 秒。基线的源站、DIRECT、选点一、选点二、A、B 实收依次为 8、1、0、0、1、1。C 启动、覆盖适配器成功。受管扩展调用报错，该轮未获得完整隔离计数。测试容器和核心均清理。
2. 第二次 88.11 秒，定位到 mcp-search 返回 WB_ERR_EXTENSIONS_DOWNLOAD。第三次 96.00 秒，固定错误类别为运行时离线处理扩展失败。两次均核实容器和核心无残留。
3. [转发器](../../../../../../../container/aisc-workspace-forward) 成为 PID 1 后，[启动脚本](../../../../../../../container/entrypoint.sh) 将配置目录导出给它自己的子进程。扩展调用所用的[作用域包装脚本](../../../../../../../src/aisc/application/cc_switch_provider.py) 仍从 PID 1 读取。先用合成 Docker 执行器获得启动环境，再用真实 Bash 读取。最初裸命令命中了不兼容的 Bash 入口，阳性对照也失败。改用 PATH 解析的 Git Bash 完整路径后，临时和项目作用域都复现退出 101，四目录阳性对照均成功。
4. [修复](../../../../../../../src/aisc/application/runtime.py) 只在新建 host_proxy 容器时提供四个既有目录变量，未传身份材料，也未从可能过期的运行时文件推断路径。临时作用域使用 /tmp/aisc-home，项目作用域使用 /root 下的数据挂载。目录变量为 CLAUDE_CONFIG_DIR、CC_SWITCH_CONFIG_DIR、CODEX_CONFIG_DIR、CODEX_HOME。已创建的旧宿主转发测试容器须重建才能获得该环境。[回归](../../../../../../../tests/test_runtime_authority.py) 对照启动脚本选出的实际目录及项目挂载。直连和独立容器代理仍由原入口选择目录。五组定向测试共 41 项通过。

~~~powershell
python -m pytest -q tests/test_runtime_authority.py tests/test_host_scope.py tests/test_host_matrix.py tests/test_host_proxy_private.py tests/test_managed_extensions.py --tb=short
~~~

复验仅替换 application/runtime.py，Windows 冻结文件 SHA256 c8991707cdb7eb829f293ddd5fd631a4714eb78a0d3dc47c8b855bd472254f6e。Git 按仓库规则规范化换行。

## 出口复测与清理复测

t16-b 传输包 SHA256 b21f6cf3d220e3ce3d44e62f9298e32427c0782359cacc8e1f4e40317770f75c。正常路径复测 159.28 秒，退出 101，**FAIL**。各阶段业务计数均符合预期，未发现额外请求，直连节点调用 0，三次设置快照相同，常驻 CLI 为同一连接，TCP、UDP 端口已释放，容器和核心为 0。最后删除临时目录失败。前三轮和本轮合计留下四个空测试目录。同包再测 142.91 秒，计数与前次相同，测试仍失败，确认删除空目录报 Win32 32。使用同一运行时重新验证 [T15](../T15/README.md)，86.77 秒通过。

| 阶段累计实收 | 源站 | DIRECT 接收端 | 宿主一 | 宿主二 | A 直连 | B 独立代理 |
|---|---:|---:|---:|---:|---:|---:|
| 启用前 | 8 | 1 | 0 | 0 | 1 | 1 |
| 选点一 | 10 | 2 | 11 | 0 | 2 | 2 |
| 主动关闭 | 18 | 3 | 11 | 0 | 3 | 3 |
| 选点二 | 20 | 4 | 11 | 11 | 4 | 4 |

Windows 合成子进程持有临时工作目录时，首测复现 Win32 32。仅改变子进程当前目录也不能释放启动目录。测试程序关闭 Serve、等待异步运行时结束后清理自己的临时目录。若首次清理失败，先核实目录为空，仅在 Windows 返回共享冲突时等待，最多五秒。非空、持续占用和业务断言失败仍判失败。Rust 定向复测 2 项通过，独立来宾测试默认忽略。

后续使用 t16c.exe，SHA256 08bd76531bfb7c7731d5333640a08505b91181f5eefc8b963bb253c547f1b47b。以合入 T15 的 bd53f66b 为基点，使用冻结 Rust 文件编译（scope.rs SHA256 562c1421595a94273cbc6f770d4888ae4db49b01a4409f9959bbdca9963a8182），保留 t16-b 的 Python 与镜像。传输包 t16-c1 的 SHA256 为 b60c851d6b278c18da04b9c8ec0cc5e21566a6e0c1bf0f05b1a0852182161731。

~~~powershell
$env:AISC_TEST_SCOPE='normal'
./t16c.exe --ignored --exact host_proxy::scope::guest_scope --nocapture
# 仅限上一步正常通过后，在已授权离线来宾单独执行
$env:AISC_TEST_SCOPE='core'
./t16c.exe --ignored --exact host_proxy::scope::guest_scope --nocapture
~~~

t16-c1 正常轮次 **PASS**，151.90 秒。四阶段累计实收与上表一致。更新与订阅启用前和主动关闭后各有 6 次源站请求，独立 Python 与 Edge 每阶段各 1 次。选点一、二各实收 11 次，其中应用 10 次，关联工作区 1 次。A、B 各实收 4 次。未观测到额外请求和直连工作区节点调用，常驻 CLI 仍为同一连接。设置快照均相同，停止与移除回执、TCP 和 UDP 端口释放、测试目录清理通过，容器和核心残留均为 0。

t16-c1 核心异常停止轮次 **PASS**，175.19 秒。先重新验证以上四阶段，各阶段实收与上表一致，再停止本次测试核心。以下为同一轮的后续累计计数。

| 阶段累计实收 | 源站 | DIRECT 接收端 | 宿主一 | 宿主二 | A 直连 | B 独立代理 |
|---|---:|---:|---:|---:|---:|---:|
| 异常停止 | 22 | 4 | 11 | 11 | 5 | 5 |
| 恢复后新请求 | 24 | 5 | 11 | 22 | 6 | 6 |

异常期间，受管更新、下载、订阅、图片和扩展调用均失败。源站只新增两次独立应用请求，规则 DIRECT 也未绕行。C 内的测试命令可执行，业务和直接绕行均失败。恢复后应用 10 次和 C 的 1 次新请求均到宿主二。无多余送达，A 无节点管理调用，系统与 Docker 代理配置快照一致，原常驻 CLI 保留。两次撤销回执、TCP 和 UDP 端口释放、测试目录清理通过。主实施者另核对并移除首测三次和修复后两次遗留的五个来宾空目录，最终容器和核心残留均为 0。

## Windows 范围门禁

- 以 ab2ac2f1 为基点，首次门禁 be4843f97cac **PASS**，581.17 秒，随后提交 5d4d4871。Python 2808 项和 310 个子测试通过，Rust 472 项通过、25 项忽略。
- 合入 T15 的 25c32e9b 形成 bd53f66b。PID 1 修复后仍以 ab2ac2f1 为基点，7b3d2d9ff019 **PASS**，543.98 秒，提交 67b5c99a。Python 2826 项和 310 个子测试通过，Rust 472 项通过、26 项忽略。两轮均有 Python 76 项跳过、2 项预期失败，Vitest 1177 项通过、4 项跳过。vue-tsc、计划一致性和本地链接通过，保留既有 i18n 孤立键提示。
- 仅改 Rust 来宾清理后，以 67b5c99a 为基点补跑范围门禁 e25ec75c933c **PASS**，143.33 秒，提交 c4b09904。Rust 473 项通过、26 项忽略，Vitest 1177 项通过、4 项跳过。vue-tsc、计划与链接检查通过。Python 沿用上一轮。工作树外的冻结程序和隔离编译副本未入提交。自动审批策略拒绝删除编译副本，保留现场。

## 范围边界

- 验证对象是 Windows 开发测试程序、真实 Python CLI、隔离 Docker 容器与独立进程。内嵌图片使用实际 Rust 读取入口，未启动可见 WebView2。未跑 NSIS 安装版、菜单点击、真实外部浏览站点、真实远端、第三方安装器、订阅热加载或全局 TUN。
- 独立应用使用本机回环 HTTP 对照，未测试公网 TLS、外部 DNS 或已配置企业代理的环境。停用后测试了更新和订阅原路径及受管扩展解除接管，未让普通扩展命令或图片访问外网。Docker 仅对照引擎三项全局代理值。没有覆盖 Docker 管理员权限主体。
- 证据仅用于本次受控开发联验。[T05](../T05/README.md)、[T06](../T06/README.md)、[T07](../T07/README.md) 与 [T14](../T14/README.md) 另列各自入口边界。未变更默认接入，未签收 Preview V07、安装与发布。
