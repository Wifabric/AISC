# T05 · 更新与订阅出口开发核验

2027-01-02 · [工单 #199](../../owners/wangyuncepu/tickets/T05.md) · [入口二及代理 P03](../../SPEC.md#testing-decisions--测试入口与成功标准) · [依赖与证据复用](../../TICKETS.md)。基点 e5bca7bb，分支 2.2.3-b3-t05，实现提交 242de993。

## 范围及资源

Windows x64，Rust 1.100.1。载入工作树环境后核对基点、依赖与分支。受控入口复用 [T03 的应用管理器、健康核验与认证出口](../T03/README.md) 和 [T01 的来源与 SHA256](../T01/README.md#来源与许可)。测试每轮由 verify_bundle 复核 Windows amd64-v1 版 mihomo v1.19.36，exe SHA256 为 `2f36ba5c4168001334f949a3017a6baed7a31dafe106a0d5ac3f492eb1cebcad`。使用独立暂存副本和随附 Geo 数据，未写交付包。

- 更新命令的网络入口 check_update 与 fetch_update 每次绑定同一宿主出口，受管时只取源站。更新观测的 route=direct 表示源站，transport=host-proxy 表示经宿主代理，两者均不用于判断策略 DIRECT。关闭状态保留原系统代理、直连、镜像及重试逻辑。
- 导入和刷新通过同一 fetch 决定下载或回退。受管成功仅允许 store-downloaded 通过标准输入交付，未就绪、无历史 URL 或下载失败均停止。CLI 普通事件只记录阶段、时长、结果及错误代码。更新和订阅重定向重新核对本代出口，不携带 Referer。
- 入口测试使用真实 Rust 下载及校验逻辑。测试编译才可指定合成上游和一个额外的精确回环 DIRECT 目标。每个接收方独立监听，按路径顺序计数。上游响应 CONNECT 后读取应用请求，并检查授权头和 Referer 未透传。临时目录只暂存无执行内容的合成字节。

## 首测及复验

1. 先加阻断导入与刷新用例，因缺 fetch 首次编译失败（E0425）。接线后通过。新增受管 403 仅一次测试，首次缺 HostProxy 传输标记（E0599），实现后通过。原有未托管镜像切换和三轮耗尽用例保留。
2. 核心与接收端试验首轮缺检查、下载及测试专用 DIRECT 目标入口（E0422、E0599、E0425）。接线后首次实物运行通过，正常业务共 8 次抵达选定上游，DIRECT 对照另 1 次。
3. 在合成端增加普通 HTTP 403 访问拒绝后首跑 FAIL。订阅错误只有状态码，缺少宿主代理提示，检查此项时中止，未将未执行的最终计数视作通过。
4. 补上宿主代理提示，复跑实物通过（6.94 秒）。更新拒绝没有触发 API，订阅拒绝和无保存地址均返回错误，未给 Python 下载许可。订阅错误未含合成地址标记或响应内容。健康状态在业务请求后仍为 Ready，关闭返回 Disabled，关闭后缺地址可再次进入原 CLI 流程。试验前后同名核心进程数均为 0。

下表每个数字均与预期一致，检查按顺序收到的全部请求。独立对照在计数中单列。

| 入口 | 选定上游 | 规则 DIRECT 接收端 | 源站直达 |
|---|---:|---:|---:|
| 独立可达性对照 | 0 | 0 | 1 |
| 更新 Atom、配套 CLI 版本 | 2 | 0 | 0 |
| 摘要、安装包、安装包重定向 | 3 | 0 | 0 |
| 订阅导入、重定向、刷新 | 3 | 0 | 0 |
| 单独规则指定的订阅请求 | 0 | 1 | 0 |
| 更新及订阅各一次 HTTP 403 | 2 | 0 | 0 |

## 复验命令

在获准的隔离环境中将 AISC_TEST_HOST_BUNDLE 指向 T01 的 staging/aisc-bundle 绝对目录。仅运行指名的实物测试，避免其他忽略项访问真实网络。

```powershell
. ./scripts/agent-env.ps1
cargo test --offline --manifest-path workbench/src-tauri/Cargo.toml --lib blocked_import_and_refresh
cargo test --offline --manifest-path workbench/src-tauri/Cargo.toml --lib managed_update_stops
cargo test --offline --manifest-path workbench/src-tauri/Cargo.toml --lib managed_update_and_subscription -- --ignored
python -m pytest -q tests/test_network_subscription.py::StoreDownloadedTests tests/test_network_subscription.py::MaskUrlTests
$env:VITEST_MAX_WORKERS = '3'
pwsh -NoProfile -File scripts/agent-gates.ps1 -Scoped -Base e5bca7bb
```

## 范围检查

确认 Python 加载当前工作树的 src/aisc。隔离临时数据根及合成标准输入的保存与 URL 遮蔽用例共 7 项通过。Windows 范围门禁 407722c76109 通过，基点 e5bca7bb，耗时 187.16 秒。Rust 453 项通过、10 项忽略，Vitest 1156 项通过、4 项跳过。vue-tsc 和计划一致性通过，原有 i18n 孤儿键提示保留。

## 未覆盖项

NOT RUN。未注入真实核心或节点故障，未变更全局网络、安装程序、访问外网、使用用户订阅或真实凭据。未在实际 WebView 经 IPC 调用，也未对真实用户数据根读写快照或运行外部 Python 下载器。关闭后仅核对原回退许可及原传输单测，未通过真实用户系统代理发请求。合成 403 只证明应用层拒绝时停止，不据此判断断线保护。用户订阅选点待 B4，四类对象同场实测归 T16，安装版归 Preview V07。代理 P03 保留待验。
