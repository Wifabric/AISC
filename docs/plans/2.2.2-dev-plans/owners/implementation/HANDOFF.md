# implementation 切片交接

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
