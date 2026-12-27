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
