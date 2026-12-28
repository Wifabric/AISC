# T02 · 本地与 SSH 目标按操作协商

2026-12-25，Windows 原生，Python 3.12.7，Rust 1.100.1，协议 4。基线 `6347b08c6dd406433e641634de1432ce69197235`，验证代码树（不含本记录）`a34b32880572789c2920b47b648ce8774a76ae92`。CLI 版本事实源仍为 0.3.2。未使用候选安装包，运行标识及安装包 SHA256 不适用。

## 行为与首测

| 入口与预期 | 首测、干预及复测 |
|---|---|
| 旧端读取 ready 原字段，新增能力与 version 相同 | 真实管道首测缺 capabilities。ready 和 version 共用已交付能力表。serve、serve_cli、version_source 合计 44 passed、4 subtests passed |
| 同协议不同目标独立检查。协议 3 拒连，版本号相同或更高不能代替能力 | 首测缺操作检查接口，固定输入类型也无法回放协议帧。接入真实握手、请求发送前检查及本地独立 PTY 预检。Rust protocol_four 两项通过。合成端覆盖缺字段、未知键、未知修订、多个缺项、只读列表及密钥揭示 |
| 切换目标时只显示目标缺项及升级指引 | 首测工作区选择器没有限制说明。接入目标报告与中英文文案，选择器和 token、分层契约共 26 passed |
| 原有 version --events 仍由独立进程处理 | 显式启用 AISC_TEST_CLI，本地连接池 version 实测通过。Docker 隔离导致 doctor 先报不可用。临时替代 doctor、ps 响应后，复现 version --events 被 serve 拒绝。恢复 version、build 的事件直连，并阻止供应商参数冒充事件标志。相同隔离条件复测通过，未用此项验证 Docker |

providerConfig v1 对应供应商配置、揭示凭据及需要供应商的会话，networkConfig v1 对应网络配置和运行时启动、重启，sessionResume v1 对应已有会话继续与分叉，workspaceMachine v1 对应保留 --machine 的调用。去掉了删除机器名的重试。未声明认证隔离、宿主代理或记录还原。

## 跨版本协议对照

临时目录解包 v2.2.2（579f3c63），隔离 HOME、APPDATA、AISC_DATA_ROOT，在旧源码和本票源码各启动一次 python -m aisc serve --stdio。两端都报告协议 4、CLI 0.3.2。旧端 ready 无能力字段，新端有。发送 version、未知命令、version，预期与实测均为 ID v1、bad、v2，退出码 0、2、0，中间为 AISC_ERR_USAGE。两端响应封装键、错误数组与既有能力键值相同。PASS。

## 范围门禁

`pwsh -File scripts/agent-gates.ps1 -Scoped -Base 2.2.3-wangyuncepu-integration`

- 27954d83ce2b 首测 FAIL。唯一失败为 version 共享样本未包含四个新增键。同步样本与严格预期后 test_cli_fixtures 19 passed、19 subtests passed。
- f7f895f05045 检查项通过。期间补改事件直连，输入摘要变化，结果 UNKNOWN，不作放行依据。
- 893c65c9d55b 最终 PASS，334.98 秒。Python 2204 passed、76 skipped、281 subtests passed，Rust 438 passed、2 ignored，Vitest 117 文件、1105 passed。vue-tsc 与计划一致性通过。已有 i18n 孤儿键提示。

## 待验

P02 主开发使用同一候选安装包核对真实 SSH、配套端、后续兼容端、已安装旧端、协议不符端以及 2.2.2 Workbench 对 CLI 0.4.0 的实际操作，均 NOT RUN。上述源码与协议测试不替代安装版签收。

### 2026-12-27 · 继续 Batch 1 自动化验收

主开发选择「1」，保留手测，引擎断开另裁。P02 可独立开始。集成分支 `2.2.3-wangyuncepu-integration` 基线 `99b9e591`，开工检查通过，原工作树干净。Windows 原生，开发环境的 aisc 指向当前检出 src。当前检出与 [internal.542](../../acceptance.md) 的 src/aisc 和 workbench/src-tauri/src 无差异。

