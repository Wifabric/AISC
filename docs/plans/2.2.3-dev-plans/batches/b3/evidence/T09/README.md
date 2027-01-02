# T09 · 本机工作区 TCP 通道开发记录

2027-01-02 · [工单 #203](../../owners/wangyuncepu/tickets/T09.md) · [入口二及 P05](../../SPEC.md#testing-decisions--测试入口与成功标准) · [依赖与验收](../../TICKETS.md)。由 `c9e5546a` 开工，快进至 `1cf9084d`，实现与本记录首次提交同版。

## 范围

- 仅受控调用进入 [start_runtime](../../../../../../../src/aisc/application/runtime.py)。按本机命名管道、工作区锁、所有权标签、运行时 UUID、完整容器 ID 和专用入口核实新建容器。旧镜像缺入口时不启动业务。存量复用及重启仍拒绝，T11–T14 承接换代和生产装配。[T08](../T08/README.md) 的普通 CLI 与协议 4 能力不变。
- [宿主通道](../../../../../../../workbench/src-tauri/src/host_proxy/workspace.rs) 通过 [T03](../T03/README.md) 已核实控制连接，向同一核心装载独立回环 Shadowsocks 2022 监听。每个入口使用系统随机数，检查两种套接字归属。配置更新使用 [mihomo v1.19.36 的受控配置入口](https://github.com/MetaCubeX/mihomo/blob/v1.19.36/hub/route/configs.go)和[入站配置](https://github.com/MetaCubeX/mihomo/blob/v1.19.36/listener/inbound/shadowsocks.go)。控制确认不明时关闭所管进程。应用销毁该授权时从配置移除入口，核心退出也撤销所有入口。
- [容器专用入口](../../../../../../../container/aisc-workspace-forward) 先安装容器内出站保护，再等私有授权。经独立子进程管道、Docker 私有标准输入、容器临时 Unix 套接字与核心标准输入交付临时数据。配置中无订阅、用户节点、宿主控制接口或测速。仅允许回环、本地网关响应、所属通道和容器 TUN。通过 TUN 到宿主受控目标完成一次性探测后才启动原业务入口。当前 HTTP 出站明确拒绝不支持的 UDP，T10 接续。
- 不声明默认支持，未改应用版本、全局网络和 Docker 引擎配置。D-219 保留 Docker 管理开关及管理员信任边界，隔离场景关闭管理接口挂载。

## 本机开发验证

Windows 10 x64、Python 3.12.7、Rust 1.100.1，Docker Desktop 服务端 29.10.1。核心与 Geo 复用 [T01 实物 SHA256](../T01/README.md#来源与许可)和 [T02 amd64 实物 SHA256](../T02/README.md#实测)。仅 D-216 开发副本，分发限制不变。

1. 首次 Rust 用例缺少工作区身份、开通与激活接口，编译失败。补齐后使用 T01 Windows 核心 v1.19.36，两个合成运行时分配不同端口，TCP 与 UDP 同号，释放一个后两种套接字均可重新绑定，另一入口仍保留，关闭成功。未在日常宿主运行容器转发。
2. Python 首测未接入受控启动参数，出现 TypeError。接入后测试夹具遇 Windows 深目录锁路径错误，改用独立短注册表路径。合成 Docker 回归覆盖先授权再读回、经拒绝后回滚并隐藏错误内容、容器身份变化时不交付。无有效授权和远程限制保留 [T08 原用例](../T08/README.md#首测和复验)。
3. 实物验证与模拟回归分开。没有安装 rustfmt 组件。Docker TUN 送达、无凭据拒绝与管理隔离为 NOT RUN，等待主开发协调的离线来宾。故障注入、安装版与 Preview V07 为 NOT RUN，不签收完整 P05。

在本机获准开发目录按 T03 设置 AISC_TEST_HOST_BUNDLE 后，从仓根运行。

```powershell
. ./scripts/agent-env.ps1
$env:VITEST_MAX_WORKERS='3'
python -m pytest -q tests/test_runtime_host_proxy.py tests/test_runtime_lifecycle.py tests/test_runtime_commands.py tests/test_build_network_contracts.py
cargo test --offline --manifest-path workbench/src-tauri/Cargo.toml --lib host_proxy::workspace::tests::workspace_ -- --include-ignored --test-threads=1
pwsh -NoProfile -File scripts/agent-gates.ps1 -Scoped -Base c9e5546a
```

## 待验版门禁

实现提交 `5aa74ae4`。定向 pytest 101 项及 6 个子测试通过。另在 [T02](../T02/README.md) 同一 amd64 镜像中禁用网络、去除全部额外能力，仅核对 Python 3.11.2、iptables 与 ip6tables 程序存在、入口语法，容器清理完成。未启用 TUN。

以 `c9e5546a` 为基点的冻结范围门禁 `ca07de3f32ef` 为 PASS。Python 2778 通过、76 跳过、2 预期失败、310 个子测试通过，Rust 461 通过、15 忽略，Vitest 1167 通过、4 跳过。vue-tsc、618 项容器摘要和计划检查通过，保留既有 i18n 孤立键提示。该次编译出的 Rust 测试程序 SHA256 为 `a55271247dddccf4ee18211586efe16f7dba34b63a2c12b603ed0da61b310d55`。单独执行上述双入口端口用例通过。离线来宾实际送达与独立无凭据对照均为 **NOT RUN**。

## 离线来宾复验

仅在 D-218 指定来宾执行。使用独立本地 AISC 基础镜像。将本目录 [Dockerfile](Dockerfile)、按仓内路径放置的 container/entrypoint.sh 和 container/aisc-workspace-forward，以及 T02 暂存的 mihomo-linux-amd64-v1.19.36.gz 放在独立上下文。使用 docker build --network none --pull=false --build-arg BASE=<本地镜像> -t aisc-b3:t09 <上下文>。核验开发 ELF 与 T02 记录一致。来宾使用临时工作区，未加载个人资料。

复制本工作树编译的 Rust 单测程序、T01 独立 aisc-bundle、可移植 Python 3.11+、src/aisc 和 [受控驱动](../../../../../../../tests/integration/docker/host_channel.py)。设置 AISC_TEST_OFFLINE_GUEST=b3-proxy-001、AISC_TEST_HOST_BUNDLE、AISC_TEST_ROOT（含 src 和 tests）、AISC_TEST_PYTHON（可执行路径）及 AISC_TEST_IMAGE=aisc-b3:t09。运行单测程序并传入 `--ignored --exact host_proxy::workspace::tests::guest_workspace_tcp_delivery --nocapture`。预期独立 TCP 业务实收一次，无额外请求，临时凭据不见于 inspect、日志或进程参数，容器移除且回环端口释放。独立无凭据对照须另获授权并显式设置 AISC_TEST_CHANNEL_DENIAL=1。仅记录脱敏计数，缺测不计作零。
