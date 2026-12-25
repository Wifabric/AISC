# b1 验收整改 · 2026-12-26

[主开发裁定 D-114 至 D-116](../../DECISION.md) · 集成基点 31cb602f · 首轮整改 6d541f4b · 复核提交 da148187。工单均从集成分支建立独立工作树，按依赖串行合入。未改变版本事实源。

| 工单 | 主提交与范围门禁 | 已执行 | 仍待验证 |
|---|---|---|---|
| [T01](evidence/T01/u94.md) | 74243af1 · ff34c6b19d46 | Windows 管道结束及异常回归、容器长输出 | 安装版、真实 Claude 与 Codex、WSL / Linux 对照 |
| [T12 宿主](evidence/T12/hyperv.md) | 46d3364c · 41fd7cfc960b | 关机检查点导出、克隆校验等模拟测试 | 实际克隆、新 ID、嵌套 Docker 与控制台隔离 |
| [T12 来宾](evidence/T12/guest.md) | 19bd049a · e6cdfc11b8e6 | internal.537 实物摘要、来宾身份及场景替身测试 | 真实安装、故障与恢复 |
| [T12 执行条件](evidence/T12/guard.md) | da148187 · ef0c24c68e48 | 复核审查项 | 同一候选现场核对 |

## 增补实测

在 E:/projects/projects/AISC 加载 scripts/agent-env.ps1，确认 aisc 源自本工作树 src。使用 T01 同一镜像，断网、临时独立数据根、无宿主挂载。基线 31cb602f 的两次长输出均完整，但退出码均为 1。整改后用真实 CLI 输入中文、seq 1 40000 与 END=42，两轮完整，各自退出 0、7。另在 sleep 12 运行中通过管道写入 Ctrl+C 字节，读取上条命令状态为 130 并以该状态退出。经 serve --stdio 的 session.open 两轮分别中断 sleep、核对 130、继续输出至 2000 及 END=42，pty.exit 分别为 0 与 7。探针退出码 0。本地记录 .tools/b1-u94-check/。未物理按键，未代替安装版桌面验证。

## Standards

独立审查发现 2 项。最高风险为 ImageRetry 预检和执行条件不一致，可能卸载同版。已统一执行前检查并测试拒绝路径。T01、T12 工单已声明替身边界及独立实测要求。

## Spec

独立审查发现 3 项。最高风险为同版本重试构建的恢复结果可能关联到错误安装包。内部候选恢复须核验首装记录和实际安装内容。另两项为镜像重试误用同版、首装误用限额盘，见[整改复验](evidence/T12/guard.md)。

## 验收边界

旧 .537 在原预检入口退出 1，整改后读取实际版本退出 0，无专用来宾时 Fresh、Recovery、ImageRetry、LowSpace 均为 MISSING_ENV。该包只用于兼容验证，不能代替新源码的安装包。当前按[手测清单](../../HANDTEST.md)继续验收，不记 acceptance PASS。
