# T07 · 统一供应商回归和发布检查

2026-12-28 · [#183](../../owners/wangyuncepu/tickets/T07.md) · [SPEC A](../../SPEC.md) · [D-42、43](../../../../DECISION.md#r1-验收矩阵与执行入口)。分支 `2.2.3-b2-t07`，基点 `4b0906698d0e5bee57f8bce10367a486f57616ac`。Windows x64、Python 3.12.7、Node 22、Docker Desktop Linux 29.10.1。版本文件沿用 Workbench 2.2.2、CLI 0.3.2。

## 执行与判据

工作树根加载环境。以下 `$bundle` 指向已备好的随包 Linux x64 下载目录，需含版本清单中的三个归档。未设环境变量时取仓库的 `container/downloads`。本地须有 `super-claude:latest`、完整开发依赖和 Playwright Chromium。所有派发均使用真实随包引擎、临时数据、合成身份和本地模拟上游。只读挂载，容器禁止联网和拉取镜像。

```powershell
. ./scripts/agent-env.ps1
$env:VITEST_MAX_WORKERS='3'
python -m pytest -q tests/test_provider_regression.py
$env:AISC_RESUME_BUNDLE=$bundle
python scripts/provider-regression.py
python scripts/provider-regression.py --engine codex --mode route
```

[调度入口](../../../../../../../scripts/provider-regression.py)默认快速，可单独给引擎或模式。报告为 `.tools/provider-regression/<quick|targeted|full>/report.md` 和 `report.json`。留存复测可用 `--output <目录>`。请求数组在快速和派发回放中依次记录标记号、主请求或辅助请求、接收方、HTTP 状态。主请求按锁定版本的工具列表与用户输入标记判定。原生切换和迁移按回合显示引擎、接收方、主请求数，Workbench 回放按引擎、回合、接收方留证。只导出固定字段与受限值，不导出原始日志、请求体、会话 ID、凭据或个人路径。

发布前 Windows 执行 `pwsh -File scripts/agent-gates.ps1 -Release`，Linux 执行 `bash scripts/local-gates.sh --release`。两者经 [release-runtime.py](../../../../../../../scripts/release-runtime.py) 现跑 `python scripts/provider-regression.py --full`，要求进程退出 0 且本次输出完整通过标记。既有原生菜单、代理故障回退和套接字重启检查保留。快速及定向不能替代完整模式，完整模式拒绝筛选。已登录和官方不可达分别复用快速的正常和超时，配合未登录、失效共 16 组，每条路径的恢复点另验。安装版证据单独核对。

## 首测与负对照

- 先写公开命令测试。最初缺入口，缺依赖时没有报告。接线后 Codex 直连首跑旧回放无逐场景记录，调度报 ERROR。最初仅比较回合数量和返回码时，重复、错误回合、错投、错误身份、未完成、标记异常、官方访问、无效故障和越界数据等 9 组测试失败。补上逐回合判定和报告字段白名单后通过。
- 旧发布检查接受了只有定向结果的模拟执行。接入完整入口后相同输入被阻止。完整调度按外部命令结果回放，覆盖成功、缺包、缺记录、重复记录、夹具损坏、超时、跳过 Workbench 断言、异常退出清理和 T16 连续性证据缺失。定向测试 26 通过。另将随包目录设为不存在的临时路径，实际运行 `python scripts/release-runtime.py` 返回 1，完整报告 51 行全部 BLOCKED，其中基础状态 16 组。`--full --engine codex` 返回 2。该调度回放不计作完整实跑。
- 断网容器内存注入，未写回夹具。Codex 直连令 B 的身份校验失败，首轮报 FAIL / credential。禁用第二阶段故障，B 回合成功却因独立控制未超时报 ERROR / control。另将一条标记 9 的官方辅助请求记录注入第三方直连第 10 轮，报 FAIL / receiver，保留 9 辅助 official、10 主 a 和 10 辅助 a，后续未跑点报 BLOCKED。路由回放第二阶段额外注入一条无控制头的官方账号查询，B 回合成功仍报 FAIL / receiver，`official` 为 `timeout`，独立控制仍为 `timeout`。未推断 [T06 首测](../T06/README.md)的具体原因。

## 快速实测

Claude Code 2.1.346、Codex 0.177.4、cc-switch 5.13.0。每条路径独立容器，连续正常、超时、恢复，恢复含第二标签。分别在 Claude 消息接口和 Codex 账号检查接口用独立请求确认故障。下表列 B 的主请求数 / 辅助请求数。

| 引擎与模式 | 正常 | 超时 | 恢复 | 引擎官方命中 |
|---|---:|---:|---:|---:|
| Claude 直连 | 1 / 2 | 1 / 2 | 2 / 4 | 0 |
| Claude 路由 | 1 / 2 | 1 / 2 | 2 / 4 | 0 |
| Codex 直连 | 1 / 1 | 1 / 1 | 2 / 2 | 0 |
| Codex 路由 | 1 / 1 | 1 / 1 | 2 / 2 | 0 |

首次完整快速 12/12 PASS，16 个用户回合唯一，24 次辅助请求。每条请求凭据归属正确，所有回合空闲且会话标记有效，官方登录原件不变。复测使用 `--output .tools/provider-regression/recheck`，12/12 PASS，实收、故障和身份结论均一致。留存[脱敏 JSON](quick.json)和 [Markdown](quick.md)。

## 专项抽验

- [T04 派发](../../../../../../../tests/integration/docker/replay_provider_dispatch.py)按每引擎三容器复验。参数 `control` 只做官方第 9 轮重试，直连和路由各自独立。官方均 503、200。第三方双标签 10、20 各 a，热切 11、21 各 b，直连 12 仅 b(503)，路由 12 为 b(503)、a(200)，22 为 b(503)、a(503) 后停止。无错误身份、禁用节点或官方兜底。全部 6 组通过。
- 分别对 Claude 和 Codex 抽验未登录直连和失效路由，各仅 1 次主请求由 B 处理。退出重启专项在同一隔离容器内检查两个路径的登录、历史和临时目录，三次退出码 0、77、0，清理容器成功。
- 首次刷新 8、忙碌等阻止 4、部分失败重试 1、未知等派发状态 3、确认续接 4 组组件断言通过。双引擎同名第三方切回官方保留登录的适配器测试通过。初版原生报告桥的回调漏写 async，两个原生文件加载失败。修正后实际 Vitest 各 2 项通过，官方互切和热切共 8 次主请求，旧 Codex 摘录与原位恢复共 7 次，均符合接收方及轮号断言。
- [旧配置](../../../../../../../tests/integration/docker/replay_provider_migration.py)抽验 Claude 直连、Codex 路由，重启前后 B 各唯一实收一次。双引擎[原生切换](../../../../../../../tests/integration/docker/replay_native_switch.py)复验 13 轮，Claude 三轮 B、官方、B，Codex 十轮 B、官方四轮、B 三轮、官方两轮。逐轮均只有一个工具主请求。

## 门禁与边界

在另一个加载工作树工具链且未设置 `AISC_RESUME_BUNDLE` 的 PowerShell 设置 `$env:VITEST_MAX_WORKERS='3'`，执行 `pwsh -NoProfile -File scripts/agent-gates.ps1 -Scoped -Base 4b0906698d0e5bee57f8bce10367a486f57616ac`。

- 首轮 `01926ec25f3f` UNKNOWN，295.45 秒。其间补入 T16 渲染等待超时与实收检查，输入摘要变化。Python 1 失败、2714 通过。首轮加载的旧版完整成功回放只有 T16 通过标记，没有 22 次实收数组。独立红测验证该差异，补上主工作区 18、另一工作区 4 条有回合号的实收样本，保留缺证据与超时负对照。
- 复测 `fe5501eaf2bc` PASS，389.61 秒。Python 2717 通过、76 跳过、2 预期失败、298 子测试通过，Vitest 118 文件 1149 通过，2 文件的 4 个原生回放另验。vue-tsc、计划检查通过，保留既有 i18n 孤立键与 jsdom Canvas 提示。Rust 无变动未纳入本次范围。提交前复算输入摘要一致。代码提交 `5182562419083c0d9a2baad50c65b4ba98867506`。
- 合入 `fd5c51d8` 得 `bd349ab3`，仅新增 T16 的四个测试文件和证据。无冲突，调度和同名保护 27 项复测通过。另用完整模式的相同调用和判定单跑 [T16](../T16/README.md) 的 `node src/features/terminal/__tests__/nativeContinuity.mjs`，未替换产品代码。实跑 78.484 秒，报告 [FAIL / continuity-timeout](continuity.json)，定向判定返回 1。未取得最终实收数组，计数 0 表示未收到可验证的完整数组，不代表上游实际未收到任何请求。该项仍阻断完整放行。U-115 由主开发另裁。

未操作日常容器、个人凭据、虚拟机、安装版或发布引用。完整自动矩阵与其余发布检查待发布前执行。双语安装版验证与主开发手测归 Preview V06、V12。

## 2027-01-02 Windows 补验

U-115 修复后在 `e2eafc46` 上运行 [T16 原入口及两项对照](../T16/README.md#2027-01-02-windows-复验)。同一输出用原判据[复算通过](../T16/windows/t07-continuity.json)，18 + 4 回合完整，无重复请求。上文首测 FAIL 保留，发布前仍须运行完整矩阵。
