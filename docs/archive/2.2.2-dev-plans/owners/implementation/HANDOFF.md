# implementation 切片交接

## 第 15 批 · preview.6 反馈

2026-12-13，集成分支 `2.2.2-implementation-integration`，代码提交 `6abd288f`。U-26、U-27 的实现与两轮评审修复已集成。[安装版验收 #160](https://github.com/Wifabric/AISC/issues/160) **NOT RUN**。本批未发布、未覆盖升级、未签收。上一批 [preview.6](../../preview6.md) 仍为 **BLOCKED**，[U-25](../../decisions.md#U-25) 独立补验。

[PR #161](https://github.com/Wifabric/AISC/pull/161) · [规格 #153](https://github.com/Wifabric/AISC/issues/153) · [工单图](../../batch-15-tickets.md) · [批次记录](../../evidence/batch-15.txt) · [评审与复核](https://github.com/Wifabric/AISC/pull/161#issuecomment-7674461870) · [双引擎实收证据与安装版复验单](../b62.evidence.md)

### 集成与验证

下表列出每张工单的集成提交和本机范围门禁编号。各工单最终范围检查均通过，门禁与日志按工单归档在集成树的 `.tools/worktree-archive/`，不入库。

| 工单 | 集成提交 | 范围门禁 | 验证内容 |
|---|---|---|---|
| [b56](tickets/b56.md) | `e626ec54` | `0767a96b8b0a` | 正常端口原地同步，核验监听、入口和队列。首次 vendor 失败，随后一次结果 UNKNOWN，固定 `c7a23ec9` 复跑通过。 |
| [b57](tickets/b57.md) | `d7a78ebc` | `8898eeb7707a` | 无标签时迁移，端口占用时回滚并保留期望队列。 |
| [b58](tickets/b58.md) | `f28038e7` | `0f1102f4db27` | 模拟 IPC 核对关闭最后一个标签触发恢复，结合 b60 验证后端 resume。 |
| [b59](tickets/b59.md) | `8c92d72e` | `0a70f7d48783` | 有标签时启停和重排，拦截禁用最后一家，核对在途与下一次请求。 |
| [b60](tickets/b60.md) | `e73d2674` | `7964d1e425d7` | 最多自动重试三次，手动恢复、错误详情和回滚结果分开验证。 |
| [b61](tickets/b61.md) | `aee115c5` | `abe951f2553e` | 区分当前徽标、当前行刷新和顶部列表刷新，保留官方账号确认。 |
| [b62](tickets/b62.md) | `6966256e` | `0f07b9b453d2` | 双引擎在隔离 Docker 中回放，核对等待、回滚、重试、故障回退与上游实收。安装版待验。 |

### 评审修复与复核

依 [D-51](../../decisions.md#D-51) 从 `b9372dc9` 评审整个 PR，包含 [preview.6 复盘改动](../preview6-retro.md)。首次集成 `6966256e` 全量门禁 `2a7b4d6bb619` 通过。

1. `8d7f811e` 合入 `143afdb4`。补明 IPC 模拟边界，覆盖窄屏重试和详情展开，落实稳定错误码、路由键及 VMware 身份验证建议。巡检遵守标签保护，两端启动恢复独立，启动重试计入上限，面板显示失败原因。另修复冷启动提前覆盖旧端口的问题。Claude、Codex 隔离回放通过。范围门禁首次 UNKNOWN，复跑 `be72ab3d59a3` 通过。集成全量门禁 `047f366e268c` 通过，Python 2159 通过、76 跳过，Rust 437 通过、2 忽略，Vitest 1102 通过。[CI 49123565930](https://github.com/Wifabric/AISC/actions/runs/49123565930) 通过。
2. `0ccf54f2` 合入 `6abd288f`。零标签首读到巡检遗留的 `waiting_tabs` 时只恢复一次，手动重试后忽略旧读取结果。范围门禁 `b3e3e589cb2e` 通过，Vitest 1104 通过。Chromium 验证 24 种布局，覆盖双引擎、中英文、两种模式和三种宽度。12 种路由布局逐一操作等待关页、回滚成功、恢复失败三种提示，36 组展开与重试交互均通过。

### 待验范围

面板测试使用模拟 IPC，容器回放显式传入标签状态。隔离回放覆盖本地模拟上游实收，其中流式请求与下一轮使用真实 tmux CLI，迁移检查按 CLI 配置发请求。获准后按 [b62 复验单](../b62.evidence.md) 在同一候选安装包上核对真实标签变化、另一引擎与其他工作区连续性、直连刷新和登录边界，以及实际派发。逐项记录首次结果、干预与复测，交由主开发签收。

## 第 14 批 · preview.5 反馈

2026-12-13，集成分支 `2.2.2-implementation-integration`，代码提交 `b39fdd9b`。U-23、U-24 已完成实现和复核。[安装版验收 #151](https://github.com/Wifabric/AISC/issues/151) **NOT RUN**，[preview.5](../../preview5.md) 仍为 **BLOCKED**。构建和发布下一候选版须由主开发另行决定。

[PR #152](https://github.com/Wifabric/AISC/pull/152) · [双线评审](https://github.com/Wifabric/AISC/pull/152#issuecomment-7669436863) · [规格 #143](https://github.com/Wifabric/AISC/issues/143) · [工单图](../../batch-14-tickets.md) · [修复与复测证据](../b14-review.evidence.md)

| 工单及证据 | 集成提交 | 交付内容 |
|---|---|---|
| [b48](../b48.evidence.md) | `c458eff9`，证据快进至 `04f308e8` | 写入前识别旧包及受保护文件，列出冲突路径 |
| [b49](../b49.evidence.md) | `80a6643b` | 暂存、校验、替换及失败回滚 |
| [b50](../b50.evidence.md) | `8a64e5b8` | 清理历史官方包，补跨版本升级用例 |
| [b51](../b51.evidence.md) | `e6db8465` | 区分安装与镜像状态，保留旧镜像并支持重试 |
| [b52](../b52.evidence.md) | `8761efaf` | 修复 Codex 双入口依赖的终端生产构建 |
| [b53](../b53.evidence.md) | `55ae2edf` | 显示故障后重建视图并接续原会话 |
| [b54](../b54.evidence.md) | `50e2e8cc` | 提供重新加载、复制诊断和关闭标签操作 |
| [b55](../b55.evidence.md) | `a6b975c0` | 交付安装版验收脚本与[补充清单](../../HANDTEST-supplement.md)，真机待测 |

依 [D-44](../../decisions.md#D-44) 从 `c07fe4b7` 评审至 `a6b975c0`，覆盖 R1–R7 及 b48–b55。评审修复分支 `06297855` 合入 `b39fdd9b`。

## Standards

**4 项硬性问题已修复。**

1. 回滚前核对文件身份和摘要。遇到并发写入保留对方文件及备份原件，返回 46。
2. 清理备份失败后重试两次。仍失败则返回 48，安装器提示已安装及清理告警。
3. b51、b53、b54 补记模拟边界和另测安排。隔离 Docker 验证及真实 xterm 测试覆盖部分链路，安装版跨层验证仍由 #151 跟踪。
4. Chromium 实测中英文 160×220 CSS 像素面板，三个操作均可点击，可纵向滚动且无横向溢出。

**2 项判断均已采纳。** 预检和替换共用流式摘要计算。为安装阶段退出码命名，并核对 CLI 与 NSIS 对 43–46、48 的处理。

## Spec

**4 项规格问题已修复，未发现明确越界扩展。**

1. 预检复用严格校验的禁用路径规则，在写入前列出包括 `downloads/user.pyc` 在内的冲突及处理建议。
2. 先保存 HKCU 与 PATH，注册写入并回读成功后才清理备份。模拟拒写后原注册值和 637 个文件摘要全部恢复。
3. 终端写入完成后才推进游标，重放时保留已应答数。双查询在已发 0、1、2 条时中断，恢复后各应答一次。
4. 验收汇总保留首测 FAIL，即使无人干预且复测通过也不会改为全 PASS。

**复核另修复两处。** 静默迁移仅从探测副本剔除旧安装拥有的精确 PATH 项，保留同前缀路径及其他 CLI。终端补齐 CSI 5n 和次设备属性（Secondary DA）应答识别，真实 xterm 在已发三条时中断并恢复，四条查询各按序应答一次。

### 第 14 批验证与待验项

- 评审工作树范围验证 `01c24089af5e` **FAIL**。Python 2,129 项通过、76 项跳过，因缺未入库的侧车 binaries，Rust 编译中断。复用集成树编译资源后 Rust 单独复测通过。
- 集成提交 `b39fdd9b` 完整本地验证 `5e32eb952e76` **PASS**。Python 2,130 项通过、273 个子测试通过、76 项跳过、46 条警告。Rust 437 项通过、2 项忽略、23 条警告。Vitest 117 个文件、1,094 项通过。vue-tsc、613 项依赖校验、计划一致性通过。i18n 仍有非阻断的孤立键告警。[CI 49090396618](https://github.com/Wifabric/AISC/actions/runs/49090396618) 通过。未运行发布门禁。
- 最终 NSIS 使用替身应用编译，覆盖 630 个资源路径。`.tools/nsis14/run-d7fa1a/probe/` 下 CLI 参数与分支探针 13 项、PATH 探针 8 项均通过。Chromium 生产构建测试及模拟 Tauri IPC 的真实组件测试通过。
- 主开发另行授权后，用同一候选安装包验证升级矩阵、真实注册表与回滚、镜像重试、十组 DOM/WebGL、原会话与任务、可见及隐藏窗口、系统剪贴板。逐项记录首测、干预及复测，保留失败结果。

## 第 13 批 · preview.4 反馈

集成分支 `2.2.2-implementation-integration`，代码提交 `36f452b5`。[PR #142](https://github.com/Wifabric/AISC/pull/142) · [父工单 #133](https://github.com/Wifabric/AISC/issues/133) · [工单图](../../batch-13-tickets.md) · [裁定记录](../../decisions.md)。

### 实施与集成

| 工单 | 集成提交 | 交付内容 |
|---|---|---|
| 01 | `a9fd44d1` | 旧工作区 GitHub MCP 残留清理 |
| 02 | `6dd4f2b1` | Docker socket 挂载变更重建与失败恢复 |
| 03、04 | `f7beb25d`、`bf88ea3d` | Claude、Codex 原生路由 |
| 05 | `e7c7e7ee` | 旧聚合迁移及新工作区默认直连 |
| 06 | `7df29472` | 供应商卡片与登录交互 |
| 07 | `dcec4a9a` | 移除旧派发并联测双引擎 |
| 08 | `a46130b0` | 安装版复测工具和[验收表](../b47.evidence.md)，实测 NOT RUN |

### 评审与复核

按 D-34 从 `ab8dad19` 对照 PR 全部改动，覆盖已有 b37、b38。规范评审 3 项及补充 1 项、规格评审 4 项和后续恢复问题均已修复并复审。修复提交 `08999387` 合入 `36f452b5`，两者文件树一致。

- Docker 预检识别停机容器仅挂载策略变化的情形，普通启动仍禁止复用不符的挂载。重建前按实际挂载与目标配置提示可写层风险。
- 双引擎从空路由切回官方直连时恢复官方入口并保留登录。核对原生故障回退队列的持久化成员及顺序。同步失败后重新读取已保存的设置，显示待同步告警并允许直接修改。
- 门禁执行期间检出状态变化时结果标为 UNKNOWN。并行验收单项抛异常时该项记 FAIL，保留其他项的独立结果。

### 验证范围

- 全量提交前门禁 `4eca236021e2` PASS。运行基点 `a46130b0`，含随后提交为 `08999387` 的 18 个暂存文件。Python 2103 通过、273 子测试通过、76 跳过，Rust 437 通过、2 忽略，Vitest 1080 通过。vue-tsc、vendor 校验（613 项）和计划一致性通过。i18n 未引用键告警不阻断。
- 断网 Docker 环境中 Claude、Codex 真实 CLI 对接本地模拟上游通过。真实 Docker socket 变更及失败回滚通过。双引擎 × 两语言 × 两模式 × 三种侧栏宽度共 24 组布局通过。官方登录仅用隔离合成数据验证，未实测个人账号。
- [Workbench CI](https://github.com/Wifabric/AISC/actions/runs/49068543141) 已通过的提交为 `a46130b0`。评审修复后的最终 CI 待核验。D-35 发布依赖检查仍为 FAIL。

### 待办与交付边界

尚未合入 develop，未发布，未取得新版 CI 安装器。核验最终 CI，提交主开发裁定 Codex 版本并复跑发布门禁。取得独立发布授权和相应产物后，按 [b47](../b47.evidence.md) 核对安装器、覆盖升级，执行完整自动化及四个入口的安装版验收。工单 08 尚未签收，HANDTEST 与 retro 待实际执行后登记。

---

## 第 12 批 · 历史交接

- **集成分支** `2.2.2-implementation-integration`
- **head** 第 12 批基点 `851ec9b9`，代码提交 `854b5d527b38f2a717dc9b0af3ff6bc7b614d000`
- **PR** [#132](https://github.com/Wifabric/AISC/pull/132) · [父规格 #123](https://github.com/Wifabric/AISC/issues/123) · [依赖图](SPEC.md#第-12-批工单图)

## 工单状态

下表记录集成分支上的自动化与隔离验证。各行链接指向工单证据。第 12 批 CI 安装包场景全部 **NOT RUN**。

| 工单 | 状态 | 验收形态结果 |
|---|---|---|
| [b29 · #124](../b29.evidence.md) | 已合入 `b800f9bf` | 隔离 Linux 容器中，Codex 标签与 Bash 入口均到达登录页。待 T5-A。 |
| [b30 · #125](../b30.evidence.md) | 已合入 `a92d5588` | 组件测试覆盖六向切换、启停和工作区隔离。有标签时阻止写入，关页后放行。待 T3-F。 |
| [b31 · #126](../b31.evidence.md) | 已合入 `543db57a` | 控制响应即时刷新，同会话下一请求按新顺序派发。待 T3-A、T3-D、T3-G。 |
| [b32 · #127](../b32.evidence.md) | 已合入 `336738b1` | 本地 HTTP 上游验证按序回退、下一请求回到首选、输出后不重放。待 T3-G。 |
| [b33 · #128](../b33.evidence.md) | 已合入 `ba01c2a4` | 真实 Claude 原生菜单去重，模拟上游收到选定模型，退出聚合恢复个人选项。待 T3-B、T3-C、T3-E。 |
| [b34 · #129](../b34.evidence.md) | 已合入 `d61cb010` | 缩短时限验证建连、首响应和空闲超时。待 T3-H 完整时长验证。 |
| [b35 · #130](../b35.evidence.md) | 已合入 `fa756290` | 两种模式下，成功回退提示仅出现一次，3 秒后消失。待 T3-I。 |
| [b36 · #131](../b36.evidence.md) | 已合入 `6ab71cb1` | 并发实收 A、C、B，重排后旧请求仍回退至 B，新请求首选 C。待 T3-J。 |

## 自审

- 两轮 `code-review` 提出的 3 项规范问题和 5 项规格问题均已修复。`af5bc442` 合入 `854b5d52`。见[评审修复复核](../b12-review.evidence.md)，覆盖个人认证保留、异常流和中断不重放、原生默认模型备选及回退通知。
- `6ab71cb1` 的 Windows 发布门禁及 [PR CI](https://github.com/Wifabric/AISC/actions/runs/49021613413) 通过。评审修复分支另有范围门禁、断网 Docker 六模块及通知联测证据。前述发布门禁与 PR CI 只适用于 `6ab71cb1`。
- 评审修复后的代码提交 `854b5d52` 通过 [Workbench CI](https://github.com/Wifabric/AISC/actions/runs/49023394732)。在该提交及交接文档工作树上运行 `pwsh -NoProfile -File scripts/local-gates.ps1 -Release`，退出码 0，LOCAL GATES PASS。Python 2105 通过、82 跳过、46 警告、258 子测试通过。Rust 437 通过、2 忽略。Vitest 116 个文件通过、1 个跳过，1079 项通过、2 项跳过。615 项校验、计划一致性和发布依赖检查通过，4 个镜像源可达。
- 已知未覆盖项见 [b35 验证边界](tickets/b35.md#执行补充--ipc-验证边界)。jsdom 中的 `mockIPC` 将实际请求转发给 CLI，经 Docker 和生产适配器读取通知。原生 WebView、Rust 命令桥及安装包尚未联测。连接时限验证覆盖 TCP，外部代理隧道及 TLS 握手未验证。

## 未决项

- 本地 preview.3 的 T5-A 保留 **FAIL**。隔离环境双入口通过后仍需用 CI 安装包复测。见[门禁缺项](../../BLOCKED.md)和[手测补充](../../HANDTEST-supplement.md)。
- 待核对交接文档提交的 PR CI，合入 develop 后核对同提交 CI。尚无本批 CI 预览安装包验收结论。

## 共享冲突

- [D-19、D-20](../../decisions.md) 约束 Codex 配置与模型派发。b35、b36 合并时保留模式参数与在途校验，按共享代理和路由模块的合并内容重算 `vendor/checksums.txt`。评审修复统一了派发快照校验，同时更新相关校验和。
- 共享文件冲突已解决。按 D-23 保留主开发交付确认，未改版本事实源。

## 下一步

1. 主开发核对 [PR #132](https://github.com/Wifabric/AISC/pull/132) 最新提交、个人认证保护和截断响应处理，核验门禁后合入 develop，确认对应提交 CI 成功。
2. 发布递增预览标签，核对 CI 安装包和哈希，分别新装与覆盖升级。复测 T5-A 及 T3，记录实际供应商、模型 ID、请求次数和回退提示。
