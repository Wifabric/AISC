# T06 · 工作记录外图的宿主出口

2027-01-02 · [工单 #200](../../owners/wangyuncepu/tickets/T06.md) · [入口二与代理 P03](../../SPEC.md#testing-decisions--测试入口与成功标准) · [依赖与跨对象验收](../../TICKETS.md)。Windows x64，Rust 1.100.1，Node 22.24.0。基点 c2130916，实现提交 e2ea4410，合入本地集成 42bfa4a2 后的提交为 8e37ccf1。

## 接线与边界

- 工作记录预览的 Markdown 和图片附件共用 RecordContent。生成 HTML 时移除图片 src，普通外链只保留为点击数据，避免浏览器提前请求。用户点击仍由 openRecordLink 调用系统 opener。工作区文件保留原有包含性检查和读取入口，内联数据图不联网。CSP 的 img-src 仅允许自身和数据图，保留原 IPC、控制请求和版本字段。
- 每次外图读取由 Rust 固定当前传输。宿主启用时使用 [T03](../T03/README.md) 已认证的私有出口，每跳核对同一代，异常或缺少出站配置即拒绝。关闭时使用 Workbench 现有的系统 HTTP 代理识别逻辑，未配置时直达。没有代理重试或失败后直连。每次最多四次重定向，含排队总限时 15 秒，最多六个请求并发。
- 仅允许 HTTP(S) 默认端口、无凭据和非本地的域名，逐跳排除 IP 字面量、本地域名和 HTTPS 降级。直达时核对解析结果并绑定本次通过检查的公网地址。走代理时将域名交给代理，受管模式不会另发宿主解析请求。代理的最终解析结果和对内网地址的拦截依赖受信任上游策略，此处没有验证上游 DNS 或域名重绑定隔离。关闭态与 WebView2 的 PAC、系统例外名单等细节未比对。
- 只做 GET，校验 HTTP 状态、MIME、8 MiB 流式上限和 PNG、JPEG、GIF、WebP 文件头。仅返回数据图和固定错误。没有新增外网探测、原始请求日志或任意响应读取接口。

## 首测和复验

1. 组件测试先发现 DOM 中已有 HTTP 图片 src。改用 IPC 后通过。再次测试切换工作区并保留相同正文，发现加载失败仍显示旧图片，清空复用节点后复测通过。五套共 33 项通过，含样式与分层契约。独立运行 npx.cmd 遇到系统 npm 缺少 cache/policy.js，改用工作树环境的 Git Bash npx，两个契约共 7 项通过。
2. Rust 阻断用例先因缺少 read_image 编译失败，接入宿主状态后通过。原系统代理分支测试先因缺 Route 失败，首次地址检查使用的 is_global 在本工具链未稳定，改为显式限定地址范围。定向测试 4 项通过，实物项单独运行。回环系统代理替身只收到一次合法请求，未收到其 IPv6 回环重定向。
3. 实物首次运行时下载尚未接通，返回图片不可用。接入后通过。换用完整 1×1 GIF 复验时与门禁并发链接同一测试程序，LNK1104，未进入测试。待门禁 Rust 测试退出后串行复测通过，耗时 7.24 秒，前后同名核心进程计数均为 0。
4. 范围门禁 449aa9ee7701 在 c2130916 上检查未提交的实现，163.69 秒通过。Rust 459 项通过、12 项忽略，Vitest 1160 项通过、4 项跳过。vue-tsc 和计划一致性通过，保留原有 i18n 孤儿键提示。

## 真实核心与接收方

复用 [T01 的暂存资源和来源清单](../T01/README.md#来源与许可)，每次启动执行 verify_bundle 核验。Windows amd64-v1 版 mihomo v1.19.36 可执行文件 SHA256 为 `2f36ba5c4168001334f949a3017a6baed7a31dafe106a0d5ac3f492eb1cebcad`。使用独立临时目录、受控本地 HTTP 上游与合成域名，未写入交付包。实测入口为 Tauri 命令所调的 Rust 图片读取函数。

| 受控输入 | 上游预期 / 实收 GET 次数 | 实际结果 |
|---|---:|---|
| 普通重定向和最终图片 | 2 / 2 | 返回预期 GIF 数据图 |
| 指向回环的重定向 | 1 / 1 | 拒绝，未向上游发起下一跳 |
| 非图片类型、伪造图片、超限声明 | 3 / 3 | 各拒绝一次 |
| HTTP 403 | 1 / 1 | 拒绝，不重试 |

接收方逐次核对 CONNECT 与 GET 顺序，均未见认证、Cookie 或 Referer 头，最后 200 毫秒未见额外连接。控制检查仍为 Ready，关闭返回 Disabled。该计数仅证明选定上游所收请求。

## 复验

在获准的隔离环境中将 AISC_TEST_HOST_BUNDLE 指向 T01 暂存的 aisc-bundle，按顺序执行。避免与其他工作树共用同一个正在执行的测试程序。

```powershell
. ./scripts/agent-env.ps1
$env:VITEST_MAX_WORKERS = '3'
cargo test --offline --manifest-path workbench/src-tauri/Cargo.toml --lib record_image
cargo test --offline --manifest-path workbench/src-tauri/Cargo.toml --lib record_image::managed -- --ignored
Push-Location workbench
node node_modules/vitest/vitest.mjs run src/features/history/__tests__/recordContent.test.ts src/features/history/__tests__/conversationViewer.test.ts src/features/history/__tests__/conversationReading.test.ts src/lib/__tests__/tokens.test.ts src/domain/__tests__/layerContract.test.ts
Pop-Location
pwsh -NoProfile -File scripts/agent-gates.ps1 -Scoped -Base c2130916
```

## 未覆盖

NOT RUN。Vue 挂载测试替代 IPC 和 opener，未启动真实 WebView2 或日常浏览器。独立浏览器、其他宿主应用及非目标接收端的实收计数、系统代理/DNS/路由快照、真实 TLS 和 DNS、选点规则 DIRECT、真实断线与故障注入均未验证。未访问外网、使用真实订阅、修改主机网络或安装应用。T16 仍需在同一隔离现场比较独立浏览器和 Workbench 的实际投递，Preview V07 另验安装版。代理 P03 保留待验。
