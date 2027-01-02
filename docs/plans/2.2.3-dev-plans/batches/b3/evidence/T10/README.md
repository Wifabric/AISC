# T10 · 工作区 UDP、DNS 和 IPv6 开发验证

2027-01-02 · [工单 #204](../../owners/wangyuncepu/tickets/T10.md) · [D-212 入口二和代理 P05](../../SPEC.md#testing-decisions--测试入口与成功标准) · [依赖与验证边界](../../TICKETS.md)。起点 `ca775f7f`，代码和本页首次提交同版。仅使用 [T01 受控 Windows v1.19.36 副本及摘要](../T01/README.md#来源与许可)，Windows 10 x64、Python 3.12.7、Rust 1.100.1。

## 范围

- [T09](../T09/README.md) 的 TCP 和 UDP 共用一个运行时回环端口和临时身份。HTTP 选点仍拒绝 UDP。仅测试装配可选用受控 SOCKS5 出口，出站和解析目标由宿主指定。工作区只收到本通道授权和解析器地址，不向普通 CLI 或协议 4 声明可用。
- 只有受控启动的 host_proxy 容器使用回环 DNS 和容器内 IPv6 参数。解析请求通过 [mihomo 端口转发](https://github.com/MetaCubeX/mihomo/blob/v1.19.36/listener/config/tunnel.go) 经同一通道送往宿主指定的解析目标。未配置其他解析器。容器启动时检查实际解析器，继承容器内 IPv4 和 IPv6 出站保护。保留本地控制和网关响应，不设置 Windows、Docker 引擎或其他工作区的 DNS。
- [受控接收端](../../../../../../../workbench/src-tauri/src/host_proxy/dual_stack.rs) 检查指定的 TCP、UDP、DNS、IPv6 目标与响应，按类计数。未收到、重复、错投或未释放端口均失败。测试用地址只出现在夹具中。Docker 管理接口挂载关闭。

## 首测和复验

1. 工作区启动回归先后因没有指定 DNS、没有启用容器内 IPv6 失败。早期测试地址改为容器回环后再次看到旧值失败，改用唯一回环解析器并禁用继承的搜索后缀。定向 pytest 101 项和 6 个子测试通过。
2. Rust 接收端首次编译缺少受控 SOCKS5 装配，报 E0599。补齐后，双 Windows 核心的首次真实 SS2022 认证超时。独立套接字复现 Windows 上带超时的 MSG_WAITALL 报 10045。改为定长读取后认证仍超时。将 Windows 非阻塞监听器接收的连接显式切回阻塞模式，保留读写超时，认证通过。首次回环复验 TCP、UDP、DNS、IPv6 目标各 1 次，额外请求 0 次，TCP 和 UDP 均可重新绑定。
3. 本地夹具使用第二个独立 Windows 核心、临时目录及回环端口映射，直接发合成 DNS 报文。该层不经过 Linux TUN、容器系统解析器或 Docker 网关，不能据此签收完整 P05。

从仓库根设置 AISC_TEST_HOST_BUNDLE 指向 T01 开发副本的 staging/aisc-bundle 后运行。

```powershell
. ./scripts/agent-env.ps1
$env:AISC_TEST_ROOT=$PWD.Path
$env:AISC_TEST_PYTHON=(Get-Command python.exe).Source
python -m pytest -q tests/test_runtime_host_proxy.py tests/test_runtime_lifecycle.py tests/test_runtime_commands.py tests/test_build_network_contracts.py
cargo test --offline --manifest-path workbench/src-tauri/Cargo.toml --lib host_proxy::dual_stack::loopback_workspace_delivery -- --ignored --exact --nocapture
$env:VITEST_MAX_WORKERS='3'
pwsh -NoProfile -File scripts/agent-gates.ps1 -Scoped -Base ca775f7f
```

## D-218 离线来宾复验

仅限 b3-proxy-001。按 [T09 离线来宾步骤](../T09/README.md#离线来宾复验) 复用 [Dockerfile](../T09/Dockerfile) 和 [T02 amd64 核心摘要](../T02/README.md#实测)。构建上下文使用本提交 container/entrypoint.sh 和 container/aisc-workspace-forward，离线构建名 aisc-b3:t10。同提交 src/aisc 和 [驱动](../../../../../../../tests/integration/docker/host_channel.py) 放入 AISC_TEST_ROOT，按 T09 设置环境，AISC_TEST_IMAGE 改为 aisc-b3:t10，不设置 AISC_TEST_CHANNEL_DENIAL。

```powershell
./t10.exe --ignored --exact host_proxy::workspace::tests::guest_workspace_tcp_delivery --nocapture
./t10.exe --ignored --exact host_proxy::dual_stack::guest_workspace_delivery --nocapture
```

两次测试分别新建独立工作区。第二次在同一容器内去除代理环境变量，先测 TCP，再测 UDP、系统解析和原生 IPv6。要求业务端和指定接收端都确认成功，临时身份未出现在容器元数据、进程参数和日志，容器已移除且端口可重用。

**来宾 T09 首测 FAIL**。主开发协调的离线来宾使用本票工作树、镜像 `1872f887e080` 和首次测试程序 `4930e22533824a1d52859c77bc2998bc25432ce8eef55dbb3d6bbb1618bea7e5`。T09 首次回归在授权前返回 AISC_ERR_DOCKER_UNAVAILABLE，耗时 26.87 秒。只读复查本机命名管道通过，Docker 信息查询 1797 毫秒，镜像存在，第二次信息查询 766 毫秒。相同程序复测返回 AISC_ERR_RUNTIME_OPERATION_FAILED，耗时 12.57 秒。两次均无残留容器或核心进程。更换首轮门禁程序并使用仅输出分类的诊断副本后，确认 Docker 上下文、引擎、镜像读取正常，docker run 退出码 125，守护进程拒绝，未创建容器，未到达工作区授权。未改超时阈值。

**NOT RUN**。来宾 T10 四类业务送达、未就绪和故障对照、非授权出口及本地解析旁路观测、其他工作区隔离、安装版和 Preview V07。未测项不作零计数。

## 范围验证

首轮 `4267701d01bf` **FAIL**。Python 2778 项通过，Rust 461 项通过，Vitest 1167 项通过，vue-tsc 通过。容器校验 617 项通过，唯一不匹配项为本票变更的 container/aisc-workspace-forward。仅更新该文件在 vendor/checksums.txt 的摘要。首轮编译的测试程序 SHA256 为 `e41bb4316528454c438b071796430e11e4d380f455850e91d76c1b4944bbb93e`，单独执行 T09 双通道端口释放、T10 双核心回环均通过。T10 增加 IPv6 终点回环监听后复验 TCP、UDP、DNS、IPv6 各 1 次，额外请求 0 次，TCP 和 UDP 均可重新绑定。另对指定解析器和未指定解析器两种容器配置执行 T01 核心 `-t` 语法检查，均返回 0，未在本机启用 TUN。