- 分别将 v2.2.2 的 `579f3c63` 和 .542 的 `66e02ff0` 用 git archive 导出 src/aisc。在两个独立临时目录内设置 PYTHONPATH，隔离个人目录、数据根和临时路径。分别运行 `python -B -m aisc serve --stdio`，发送 cli 帧，依次请求 version、no-such-command、version 后关闭输入。两个进程均退出 0，标准错误为空。
- 两端均为 CLI 0.3.2 和协议 4。v1、bad、v2 各响应一次，退出码 0、2、0。中间错误为 AISC_ERR_USAGE，后续 version 可用。对照三份响应的封装键、meta 键及错误数组，全部相同。version 七个字段保留，旧版五项能力原值保留。旧 ready 无能力表，.542 的 ready 与 version 同为九项能力，增加 networkConfig、providerConfig、sessionResume、workspaceMachine。
- 在 `workbench/src-tauri` 运行 `cargo test --lib protocol_four`，退出 0，两项通过。使用合成对端检查实际目标的缺项拦截、升级指引、协议不符和未知能力修订。仓库根运行 `python -B -m pytest -p no:cacheprovider -q tests/test_serve.py tests/test_serve_cli.py tests/test_version_source.py --tb=line`，退出 0，44 项与 4 项子测试通过，32 条弃用警告。
- 宿主只读核对 fresh-005，运行中，单网卡、55 条 ACL 和原光盘符合基线。此前四台克隆为 Saved，Clean 关机。以上数据只证明源码及环境核验，不能代替安装版或主开发手测。

### D-164 · fresh-005 原 .542 安装版 CLI 自动核验 PASS

