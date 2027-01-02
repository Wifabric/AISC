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

### 来宾分段复验

以下记录来自主开发协调的 D-218 离线来宾，Windows、Docker Desktop Linux 引擎 29.10.2，镜像 `1872f887e080`，测试程序 `e41bb4316528454c438b071796430e11e4d380f455850e91d76c1b4944bbb93e`。除另行标注外，D-219 所有测试工作区均关闭 Docker 管理接口挂载。

1. 调整临时根位置后仍因访问拒绝失败。无网络、只读、去除全部能力的四组对照使用同一镜像，按不挂载、临时目录内单空目录、临时目录内双空目录、专用测试根下普通空目录的顺序运行，退出码分别为 0、125、125、0。驱动改为在独立测试根下创建唯一子目录并继承权限，结束前核对真实路径并移除。未调整访问控制或使用其他用户。
2. 复测容器创建成功，通道随机挑战通过，业务未发送，最终因凭据观测失败被拒。诊断副本证实授权 exec、inspect 和日志检查成功，docker top 退出码为 1。改用容器内 /proc 全进程命令行读取，保留参数间的空字节，只在内存比对临时凭据，保留容器元数据检查和日志观测，读取失败阻止启动。旧版 authenticated=true 只表示通道随机挑战通过，不能单独证明业务已就绪。
3. T09 复验通过。驱动 SHA256 `51b1aa81ad7df7713d4b748f8177d7304c2a47bbc7b5aa155a40f3a8f0bff455`，实收 TCP 1 次，额外 0 次，凭据检查通过。47.31 秒结束，容器、夹具、进程全部清理，TCP 与 UDP 端口均可重用。主开发另在 D-221 范围执行无凭据对照，61.17 秒通过，未授权对照无送达，唯一业务请求实收 1 次，额外 0 次，清理通过。
4. **T10 首测 FAIL**。同一来宾完成认证、凭据检查、TCP、UDP 和系统 DNS 后，IPv6 请求失败。81.69 秒退出 101，容器、夹具、核心均无残留。已保留该次失败，不将缺失接收方当作零。按 [v1.19.36 地址检查](https://github.com/MetaCubeX/mihomo/blob/v1.19.36/config/utils.go#L175-L192)和 [TUN 配置解析](https://github.com/MetaCubeX/mihomo/blob/v1.19.36/config/config.go#L1591-L1596)，仅有回环或链路本地地址的 IPv4 桥接容器可能在 TUN 创建前清空 IPv6 地址配置。
5. 同镜像只读观测 78.85 秒。容器已启用 IPv6，转发接口没有唯一局部地址或默认路由，路由查询失败，连接返回 ENETUNREACH。修正仅对转发核心子进程生效，容器已启用 IPv6 且两族出站保护安装成功时设置 SKIP_SYSTEM_IPV6_CHECK，允许 TUN 在没有外部 IPv6 地址时建立。外层通道仍使用 IPv4。
6. **T10 复验通过**。镜像 SHA256 为 `54a008edfe262fc10f67918828c6a5902fd0dfda071f392daf4db6848cb95ea0`，入口 SHA256 为 `882831eee58905b8c2ad6a08480ab3f1c5f7aa095068bcc184dc9ef12dafe632`。仅增加路由读回的诊断驱动 SHA256 为 `acd4dce61bb74b5e19d3b1254d4c63e24a426e63a807b041565cf3156755e071`。42.29 秒，容器 eth0 未启用 IPv6，TUN 取得唯一局部地址及默认路由，测试 IPv6 目标的路由指向 TUN，连接成功。TCP、UDP、系统 DNS 和 IPv6 各收 1 次，额外 0 次，TCP 和 UDP 端口可重用。容器、夹具及核心进程全部清理。

7. [来宾普通驱动复验](../../guest.md#t09-与-t10-首测)通过。改回 `51b1aa81` 驱动，使用同一修正镜像和 `e41bb431` 测试程序，28.82 秒退出 0。四类请求各实收 1 次，额外 0 次，凭据检查通过，端口释放，容器、夹具及核心进程均已清理。该结果仅覆盖所列制品上的正常路径。

**NOT RUN**。未就绪和故障对照、非授权出口及本地解析旁路观测、其他工作区隔离、安装版和 Preview V07。未测项不作零计数。

## 范围验证

首轮 `4267701d01bf` **FAIL**。Python 2778 项通过，Rust 461 项通过，Vitest 1167 项通过，vue-tsc 通过。容器校验 617 项通过，唯一不匹配项为本票变更的 container/aisc-workspace-forward。仅更新该文件在 vendor/checksums.txt 的摘要。首轮编译的测试程序 SHA256 为 `e41bb4316528454c438b071796430e11e4d380f455850e91d76c1b4944bbb93e`，单独执行 T09 双通道端口释放、T10 双核心回环均通过。T10 增加 IPv6 终点回环监听后复验 TCP、UDP、DNS、IPv6 各 1 次，额外请求 0 次，TCP 和 UDP 均可重新绑定。另对指定解析器和未指定解析器两种容器配置执行 T01 核心 `-t` 语法检查，均返回 0，未在本机启用 TUN。

二轮 `a72022bead04` 通过，对应 `c13ae2de`。Python 2778 项通过、76 跳过、2 预期失败，310 个子测试通过。Rust 461 项通过、17 忽略，Vitest 1167 项通过、4 跳过。vue-tsc、容器校验、计划检查通过，保留既有 i18n 孤立键提示。合入集成分支 `3fc68aa0` 后采用上述实测修正，诊断只标记随机挑战已通过，受控驱动提前退出时立即停止等待业务请求。

实测修正对应 `a2d01b4c`。以 `ca775f7f` 为基点的范围门禁 `1a9dddf2b3de` 通过。Python 2787 项通过、76 跳过、2 预期失败，310 个子测试通过。Rust 463 项通过、18 忽略，Vitest 1167 项通过、4 跳过。vue-tsc、容器摘要与计划检查通过。门禁测试程序 SHA256 为 `40620f61ed3aae6c1b5b277f7a8ff71690b93bc4bdbb826f9788c63d4735be14`。另用此程序复验 Windows 双核心回环，四类各 1 次、额外 0 次，端口均可重用。来宾实测所用程序摘要见上，不能将本机复测计作来宾新程序复验。
