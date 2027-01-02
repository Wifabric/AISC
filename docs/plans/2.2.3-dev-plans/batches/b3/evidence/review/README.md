# Batch 3 · 首审整改复验

2027-01-02 · 基点 `f468860f` · Windows x64 · [首审问题表](../../review.md) · [D-212 测试入口](../../SPEC.md#testing-decisions--测试入口与成功标准) · [D-224 本机控制](../../../../DECISION.md#d-224--宿主转发保留本机控制)

本页记录整改分支的代码、回归入口和离线浏览器结果。集成方在专用离线来宾运行标为 ignored 的测试，来宾结果单列。H4 的逐票模拟边界见[工单汇总](../../TICKETS.md)及各票记录。本页不签收 S5 至 S7 或发布门禁。

## 问题、首败和回归依据

| 项 | 首败与修改 | 验证范围 |
|---|---|---|
| H1 / S1 | 停止后原先更换容器，新启动器提出新 UUID 时预检报冲突。项目预检只接受同一工作区唯一的本机 Workbench 登记，核对名称、完整容器 ID、标签和入口，保留请求 ID 并返回 matching_runtime_id。停止后配置未变，在工作区锁下核验挂载，撤销旧授权、按容器 ID 启动并重新授权。若未确认就绪或提交，撤销并停回原容器。 | [运行时授权](../../../../../../../tests/test_runtime_authority.py)覆盖运行、停止、取消、错误归属和挂载变更。来宾以新 UUID 重新预检，检查复用和重启、写层标记及清理。浏览器分别验证普通启动和向导使用匹配 ID。 |
| H2 | 退出仅提交发起窗口的列表。Rust 在启动、重启和复用会话时记录各窗实际绑定的 CLI 目标。确认后按机器和运行时去重，逐一核对登记、归属和路径，移除成功后清除记录。 | [Rust 聚合用例](../../../../../../../workbench/src-tauri/src/session.rs)验证多个窗口、同路径不同机器、同一运行时去重、保留方式及移除记录。[前端退出测试](../../../../../../../workbench/src/stores/__tests__/workspaces.test.ts)模拟对话框与 IPC，取消不触发关闭。真实桌面与托盘仍需在独立环境验收。 |
| H3 | 受管归档只能查三个固定位置。保留原有优先顺序，复用树路径的唯一后缀匹配，允许连字符与下划线别名。 | [离线归档测试](../../../../../../../tests/test_extensions_adapter.py)用内存 ZIP 覆盖嵌套、空格、相近名称、两种拼写及两处同名拒绝，禁用直接下载。 |
| S2 | 私有入口原来接受参数里的 MCP 地址，转发器没有本机控制例外。现仅在本机白名单启用时由 Workbench 通过私有输入传递独立的端口和认证。旧端缺能力、调用方传地址、控制字段不合法均拒绝。 | [私有协议回归](../../../../../../../tests/test_host_proxy_private.py)覆盖旧端、无效地址、端口、令牌、IPv6 优先和 IPv4 缺失或歧义。来宾检查见下。 |
| S3 | 回环认证超时被通用拒绝覆盖。保留固定的不兼容提示，对端原文不进入界面。 | [私有进程测试](../../../../../../../workbench/src-tauri/src/host_proxy/private.rs)启动临时 Python 对端，断言仅有固定提示，消息和技术详情不带合成标记。 |
| S4 | 已打开的节点页不更新，过期快照原先丢失中断提示。可见宿主视图每 3 秒刷新一次，上一请求未返回时跳过新请求，切换后忽略迟到回复。关联工作区独立显示通道中断。 | [节点组件测试](../../../../../../../workbench/src/features/usage/__tests__/proxyNodes.test.ts)模拟另一窗口停用、重新启用和恢复，核对不派发容器控制。浏览器检查双语中断提示。 |
| S8 | Serve 丢失回复时普通读取只发一次。仅明确列出的本地只读操作允许重建会话并重试一次。 | [传输测试](../../../../../../../workbench/src-tauri/src/serve.rs)用本地短命子进程收到请求后直接退出并计数。补测真实 module-status 输入时仅见一次。修正后列表、携带 module_id 的状态查询、携带空对象的 github-auth-status 均允许两次，下载、写入、未知操作、异常载荷与受管标记仅一次。 |

## 来宾复测摘要

集成方运行 `guest_private`，项目模式与 Docker 管理关闭条件下 89.91 秒通过。另一次 `guest_workspace_authorization` 验证旧身份不能进入新通道，9 条正向、7 条拒绝，3 组 TCP 和 UDP 端口均释放。

`guest_private_control` 首测在首次写层检查失败。第二次仅增加异常种类和行号，定位到 HTTP 等待响应超时。只读诊断显示 Docker 别名同时映射 IPv4 和 IPv6，IPv6 排在前面，唯一 IPv4 控制规则的包计数为零。改为将已核实的唯一 IPv4 直接注册给两个客户端，维持单端口 TCP 例外。首测和诊断留下的各一个合成容器均经归属复核后清理。

集成方用修正后的[转发器](../../../../../../../container/aisc-workspace-forward)和[私有驱动](../../../../../../../tests/integration/docker/host_private.py)重建离线镜像，96.36 秒通过。启动、停用导致的中断、重新打开、原容器重启四个阶段均通过本机未认证返回 401、容器认证 ping、另一端口拒绝、双客户端注册和写层标记检查。四轮正向业务的 TCP、UDP、DNS、IPv6 各一次。移除后端口可重新绑定，无额外请求，容器核心残留为零。测试仅运行合成监听服务，不执行白名单命令。集成方另在修正镜像复验 guest_matrix、guest_scope normal 和 core，分别用时 73.98、128.83、163.88 秒，均通过并清理。

| 文件 | 实测 SHA-256 |
|---|---|
| 首次来宾测试程序 | `25ed505c4b406e3e72cec363d49f458a507c05d7529c930e9284e68d2652b61a` |
| 转发器 | `c152c2601175ee5c393222d6966f139b68ce705e2baac247c6ef91cec836d766` |
| 私有驱动 | `abb8fb996071c2bae583f83f8dc60db10a19871db9b9cb37906e51d7123657ab` |
| 修正传输包 | `b7bd0359545e5ea7cfd7d0ec60e6f953916923f3c50abf34fb8c3059f8f797e0` |
| 修正镜像 | `7097edbcd535de19d9b8e1d86a6f371a8a02489279c157d24afb470f13809f14` |

## H5 · 双语窄面板

从仓库根执行 `node docs/plans/2.2.3-dev-plans/batches/b3/evidence/review/panels.mjs`。[复验脚本](panels.mjs)使用本地 Vite 在内存打包 Vue、Pinia、样式及真实中英文文案，Playwright 运行本机 Edge。所有页面资源来自内存，阻断其他页面请求。Tauri 响应、系统确认框、预检结果和启动返回值由夹具提供。实际发送至模拟 IPC 的命令和参数参与断言，启动请求发出后停止。该检查不覆盖原生对话框、WebView2、真实容器启动或系统托盘。

每个视口高 480 CSS 像素。脚本滚动目标到可见区域，以文本 Range 检查横向越界，用边界框检查四边和非零尺寸，用 elementFromPoint 检查中心点是否可操作，并实际点击按钮。工作区名称共 93 个字符，仅末两位不同。首次中英文各有两处恢复提示、两处停用列表超宽。补充断行后 42 项几何检查通过，28 次点击成功。

| 页面 | 宽度 | 中文结果 | 英文结果 |
|---|---|---|---|
| 设置 | 480 | 列表项 246×36，恢复提示 286×70，资源检查按钮 146×26 | 列表项 246×36，恢复提示 286×80，资源检查按钮 179×26 |
| 向导 | 300 | 确认按钮 188×32，底边 454 | 确认按钮 218×32，底边 459 |
| 常规启动 | 300 | 启动按钮 49×34 | 启动按钮 53×30 |
| 节点 | 300 | 中断提示 300×19，宿主切换 161×38 | 中断提示 300×32，宿主切换 138×38 |

设置先取消后确认，两次对话框请求只产生一次停用，确认文本包含两个完整名称。两种启动路径均以预检返回的同一项目 ID 请求宿主代理启动。节点页切换两次，没有发出容器节点控制请求。

## 维护判断

- J1 已收敛。Rust 的停止、重启、移除共用 `lifecycle_on_target` 和同一运行时锁。Python 的停止、移除共用 `_lifecycle_target`，宿主目标完成撤销后才按完整容器 ID 操作。
- J2 保留两处 Win32 查询。TCP 需要双方地址、端口和连接状态，UDP 核对本地监听。两张表的行宽和系统调用不同，当前转换各自限制在 DWORD 对齐的完整行内。此次保持已验证的原生所有权检查。若单独提取缓冲读取，需要同时复验缓冲增长、截断及双协议进程归属。
- J3 保留既有离线驱动回调。九项上下文沿 T12 至 T14 同一调用链传递，命令层只包裹 audit 并保留其余回调和可变断言记录。若增加新调用方，适合用一个仅限测试的上下文对象收拢。此次沿用已有可复验驱动和文件指纹。

## 本机门禁

~~~powershell
. ./scripts/agent-env.ps1
$env:VITEST_MAX_WORKERS = '3'
python -m pytest -q tests/test_host_proxy_private.py tests/test_runtime_lifecycle.py tests/test_runtime_authority.py tests/test_register_host_mcp.py --tb=short
python -m pytest -q tests/test_extensions_adapter.py -k "managed_description or skill_describe or tree_cache" --tb=short
cargo test --offline --manifest-path workbench/src-tauri/Cargo.toml --lib extension_transport_retries_reads_only
Push-Location workbench
node 'C:/Program Files/nodejs/node_modules/npm/bin/npx-cli.js' vitest run src/lib/__tests__/tokens.test.ts src/domain/__tests__/layerContract.test.ts src/features/usage/__tests__/proxyNodes.test.ts src/features/settings/__tests__/SettingsForm.test.ts --maxWorkers=3
Pop-Location
pwsh -NoProfile -File scripts/agent-gates.ps1 -Scoped -Base f468860f
~~~

私有协议、生命周期、授权和注册测试 97 项及 6 个子测试通过，扩展适配器定向测试 3 项通过，样式令牌、分层契约、节点和设置共 73 项通过。第一轮范围门禁在 vue-tsc 检出新增测试将运行时快照错误标为 never。补齐快照字段后单独类型检查通过。

第二轮范围门禁通过 Python、Rust、Vitest 和类型检查后，供应商文件核验发现两项摘要仍指向修改前的版本。复核更改内容后，仅刷新扩展适配器与转发器的摘要。

第三轮以 `f468860f` 为比较基点，合入 `d4f785e0` 后运行 592.48 秒，范围门禁 PASS。Python 2833 项、310 个子测试通过，76 项跳过、2 项预期失败。Rust 476 项通过、27 项忽略。Vitest 1178 项通过、4 项跳过。vue-tsc、618 项文件校验和计划一致性均通过。保留既有 i18n 孤立键提示。门禁编号 `34bcb3d870d7`，日志 SHA-256 为 `4dbbc81103071d694dff75791401b0394ce54af1ec209a0ca250a4a78ef8b55a`。

最终 Rust 测试程序 SHA-256 为 `8c9e31cda02cd915b2f648d36c0f60a84e8bb2a54442ec671c8a76e549d2e9a8`。单独运行 `confirmed_exit_collects_other_windows_once_per_machine_and_runtime`、`loopback_failure_exposes_only_the_fixed_compatibility_message`、`extension_transport_retries_reads_only` 均通过。最后一项覆盖 15 种请求组合，计数只记录操作名。集成方仅替换程序复验 guest_scope 正常与异常停止，分别用时 140.10 和 176.83 秒，结果、清理与快照一致。详细记录见[来宾验收](../../guest.md)。

## 第二次复核 · Windows 路径、续接错误和本机控制归属

基点 `2a52a9dc`。本轮只调整工作台与定向检查，未修改 CLI、私有传输字段、容器脚本或镜像。

- **H2**。合成的 Windows 盘符路径加入 `\\?\` 前缀后，退出聚合给出的键与普通路径不同。现复用已有的 Windows 前缀处理，保留 UNC 的双斜线和 POSIX 的路径大小写。退出列表沿用后端记录的路径，仅从发起窗口读取匹配的保留选项。测试覆盖两个窗口、不同盘符和服务器、同一路径的普通与扩展写法、无关窗口发起退出，以及 UNC 与同名 POSIX 路径的区分。
- **S3**。临时子进程返回回环不兼容后，首次续接被转换成通用阻止。修正后独立验证恢复调度，发现仍把原因发布为 `identity`。现在仅保留固定的不兼容类别并发布 `loopback`，设置页通过已有恢复提示显示中英文文案。其他错误仍映射到授权失败，对端文本不进入状态。
- **S2**。原合成状态依次登记 A、B，两个启动拿到相同控制身份，B 覆盖 A 的目录。现在受管授权先验证规范目录与工作区键，再独立签发认证。只有受信所有者核实运行时和容器身份后才激活。执行路径按该认证解析工作目录，等待并发许可后复核认证。管理中的工作区不会写入独立模式的全局目录。控制授权随所有者保留，代理中断不移除。授权未提交、替换、停止或退出时相应记录释放。
- 本机验证用两个临时目录和不可执行的合成白名单项，覆盖错误路径、同目录不同身份、两个已绑定目录、全局目录为空或改变、未提交取消、单独撤销。仅检查合成状态。另用原有回环 HTTP 测试查询工具清单，未请求执行真实工具。

~~~powershell
. ./scripts/agent-env.ps1
$env:VITEST_MAX_WORKERS = '3'
cargo test --offline --manifest-path workbench/src-tauri/Cargo.toml --lib -- review_followup loopback_failure_exposes serve_end_to_end_auth confirmed_exit_collects workspace_keys_normalize
pwsh -NoProfile -File scripts/agent-gates.ps1 -Scoped -Base 2a52a9dc
~~~

上述 Rust 定向测试 7 项通过。来宾测试程序 SHA-256 为 `391abc8a760c3d53f5af176d7c09e1ff4cb4e60d1e5a82c834b8b4b0efbcf4c2`。使用相同的离线脚本和镜像，`guest_private_control` 新增规范目录、发现恢复、退出和停止后的归属检查。 实际结果见[来宾验收](../../guest.md)。

代码提交 `c098b3be`，范围门禁 `ae23921cb910` 用时 137.91 秒，结果 PASS。Rust 479 项通过、27 项忽略，Vitest 1178 项通过、4 项跳过，vue-tsc 和计划一致性均通过，保留既有 i18n 孤立键提示。日志 SHA-256 为 `069eb27a3985a65ea0f95606133fee5d5d9a20d33f237b91d281d5ce0ff0e691`。

## S2 再验 · 同一运行容器重开失败或取消

基点 `90f22be7`，按[规格](../../SPEC.md)第 70 行保留必要本机控制和终端。本轮只改 Rust 工作区授权与恢复。CLI、私有传输字段、镜像、脚本和独立模式不变。

- 首次用合成所有者登记工作区，在再次授权前执行原来的整项撤销。控制目录计数由 1 变为 0，断言失败。原容器仍在运行时，此时失去关联就无法再恢复。
- [恢复管理](../../../../../../../workbench/src-tauri/src/host_proxy/recovery.rs)只对工作区键、运行时和容器三者完全一致的记录保留所有者。开始重开时先撤销旧代理通道，再尝试全新授权。等待私有子进程期间不占用生命周期锁。失败或取消后保留原控制和影响范围，重新调度恢复。停止、移除、关闭或核心中断可使这次尝试失效，迟到结果不能重建已撤销的关联。
- [私有授权](../../../../../../../workbench/src-tauri/src/host_proxy/private.rs)在同一所有者续接和重开时沿用现有的独立控制认证，避免容器端先改写客户端注册，随后主进程取消而留下未激活的控制地址。代理身份仍由新通道独立生成，不恢复旧代理密钥。更换工作区键、运行时或容器时拒绝借用原控制。
- `interrupted_reopen_keeps_the_exact_control_and_recovery_owner_until_stop` 使用临时目录、合成白名单和隔离 Python 子进程。回环失败在授权回调模拟，取消使用实际私有管道的取消检查。两种情况均验证控制登记、影响范围、重试原因及无可用代理端口。另查并发重开、三项身份各自错配和等待中停止后迟到释放。测试没有启动真实代理或请求工具执行，实际密钥轮换和业务收发另见[来宾验收](../../guest.md)。

~~~powershell
. ./scripts/agent-env.ps1
$env:VITEST_MAX_WORKERS = '3'
cargo test --offline --manifest-path workbench/src-tauri/Cargo.toml --lib -- interrupted_reopen review_followup host_proxy::recovery::tests host_proxy::private::tests
pwsh -NoProfile -File scripts/agent-gates.ps1 -Scoped -Base 90f22be7
~~~

11 项定向检查通过。冻结测试程序 SHA-256 为 `091c9a2c72228bd0cf7e649264baf411644a810a9ee51593143334ec768fa9fe`，从该程序单独复跑上述重开用例通过。来宾入口仅比较合成认证是否变化，不输出认证值。

代码提交 `47622046`。范围门禁 `4a7c478f6384` 耗时 128.19 秒，结果 PASS。Rust 480 项通过、27 项忽略，Vitest 1178 项通过、4 项跳过，vue-tsc 和计划一致性检查均通过。保留既有 i18n 孤立键提示。日志 SHA-256 为 `fac49ed4c46e176fe62ae6cbe0bd0fbaa9e329b720e2f36e60970950ae81da95`。