2026-12-27 23:20:50–23:21:17（UTC+8）。[裁定与边界](../../../../DECISION.md) · [宿主入口](../../../../../../../scripts/acceptance/README.md#hyper-v-安装版-p02-兼容检查) · [脱敏报告](p02-542-d164.json) · [脱敏日志](p02-542-d164.txt)

[候选运行 52095072310](https://github.com/Wifabric/AISC/actions/runs/52095072310) 第 1 次，提交 `66e02ff0a243dd76bd2087adae189ffb73f33bac`。安装包 SHA256 `3a748638976766b60dd56c7d71167b02f2c49e8de947e5a7ee3c176b7c8a5a94`。本地工具 `060c6710` 通过[双线审查和门禁](../../remediation.md)后，在基本控制台以普通权限计划任务执行一次，无人工干预。宿主参数为 Scenario P02、Decision D-164、Version 2.2.3-internal.542，VMId 与 GuestUUID 见报告。运行 ID `e899bf65-ed6a-0b0a-717f-775a06e93906`。单次授权已用完，重放仅限已回收的本地文件。

| 项目 | 预期与实测 |
|---|---|
| 绑定 | 原 Fresh 14 项和安装目录核验通过。安装包、CLI、注册版本、产品版本与随包资源匹配。核对原 Fresh 中的镜像摘要，未调用 Docker |
| 兼容 | 原安装版 aisc.exe serve --stdio 报协议 4、CLI 0.3.2。ready 和 version 同为 9 项能力。版本结果 7 个字段、meta 6 个字段，旧字段类型及可空性符合预期，返回的 bundle 与已核验资源一致 |
| 错误后继续 | 依次发送 version、no-such-command、version，每次收到响应再发下一条。v1、bad、v2 各一次，退出码 0、2、0，中间为 AISC_ERR_USAGE。两份版本数据相同，EOF 无多余帧，进程退出 0 |
| 隔离和收尾 | 任务退出 0，临时数据目录清理，Fresh 摘要未变，任务注销，连接释放，宿主退出 0。前后核对 55 条 ACL、基本会话、原光盘与旧克隆。未操作 Workbench、SSH、引擎或其他候选 |
| 离线复算 | 验收包解压校验及三份执行脚本比对通过。报告和日志按字节复算一致。错误场景、CLI 摘要、缺失能力、协议不符、响应 ID 重复、错误代码不符、缺失字段和收尾失败 8 组副本均拒绝 |

宿主原件位于 `F:\AISC-QA\Evidence\D164-P02`，仓内文本按 Git 规则规范为 LF。

| 原件 | SHA256 |
|---|---|
| request.json | 4a12e31aaf02610b21f590bc938ef3eacdef6edce1900cf75e3038bf23327f92 |
| payload.zip | d3377a625db1c318061fc846a6876495d28ad69d888da86539656fc9d5132eb8 |
| result.json | 538b7d95d04ac47458f2baf59f21992d21b85688ffa04343b9196e7254166e21 |
| audit.txt | 6326d4a22f1b7f1773afeef568b38ff240512dfee362ec6250d7c243a8d6fc93 |

仅本项安装版自动检查通过。配套 0.4.0、已安装旧端、后续兼容端、协议不符端的实际连接、外部 SSH、2.2.2 Workbench 连接 0.4.0 及操作限制手测仍 NOT RUN，不签收 P02 或批次。

### D-168 · 证据采纳范围

2026-12-28 · [主开发裁定](../../acceptance-scope.md#p02-能力协商与版本配对)采纳上述已验证结果及 [OpenSSH 回环](../../acceptance.md) 对应的断言。四项安装版实际连接待验。两组 0.4.0 交第 5 批，主开发操作交 Preview。原始失败、复测及未测状态保留。

## D-186 · 原 .542 的本地实连准备

[本次范围](../../../../DECISION.md#L593)。复核原 .542 的提交、运行、轮次、清单和安装包。宿主机在 `F:\AISC-QA\Setup\b1-d185` 解出指定提交的 src/aisc 与 packaging/aisc.spec，核对模块来自独立目录，用 PyInstaller 构建三个临时 CLI，未改工作树或版本文件。隔离临时目录仅检查各自真实进程的 ready 握手和 EOF 退出，均为 CLI 0.3.2，退出码 0。此表只证明输入材料。

| 对端 | 来源及差异 | 协议与能力数 | 临时 CLI SHA256 |
|---|---|---|---|
| 旧端 | v2.2.2，579f3c63 原样 | 4，未提供能力表 | `a1ad0052a439fda1584c7e6b8b4c2ce285abad08dfe9284c28fd631eb2311f13` |
| 兼容测试端 | 66e02ff0，仅在能力表增加 qaAdditional | 4，10 | `434a13ee0aa6ad128179fcea06a8462bceeea464e69bf444893c4b0dfabadc70` |
| 不符端 | 66e02ff0，仅将握手协议改为 5 | 5，9 | `f736e5744a29b626edd7e1f111c3d68500b3f1d094d9e1f75d8a13d66cf06f2c` |

外部 SSH 未提供独立测试机，保留 NOT RUN。未使用回环替代。上述兼容端为源码构建的协议测试端，第 5 批真实 0.4.0 配对另验。

### 三组安装版连接结果

2026-12-28 · [D-186](../../../../DECISION.md#L593)。沿用 [D-164](../../../../DECISION.md#L394) 绑定的 fresh-005、BIOS、原 .542、CLI 摘要及 Fresh 首测。基本会话、55 条受限联网规则。PowerShell Direct 仅派发 AiscQA 限权交互任务。启动真实已安装的 Workbench，以 --aisc-cli 指向各自 CLI。各自复制原随包资源，隔离临时数据、WebView 与配置，通过来宾本地 WebView 读取实际 IPC 和页面结果。未改用户现有选择。

- 首轮 `F:\AISC-QA\Evidence\peers-d934a0547519.txt`，SHA256 `c406557da53539644f3ef4a9012c856726b4bd00ec01516072044c7acc6b6a72`。三组均 FAIL，任务退出 3。临时脚本把规范路径与普通路径直接比较，提前停在身份校验。宿主正反对照确认规范路径与 Windows 扩展路径指向同一文件，其他文件仍被拒绝。修正临时脚本后另存复验，不覆盖失败。
- 复验 `F:\AISC-QA\Evidence\peers-39c69e64a692.txt`，SHA256 `53598113986da076b12cb3796bbbf46d157a7bb3b68961c1928e072e47a9256e`。三组均明确指向所选 CLI。任务退出 0，原有 1 个 Workbench 进程、容器集合和原 Fresh 报告摘要前后未变。两轮仅清理对应临时目录和任务。

| 对端 | 实际请求及响应 | 复验 |
|---|---|---|
| v2.2.2 旧端 | 协议 4，资源匹配，订阅状态只读查询成功。页面显示受限、缺项及升级提示。cc_switch_routing 的状态请求返回 WB_ERR_CAPABILITY_UNSUPPORTED，指明缺 providerConfig 及升级或切换办法。与[派发前能力检查](../../../../../../../workbench/src-tauri/src/serve.rs#L72)一致 | PASS |
| 兼容测试端 | 协议 4，资源匹配，额外 qaAdditional 可见，限制列表为空，订阅状态查询成功 | PASS |
| 协议 5 测试端 | 仍选中显式目标，握手返回 WB_ERR_CLI_PROTOCOL，提示修正启动参数，未切换到随包 CLI | PASS |
| 外部 SSH | 暂无独立测试机，不启服务，不计回环 | NOT RUN |

P02 仍阻塞 P03，不代填主开发手测。
