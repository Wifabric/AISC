# implementation 切片交接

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
