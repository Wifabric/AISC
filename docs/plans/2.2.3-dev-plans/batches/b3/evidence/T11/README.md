# T11 · 身份隔离、轮换与撤销

2027-01-02 · [#205](../../owners/wangyuncepu/tickets/T11.md) · [D-212 入口二及 P05、P06](../../SPEC.md#testing-decisions--测试入口与成功标准) · [依赖与验收](../../TICKETS.md) · 开工基点 ca775f7f。

## 接线与边界

- 仅受控入口向 [运行时](../../../../../../../src/aisc/application/runtime.py) 传递授权和撤权回调。启动和读回前核对本机 Docker、工作区、运行时、完整容器 ID、所有权、专用入口与管理挂载。交付或登记失败时先撤权再清理。停止、销毁和自动更换旧镜像先要求宿主确认撤权。受控重建及切换沿用停止后替换流程，核实工作区与旧容器再换代。未授权的普通启动或重启仍拒绝。协议、默认能力与版本不变。
- [宿主端](../../../../../../../workbench/src-tauri/src/host_proxy/workspace.rs) 每次建立重新取随机数并绑定独立授权。仅交付一次，失败释放。撤权按三项身份核对，删除对应入口并复核 TCP、UDP。迟到的旧句柄无法按回收后的端口误删新入口。沿用 T10 的 Windows 接收套接字阻塞模式修正。
- 密钥只经受控管道和容器专用标准输入交付。[诊断包](../../../../../../../workbench/src-tauri/src/doctor.rs) 导出时按公开字段重建宿主代理事件，转发容器尾日志只保留固定阶段。容器 root 仍可能读到自己的临时身份。D-219 实测关闭 Docker 管理接口，不覆盖受信任管理员。D-213 默认能力仍关闭。
- 受控重建会更换容器，不保留可写层。终端连续性、故障重连、重启恢复和生产装配分别留给 T12–T14。测试只覆盖新请求的认证，尚未验证撤权时已建立的长期传输。

## 本机首测与回归

Windows x64、Python 3.12.7、Rust 1.100.1。使用独立工作树和合成 Docker 夹具。未在日常宿主启动转发容器、代理或改动网络。

1. [生命周期测试](../../../../../../../tests/test_runtime_authority.py) 首测缺 HostRuntimeAuthority。补移除撤权后，超时测试先因 CliError 的 message 字段断言方式修正，随后确认就绪超时未撤权。再测停止缺受控参数。补重建后配置夹具缺 schema_version 导致管理开关回到默认值，修正后重建与切换均保持关闭。交付中容器归属变化首次未被拦截，补登记前核对后通过。
2. 诊断包序列化首测仍含合成敏感标记。增加导出时事件裁剪和转发阶段白名单后，原用例通过。Rust 授权测试首编译缺 clone、revoke，补齐后可编译。真实核心测试按下节单独运行。
3. 下列定向 pytest 通过 92 项和 6 个子测试。首轮门禁时来宾试验为 **NOT RUN**，后续开发侧实测见下节。安装版和 Preview V07 仍为 **NOT RUN**，不能签收 P05、P06。

~~~powershell
. ./scripts/agent-env.ps1
python -m pytest -q tests/test_runtime_authority.py tests/test_runtime_lifecycle.py tests/test_runtime_host_proxy.py tests/test_runtime_commands.py
cargo test --offline --manifest-path workbench/src-tauri/Cargo.toml --lib doctor::tests::diagnostic_bundle_serializes_every_section_key -- --exact
$env:VITEST_MAX_WORKERS='3'
pwsh -NoProfile -File scripts/agent-gates.ps1 -Scoped -Base ca775f7f
~~~

## 离线来宾复验命令

只在 D-218、D-221 指定的 b3-proxy-001 运行。使用 [T09 Dockerfile、离线上下文和环境变量](../T09/README.md#离线来宾复验)，容器入口、src/aisc 与 [受控驱动](../../../../../../../tests/integration/docker/host_identity.py) 必须与本次测试程序来自同一版。核心摘要沿用 [T01](../T01/README.md#来源与许可) 和 [T02](../T02/README.md#实测)，限开发验证。未修改正式包。

~~~powershell
$env:AISC_TEST_OFFLINE_GUEST='b3-proxy-001'
$env:AISC_TEST_CHANNEL_DENIAL='1'
./t11.exe --ignored --exact host_proxy::workspace::identity_tests::revoke_requires_the_current_workspace_runtime_and_container --nocapture
./t11.exe --ignored --exact host_proxy::workspace::identity_tests::guest_workspace_authorization --nocapture
~~~

预期两个工作区各自实收。非关联工作区用临时客户端和合成身份作正反对照，正确身份每次实收 1，缺失、双向跨入口、旧密钥到新入口、切换和销毁后的身份每次实收 0，管理读取拒绝。每次轮换前后另一工作区仍可送达。核对三次 TCP、UDP 释放、日志和进程参数无合成密钥、最终容器全部移除。探针失败、计数缺失或观测点退出不计为零。

## 冻结快照与来宾夹具

首轮实现提交 12872d8c，范围门禁 e6cd1a856606（基点 ca775f7f）PASS。Python 2782 项和 310 个子测试通过、76 跳过、2 预期失败。Rust 461 通过、17 忽略。Vitest 1167 通过、4 跳过。vue-tsc、计划和文档链接检查通过，保留既有 i18n 提示。门禁同轮 Rust 测试程序 SHA256 为 df4aba3738e99bebc8be86b230fb4ae51a293af2e5e015a3f474030cff70eca8。已按门禁输出路径复制，核对用例清单并独立重跑诊断包测试通过。二进制不入仓。

主开发反馈 D-218 来宾拒绝绑定 Python 临时目录。改用与 T10 共用的 [fixture_root](../../../../../../../tests/integration/docker/host_channel.py)，在测试根创建唯一普通子目录，退出核实路径后清理。不调整权限。复验时同时复制 host_channel.py 与 host_identity.py。已在本机用隔离解释器检查夹具创建、移除和探针语法，未执行 Docker 挂载。来宾结果另记。

夹具修订 0dcaa2d7 在范围门禁 0afa53b56a5b 通过，实测数量与上轮相同。合入集成分支 3fc68aa0 后同步 [T10](../../owners/wangyuncepu/tickets/T10.md) 复验使用的容器进程参数观察。来宾 Docker 不支持该次 docker top 参数组合，因此改在受控容器内核对进程参数。检查 PID 1 和观察程序均被采集，命令行内容只在内存中比较，不进入日志与证据。

使用原门禁测试程序和 T09 离线增量层复验时，Windows 工作树 host_channel.py 的 SHA256 为 9e8f0f9de246cc96cae0f730dfa26dd494c69d2bcdf5ba3392c7a8e2de1b0bc2，host_identity.py 为 49268b11936bebe71aa7b19a3ba892daeea61c03639dae22fa56ab86be7944ff。两份脚本及容器内探针均通过语法检查。来宾操作与结果见[开发联验记录](../../guest.md#t11-身份隔离首测)。

## D-218、D-221 来宾首测

主开发授权，开发侧通过 PowerShell Direct 在 b3-proxy-001 执行，T09 全新离线增量层 65d063957e4b，程序及两份驱动见上节。第一次 **FAIL**，66.31 秒，退出 101。授权工作区 A、B 的业务各实收 1，非关联工作区携带正确合成身份的阳性对照退出 1、实收 0，后续阴性对照未执行，不能据此判定拒绝生效。受控容器和夹具清理成功，复核核心与容器均为 0。首轮未输出代理原始日志，阳性对照失败的具体原因 **UNKNOWN**。

复测把非关联对照入口改为与 T10 一致的 TCP 隧道映射，向同一受控目标发同一请求，去除额外 HTTP 握手。失败时仅回报固定阶段与错误类别。保留原计数及正确身份对照要求。

第二次 **FAIL**。驱动 d0f97e85，86.09 秒。A 和 B 各 1，非关联阳性对照退出 1、实收 0。探针已启动、完成配置并连接本地监听，未返回正确业务响应，后续拒绝对照没有证据。清理完成。增加网关映射对照、直达监听验证和 A 二次发送，区分主入口失效和控制实例路径。

第三次 **FAIL**。驱动 eef95c2e，94.61 秒。A、B、A 复测和失败对照后的 A 分别实收 1。无身份与管理读取均实收 0，管理端返回 401。控制实例的主机名解析与入口 IPv4 相符，两个正确身份经临时 TCP 映射都出现连接重置，实收 0，不能用此客户端证明错误密钥被拒。清理完成。

第四次 **PASS**。驱动 SHA256 为 285e20f966e7af6473bdfd44d4ce608b128785ed876cb622745c9821d5c046d5，148.76 秒。临时客户核心写入配置后等 1 秒才连接该客户的本地监听，减少启动竞态。原工作区的通道握手和业务请求都没有重发。同步对齐转发策略，临时客户警告仅在私有进程管道中匹配固定错误类别。因多处测试条件同步变化，无法把前三次失败唯一归因于启动时序。

| 观测项 | 受控出口各次实收 |
|---|---|
| A、B、A 再发、控制实例正确身份 | 1、1、1、1 |
| 无凭据、管理读取（401）、A 身份到 B、B 身份到 A | 0、0、0、0 |
| B 再发、旧身份到新入口、重建后的 A、新身份阳性对照 | 1、0、1、1 |
| 轮换后的 B、A 切换后旧身份、切换后的 B、销毁后的 B 身份 | 1、0、1、0 |

各客户端检查退出码均为 0，共实收 9 次。合成密钥未见于容器 inspect、日志或进程参数。三个入口的 TCP 与 UDP 均释放，临时容器、夹具均清理，复核核心和容器为 0。本轮覆盖 T11 新请求和显式重建。长期连接、故障恢复、安装版及 Preview 仍为 **NOT RUN**。

同一夹具独立复测 **PASS**，134.34 秒，16 项计数与上表一致。另跑错误工作区、运行时、容器身份不得撤权及单次交付用例，7.95 秒 **PASS**。

## 合入 T10

- 驱动及证据提交 4df3ee98，增量门禁 87505e8acdce（基点 86cf33a0）PASS。Python 2791 项与 310 个子测试通过、76 跳过、2 预期失败，计划和链接检查通过。该轮仅驱动及文档，Rust 与前端沿用前两轮范围门禁。
- 合入 8ec227c6，保留双栈探针、进程参数核查与 T11 私有授权回调。T09、T10 共用后台撤权确认，以便业务送达前回滚。重跑上列定向 pytest 并加 tests/test_build_network_contracts.py，105 项和 6 个子测试通过。Rust 编译、四个用例清单及诊断包定向用例通过。
- 合并后程序 t11-integrated.exe 的 SHA256 为 c0f2b4666377af99c8e4be75f6f461527ad4401035e091fc3e5495fd311ae8d3。T10 [已验镜像](../T10/README.md) 54a008ed，转发入口 882831ee，合并后 host_channel.py 为 e3b755c872ebf91a8d25eb27a1f2aa39b2b7e739be604d6f672554ea91e7c3f7，host_identity.py 仍为 285e20f9。使用同一来宾环境，替换为合并版 src/aisc 与两份驱动。下列合并后实测结果由[开发联验记录](../../guest.md)单列，合并前结果不能代签。

~~~powershell
./t11-integrated.exe --ignored --exact host_proxy::workspace::tests::guest_workspace_tcp_delivery --nocapture
./t11-integrated.exe --ignored --exact host_proxy::dual_stack::guest_workspace_delivery --nocapture
./t11-integrated.exe --ignored --exact host_proxy::workspace::identity_tests::guest_workspace_authorization --nocapture
~~~
