# T03 · 宿主单实例开发核验 · 代理 P01 和 P02

2027-01-02 · [工单 #197](../../owners/wangyuncepu/tickets/T03.md) · [验收入口一](../../SPEC.md#testing-decisions--测试入口与成功标准) · [依赖及分层](../../TICKETS.md)。由 922cbfab 开工，合入集成分支至 78552238。代码与证据同提交，提交号用 git log --diff-filter=A -- 本文件定位。Windows 10 x64 19045，普通权限令牌，Rust 1.100.1。执行前工作树检查通过。

## 资源与操作

复用 [T01 核心、清单与 Geo SHA256](../T01/README.md#来源与许可)，每次启用通过同一 verify_bundle 重新校验。实测 Windows amd64-v1 核心 v1.19.36，exe SHA256 为 `2f36ba5c4168001334f949a3017a6baed7a31dafe106a0d5ac3f492eb1cebcad`。核心使用单独临时目录和已核验的三份 Geo，不下载依赖。仅开发副本，沿用 T01 分发限制。

- 设置 → 关于提供启用、关闭和状态读回，资源校验单独显示。每个窗口访问同一份应用状态。Tauri 只接收固定操作，不接受核心路径、出站参数、控制地址或凭据。状态和日志限于阶段、代次、版本和预设原因。
- 默认关闭。可信 Rust 装配入口 HostProxy::new 接收已选 HTTP 出站。用户选点归 B4，当前用户路径缺配置时启用明确阻断，不合成直连。仅测试编译允许选择独立暂存目录和回环合成上游，子进程、认证、健康与退出使用相同的生产代码。
- 独立管理进程句柄，向 Windows Job Object 加入自有子进程后才从私有标准输入提供配置。控制及 HTTP 数据面使用独立随机认证，仅在回环监听。首次授权前检查已建立连接的服务端 PID。控制未认证须返回 401，认证后校验版本。数据匿名须返回 407，授权 HEAD 必须由进程内接收方响应 204 并传回本次随机标记。仅探测接收端精确地址和端口有显式 DIRECT 规则，端口由应用保留，其余走指定上游。独立健康探测允许等待启动，业务不重试。
- 关闭先使代次不可用，再按句柄结束并等待自有进程退出。只有关闭完成才向调用方返回未托管。T04 后续负责偏好、托盘和各退出路径，T13 负责已关联工作区确认。

## 复验

在获准的隔离开发环境中，设置变量 AISC_TEST_HOST_BUNDLE 指向 T01 的独立 staging/aisc-bundle 绝对路径。从仓库根加载环境后执行。

```powershell
. ./scripts/agent-env.ps1
cargo test --offline --manifest-path workbench/src-tauri/Cargo.toml --lib host_proxy:: -- --include-ignored --test-threads=1
Push-Location workbench
npx vitest run src/features/settings/__tests__/SettingsForm.test.ts src/lib/__tests__/tokens.test.ts src/domain/__tests__/layerContract.test.ts
Pop-Location
pwsh -NoProfile -File scripts/agent-gates.ps1 -Scoped -Base 78552238
```

## 首测与结果

- 先写阻断、并发启用和受管请求用例，依次因缺少管理器、受控装配、操作入口而编译失败。界面首测缺启用按钮，37 项通过、1 项失败。补齐后由 Git Bash 的 npx 跑通上述三组 38 项，包括明确关闭恢复。未安装的 rustfmt 不作通过记录。
- 开发实物首跑通过。独立业务请求经 reqwest、本机认证入口和指定 HTTP 上游抵达回环接收方，返回 204，未见入口凭据透传，直连对照端未收到连接。关闭后旧出口不能再次创建客户端。仅用于 T03 验证，不能代替 T05–T07 或 T16 对真实业务各接收方的计数。

- 最终 Rust 定向测试 4 项通过。缺出站及缺离线资源均保持阻断，修复提示无本地路径。两个并发调用收到同一代次和已验证版本。独立对照实例先启动，运行时同名进程从 1 增至 2，关闭被测实例后对照仍通过控制认证和版本核验，最后关闭对照。进程数回到 0。

## 未覆盖

NOT RUN。未停用宿主 Docker 服务，也未运行 Docker 命令，未在无 Docker 的断网来宾验证。未安装程序或操作实际双窗口，未做故障注入、外网和网络抓包、全局代理或 TUN 变更、真实工作区隔离与 Preview V07。并发测试从两个调用者进入同一应用管理器，界面另用真实组件与模拟 IPC。不能据此签收完整代理 P01、P02。

## 范围检查

首轮 `a4c1490b5b05` 为 FAIL。Rust 451 项通过、9 项忽略。Vitest 的 ccSwitchUiTab 中 Codex 默认状态中文登录提示一项 5672 ms 超过既有 5000 ms，另 1155 项通过、4 项跳过。本票未改该链路。该用例同步调用两次 Python 夹具。复跑仅在当前进程用 `VITEST_MAX_WORKERS=4` 降低并发，不更改超时、用例或断言。

实现提交 `0cb68ba4` 对应复跑 `665a0975b2d3`，范围检查 PASS。Rust 451 项通过、9 项忽略，Vitest 1156 项通过、4 项跳过，原超时用例通过，vue-tsc 与计划检查通过。原有 i18n 孤立键提示仍在。
