# T08 · 工作区宿主网络选择与拒绝验证

2027-01-02 · [工单 #202](../../owners/wangyuncepu/tickets/T08.md) · [入口二及 P04](../../SPEC.md#testing-decisions--测试入口与成功标准) · [工单衔接](../../TICKETS.md)。从 `2.2.3-wangyuncepu-integration` 的 `e5bca7bb` 开工，实施提交 `20cbb940`，随后合入 `c2130916` 形成 `ba320768`。工作树和开发依赖自检通过。Windows x64、Python 3.12.7、Node 22.24.0、Rust 1.100.1、Docker Server 29.10.1。Python 导入指向本工作树 src。

## 实施范围

- 向导确认和启动设置均传递 `host_proxy`。切换后重新预检，历史值不迁移。远程选项禁用并说明原因。宿主状态探测只说明核心就绪，启动还需授权。宿主预检先保持只读，避免拒绝前由 reconcile 回收原有工作区。
- Tauri 按工作区实际绑定判断目标。远程和未就绪时拒绝。协议 4 在每次对应操作校验当前连接的 `hostProxyForwarding = aisc.host-proxy-forwarding/v1`，通用网络能力不能放行。复用也要再走启动和读回。重启先在同一目标读回运行时，再检查模式。独立 CLI 的 runtime 命令拒绝无授权选择，普通 run 选项没有扩展。未传通道密钥，未对外声明能力。
- 打开节点面板必须有当前运行时的容器代理快照。CLI 在 docker exec 前核对注册工作区、网络、运行时和容器 ID。原有 direct、proxy 含义不变，沿用 D-219 对两种 Docker 管理接口挂载值及切换重建的处理。未主张能隔离 Docker 管理员。

## 首测和复验

1. 向导最初把宿主选择写为 direct，常规设置缺少第三项，宿主探测误用 Docker 状态。重用旧预检时可能错误放行。首测还看到被拒前调用一次 reconcile，复用跳过启动，面板在直连、宿主和未核实三种状态共触发 12 次查询。修复后上述面板查询为零，两处组件和启动状态机测试通过。前端使用真实组件与模拟 IPC。PowerShell 的 npx.cmd 受本机 npm 缺模块影响，改用工作树 Vitest 及 Git Bash 的 npx，未安装依赖。
2. Rust 首测协议 4 的旧能力可放行，新增就绪检查测试最初缺少实现。补齐后使用 [T01 摘要](../T01/README.md) 和 [T03 受控装配](../T03/README.md) 的 Windows amd64-v1 核心 v1.19.36。实物 exe SHA256 为 `2f36ba5c4168001334f949a3017a6baed7a31dafe106a0d5ac3f492eb1cebcad`。本机核心未就绪时拒绝，通过健康检查可进入能力协商，缺少专用通道授权仍拒绝启动，关闭后再次拒绝预检。首轮过滤器同时命中 T01 暂存测试，未传 ZIP 路径导致该项失败。补齐既有开发 ZIP 后 5 项全部通过，执行前后同名进程均为 0。
3. Python 首测 argparse 对宿主选择返回用法错误，存量宿主运行时可以绕过授权重启，直接发出的节点命令也能访问非代理运行时。测试夹具初次把数据根置于工作区内，被正确拒绝，改用同级临时目录。重启错误断言改为读取 CliError.message。运行时三组测试 85 项及 6 个子测试通过，节点与 Serve 两组 52 项及 4 个子测试通过。
4. 在临时数据根和合成工作区运行真实 `python -m aisc serve --stdio`。同一连接 banner 为协议 4，包含原通用网络能力，不含宿主转发。四次请求 ID 逐一匹配。预检分别读回 host_proxy、direct、proxy，网络检查依次为 fail、pass、pass。首次失败码和独立宿主启动拒绝码均为 `AISC_ERR_NETWORK_INVALID`。此处仅看网络检查，未启动真实容器。子进程退出，临时目录清理完成。

## 复验入口

按 T01 和 T03 在当前测试进程设置 AISC_TEST_MIHOMO_ZIP、AISC_TEST_HOST_BUNDLE，指向经核验的开发 ZIP 和 staging/aisc-bundle。以下操作在仓根执行。

```powershell
. ./scripts/agent-env.ps1
$env:VITEST_MAX_WORKERS='3'
python -m pytest tests/test_runtime_host_proxy.py tests/test_runtime_commands.py tests/test_runtime_lifecycle.py tests/test_proxy_node_diagnostics.py tests/test_serve_cli.py -q
cargo test --offline --manifest-path workbench/src-tauri/Cargo.toml --lib host_proxy_ -- --include-ignored --test-threads=1
& 'C:/Program Files/Git/bin/bash.exe' -c 'cd workbench && npx vitest run src/lib/__tests__/tokens.test.ts src/domain/__tests__/layerContract.test.ts'
pwsh -NoProfile -File scripts/agent-gates.ps1 -Scoped -Base e5bca7bb
```

范围门禁 `aaeeea8fc23a` 对应代码提交 `20cbb940`，PASS。Python 2775 通过、76 跳过、2 预期失败，Rust 453 通过、10 忽略，Vitest 1163 通过、4 跳过。vue-tsc、计划一致性检查和单独的 token、分层契约 7 项均通过。保留既有 i18n 孤立键提示。合并 T04、T05 后在 `ba320768` 重跑 Rust 定向 8 项和前端定向 68 项，全部通过。

## 未覆盖

- NOT RUN。无独立远程机器。远程拒绝仅测试了远程目标类型、模拟前端状态和 CLI 的合成机器参数，没有 SSH 联机证据。
- NOT RUN。未安装 Workbench，未做故障注入、全局网络变更、真实通道或多工作区出口计数。两处界面到 IPC、Rust 状态与能力、实际 Python Serve 分段取证。真实端未宣告能力，生产连接按预期在发送宿主启动前拒绝。不能把分段证据作为完整 P04 或 Preview 签收。
- T09 在受控入口接入私有授权，T14 完成生产接线、能力声明与实际读回，T15 单独核对三工作区计数。D-219 的真实隔离场景须关闭所有测试工作区的 Docker 管理接口挂载。
