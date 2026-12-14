# AISC 开发时间线

链接指向当期日志，包含未发布候选与后续补记。交付结论以发布验证为准。查[未决事项](TODO.md)或[归档目录](archive/README.md)。以后每版在此补一行摘要和证据链接，版本内无需再建日志。

## Workbench 与随包 CLI

| 当期记录 | 交付与证据 |
|---|---|
| [2.2.2](archive/2.2.2-dev-plans/DEVLOG.md) | CLI 0.3.2。终端与安装升级、原生路由和直连刷新。15 批，preview.3 仅本地，其余六个预览有标签。[正式验证](archive/2.2.2-dev-plans/final.md) · [复盘](archive/2.2.2-dev-plans/WRITEBACK.md) |
| [2.2.1](archive/2.2.1-dev-plans/DEVLOG.md) | 供应商配置、远程 SSH、文件排序与镜像重建。[手测](archive/2.2.1-dev-plans/HANDTEST.md) |
| [2.2.0](archive/2.2.0-dev-plans/DEVLOG.md) | 策略组、终端闪烁和设置导航，八轮预览。[发布说明](archive/releases/v2.2.0.md) |
| [2.1.20](archive/2.1.20-dev-plans/DEVLOG.md) | CLI 0.3.1 发布并复核安装。候选记录不能证明预览标签已发布。[交付](archive/2.1.20-dev-plans/DELIVERY.md) |
| [2.1.19](archive/2.1.19-dev-plans/DEVLOG.md) | CLI 0.3.0 定版，安装交互复验。[交付](archive/2.1.19-dev-plans/DELIVERY.md) |
| [2.1.18](archive/2.1.18-dev-plans/DEVLOG.md) | 随包 CLI 0.2.0，扩展模块和个人能力。PyPI 上传另计。[交付](archive/2.1.18-dev-plans/DELIVERY.md) |
| [2.1.17](archive/2.1.17-dev-plans/DEVLOG.md) | 扩展市场、工作记录阅读和中断恢复。 |
| [2.1.16](archive/2.1.16-dev-plans/DEVLOG.md) | 统一管理扩展、Docker 资源与缓存，测试入口收敛到 pytest。 |
| [2.1.15](archive/2.1.15-dev-plans/DEVLOG.md) | 远程工作区和预览修复。 |
| [2.1.14](archive/2.1.14-dev-plans/DEVLOG.md) | 工作记录与恢复验收，更新用户文档。 |
| [2.1.13](archive/2.1.13-dev-plans/DEVLOG.md) | 变更页、会话查看和 Docker 管理，CLI 开始独立使用 cli-v 标签。 |
| [2.1.12](archive/2.1.12-dev-plans/DEVLOG.md) | 分发策略调整，Workbench 和 CLI 分轨。[决策](archive/2.1.12-dev-plans/decisions.md) |

## 早期版本与专题

- [贡献者 PR 接入与职责分工](archive/workflows/pr-intake-workflow.md) · [历史发布说明](archive/releases/)

- 开发标签与供应商、性能和 SSH 补记。[2.1.11](archive/2.1.11-dev-plans/DEVLOG.md) · [2.1.10](archive/2.1.10-dev-plans/DEVLOG.md) · [2.1.9](archive/2.1.9-dev-plans/DEVLOG.md)
- 独立分发早期记录，旧 v0.x 名称沿用当时记录，随包版本、标签和 PyPI 上传分别核对。[0.1.1](archive/early-history/0.1.1.md) · [0.1.0](archive/0.1.0-dev-plans/DEVLOG.md)
- 八月工作台探索，两个 Phase 草案编号与十一月的正式版分开。[2.3.0-dev](archive/early-history/2.3.0-dev.md) · [2.2.0-dev](archive/early-history/2.2.0-dev.md)
- 桌面与运行时。[2.1.5](archive/early-history/2.1.5.md) · [2.1.4](archive/early-history/2.1.4.md) · [2.1.3](archive/early-history/2.1.3.md) · [2.1.2](archive/early-history/2.1.2.md) · [2.1.1](archive/early-history/2.1.1.md) · [2.1.0](archive/early-history/2.1.0.md) · [2.0.5](archive/early-history/2.0.5.md) · [2.0.4](archive/early-history/2.0.4.md) · [2.0.3](archive/early-history/2.0.3.md) · [2.0.1](archive/early-history/2.0.1.md) · [2.0.0](archive/early-history/2.0.0.md)
- 早期工具。[1.5.2](archive/early-history/1.5.2.md) · [1.5.1](archive/early-history/1.5.1.md) · [1.5.0](archive/early-history/1.5.0.md) · [1.4.0](archive/early-history/1.4.0.md) · [1.3.2](archive/early-history/1.3.2.md) · [1.3.1](archive/early-history/1.3.1.md) · [1.3.0](archive/early-history/1.3.0.md) · [1.2.3](archive/early-history/1.2.3.md) · [1.2.2](archive/early-history/1.2.2.md) · [1.2.1](archive/early-history/1.2.1.md) · [1.2.0](archive/early-history/1.2.0.md) · [1.1.3](archive/early-history/1.1.3.md) · [1.1.2](archive/early-history/1.1.2.md) · [1.1.1](archive/early-history/1.1.1.md) · [1.1.0](archive/early-history/1.1.0.md) · [1.0.0](archive/early-history/1.0.0.md)
- [跨版本约定与 Stage 记录](archive/early-history/DEVLOG.md)。原日志按提交 215f5272 的行号标识来源，同版分散记录合并存放。
