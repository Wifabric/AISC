# Workbench 2.2.2 阶段计划

**状态：阶段 6 · [正式版验证完成](final.md)，[整版复盘](WRITEBACK.md)已记录，[R1–R6 已落实](WRITEBACK.md#retro-results)，U-28 修复转下一版。[已归档](decisions.md#D-64)。**

第 15 批 [D-47 至 D-53](decisions.md#D-47) 覆盖 U-26、U-27。[PR #161](https://github.com/Wifabric/AISC/pull/161) 已合入 develop，CI 通过后发布 preview.7。[安装版 #160](https://github.com/Wifabric/AISC/issues/160) 已实测，路由主要场景通过，Claude 官方刷新和终端滚动验收仍有 [U-28](decisions.md#U-28)、[U-29](decisions.md#U-29)。按 [D-54 至 D-59](decisions.md#D-54) 进入收尾，U-28 转下一版，U-29 和缺测项[后续补验](BLOCKED.md)。[正式版说明](../../releases/v2.2.2.md)已定稿。见[交接](owners/implementation/HANDOFF.md)、[批次记录](evidence/batch-15.txt)、[工单图](batch-15-tickets.md)及[复测单](owners/b62.evidence.md)。

U-23、U-24 的[八张工单](batch-14-tickets.md)已交付实现和验收工具。[PR #152](https://github.com/Wifabric/AISC/pull/152) 的代码提交 `b39fdd9b` 已通过完整本地检查和 CI。[安装版验收 #151](https://github.com/Wifabric/AISC/issues/151) 已完成自动验收和十组终端验证，[U-25 原始缺测](decisions.md#U-25)及[后续处置](decisions.md#D-57)分别保留。

[preview.6 复盘落实](owners/preview6-retro.md) · [第 14 批交接与历史](owners/implementation/HANDOFF.md) · [规格 #143](https://github.com/Wifabric/AISC/issues/143) · [评审范围](decisions.md#D-44) · [评审结论](https://github.com/Wifabric/AISC/pull/152#issuecomment-7669436863) · [复测证据](owners/b14-review.evidence.md)

**最新验收** [preview.7 · ACCEPTED](preview7.md)

[preview.4 复盘落实与验收边界](owners/preview4-retro.md) · [preview.4 真机复测](preview4.md) · [第 12 批评审修复复核](owners/b12-review.evidence.md) · [第 12 批工单图](owners/implementation/SPEC.md#第-12-批工单图) · [修复规格](SPEC.md) · [门禁缺项](BLOCKED.md)

## 目标

Workbench 2.2.2（PATCH），共 20 项 D-1…D-22：8 悬账/WRITEBACK + 11 反馈站新反馈 + 1 新增功能（工作区容器 docker CLI + docker.sock 透传）。CLI 0.3.2 独立定版。

## 人工门位置

- 默认：预览验证阶段的**交付确认**（只有主开发）。

## 切片

| 切片 | Owner | 分支 | 范围 |
|---|---|---|---|
| implementation | 主开发指派 | `2.2.2-bN-<topic>`（逐工单，阶段 3 起） | AISC 仓内 D-2…D-8、D-11…D-22（19 项），见 `owners/implementation/SPEC.md` |

> 不在切片：D-1（版本事实源，主开发阶段 5 独占）、D-9（家目录仓 `--fix`，跨仓）、D-10（已落地 PROJECT_MAP §3）、真机 HANDTEST 执行（主开发阶段 4）。

## 批次

| 批次 | 切片 | 标题 | blocking edges | 流程 | 状态 |
|---|---|---|---|---|---|
| 1 | implementation | b1–b5 独立修复（D-19、D-13/14/15/21、D-12、D-18、D-3） | 无 | Matt | 已完成 |
| 2 | implementation | b6–b8 后端契约（D-2、D-11、D-22） | b8 等 b6 | Matt | 已完成 |
| 3 | implementation | b9–b11 供应商域（D-4、D-20、D-5） | b10 等 b9，b11 等 b10 | Matt | 已完成 |
| 4 | implementation | b12–b15 扩展/内嵌/脚本/文档（D-17、D-16、D-6、D-7/8） | b13 等 b8 | Matt | 已完成 |
| 5 | implementation | b16–b17 阶段4 入口追加裁定（b12 删除级联 + zsh 5.9.2） | b16 等 b12，b17 等 b13 | Matt | 已完成 |
| 6 | implementation | b18–b20 preview.2 修复批次（HANDTEST T1–T5 FAIL） | 无 | Matt | 已完成 |
| 7 | implementation | b21–b23 preview.3 本地包修复批次（HANDTEST 复测 T3/T5 FAIL） | 无 | Matt | 已完成 |
| 8 | implementation | [b24](owners/implementation/tickets/b24.md) Claude 默认派发与聚合选模、[b25](owners/implementation/tickets/b25.md) Codex 自更新启动 | b24 承接 b22、b23，b25 承接 b21 | Matt | 已完成 |
| 9 | implementation | [b26](owners/implementation/tickets/b26.md) 开工基点、门禁、Docker 验证、版本契约与启动诊断 | b24、b25 | Matt | 已完成 |
| 10 | implementation | [b27](owners/b27.evidence.md) 跨平台发布门禁和测试夹具 | b26 | Matt | 已完成 |
| 11 | implementation | [b28](owners/b28.evidence.md) 2.2.1 升级残留包清理与安装复测 | b27 | Matt | 已完成 |
| 12 | implementation | [b29–b36](owners/implementation/HANDOFF.md) Codex 启动、模式切换、供应商派发、聚合选模与回退 | b34、b35 等 b32，b36 等 b31 和 b32 | Matt | [preview.4](preview4.md) 反馈转第 13 批 |
| 13 | implementation | [工单图](batch-13-tickets.md) 原生路由与旧工作区迁移 | 12 | Matt | [preview.5](preview5.md) 首测差异转第 14 批 |
| 14 | implementation | [工单图](batch-14-tickets.md) 升级残留与终端恢复 | 13 | Matt | [preview.6](preview6.md) 路由和按钮反馈转第 15 批 |
| 15 | implementation | [工单图](batch-15-tickets.md) 代理迁移与直连刷新 | 14 | Matt | [preview.7](preview7.md) 已签收，[U-28 转期](decisions.md#D-56)、[U-29 补验](decisions.md#D-57)，[正式发布](final.md) |

[第 9 批证据](owners/b26.evidence.md) · [开发验证入口](../../agents/dev-test.md)。本地集成提交 e49dec4a。当时的 PARTIAL 已由[第 10 批 Windows 发布门禁 PASS](owners/b27.evidence.md)补齐。真实手测状态见[第 11 批证据](owners/b28.evidence.md)。

### 第 7 批复核与第 8 批衔接（2026-12-13）

第 7 批的「已完成」指工单代码合入 `2.2.2-implementation-integration`，当时尚未进入 `develop`。交付确认仍未通过。见[差异与门禁](BLOCKED.md)、[复核记录](owners/preview2-recheck.md)和[复测草案](HANDTEST-supplement.md)。

[第 8 批流程裁定](decisions.md)已记录。聚合模式改用原生 `/model` 直接选模，不显示来源，取消自定义 `/models`。旧实验补丁只用于复现对照。主开发已按 U-12 确认[工单图](owners/implementation/SPEC.md)。

### 第 8 批验证（2026-12-13）

- 实施记录：[b24](owners/b24.evidence.md) 合入 `1d84a8a7`，[b25](owners/b25.evidence.md) 合入 `a979e709`。已核对容器、测试和校验清单，隔离门禁副本与合入代码一致（忽略 Windows 换行差异）。
- Docker 内运行 `bash scripts/local-gates.sh`，退出 0，`LOCAL GATES: ALL GREEN`。Python 1909 passed、217 skipped、48 warnings、251 subtests passed。Vitest 116 个文件、1078 项通过。vue-tsc、615 项容器校验和计划一致性通过。i18n 孤立键非阻断告警。容器未安装 Cargo，脚本跳过 Rust 测试，记 NOT RUN。
- 第 8 批当时仅本地集成，未合入 develop，未发布。原 preview.2 手测结果保留。安装升级、Workbench 图形入口和外部供应商复测仍待主开发执行。

## 共享写冲突检查

| 共享文件 / 契约 | 涉及工单 | 处理（串行 / 归主开发） |
|---|---|---|
| `runtime.py`（工作区 key `:652-659` vs 挂载 `:46-74`/`:1183-1215`） | b6 / b8 | 串行（b8 等 b6） |
| `container/Dockerfile`（docker CLI vs zsh pin） | b8 / b13 | 串行（b13 等 b8） |
| 供应商 UI `.vue`（语义 vs 视觉） | b10 / b11 | 串行（b11 等 b10） |
| `model_routes.py`（官方仅直连契约） | b9 / b10 | 串行（b10 等 b9） |
| `vendor/checksums.txt` | b24 / b25 | 分别验证各自改动，串行刷新并核验合并后的清单 |

## 链接

- INTAKE：`INTAKE.md`
- SPEC：`SPEC.md`（阶段 2 产出）
- decisions：`decisions.md`
- HANDTEST：[已定稿清单](HANDTEST.md)及[未定稿补充项](HANDTEST-supplement.md)
- DELIVERY：（阶段 6 产出）

## 第 13 批范围（preview.4 反馈，D-28 已开批）

| 项目 | 本批范围 | 依据 |
|---|---|---|
| U-19 | 修复卡片布局、启停提示与官方重新登录交互，按两种模式验收 24 组 | D-26、D-27 |
| U-20 | Docker 挂载变更后提示并重建，失败保留原容器且停机 | D-25 |
| U-21 | 清理可确认的默认 GitHub MCP 残留，覆盖当前配置和代理恢复副本，保护自定义项 | D-24 |
| U-22 | Claude、Codex 采用原生后台路由，移除自研派发及聚合 UI，迁移旧聚合配置和空名单 | D-27 |

[裁定记录](decisions.md) · [诊断与验收](preview4.md)。U-20、U-21 各有主开发明确的单项澄清技能豁免，不补记为已调用。D-34 评审已覆盖 b37、b38，安装版仍须单独验收。原生聚合及桌面版核心替换不在本批范围。在 `bf88ea3d` 复验确认 Codex 版本仍有差异。D-35 实施期间保留 0.177.3。D-36 确认发布准备阶段更新到 0.177.4，见[发布依赖检查](BLOCKED.md)。

[第 13 批工单图（D-31）](batch-13-tickets.md)

截至 `bf88ea3d`，集成分支已合入工单 01（`a9fd44d1`）、02（`6dd4f2b1`）、03（`f7beb25d`）、04（`bf88ea3d`）、06（`7df29472`）。该提交的 [Workbench CI](https://github.com/Wifabric/AISC/actions/runs/49064647964) 通过。安装版验收仍待工单 08 完成。

随后已合入工单 05（`e7c7e7ee`）、07（`dcec4a9a`）和 08 的复测工具（`a46130b0`）。[该提交的 Workbench CI](https://github.com/Wifabric/AISC/actions/runs/49068543141) 通过。评审修复 `08999387` 已合入 `36f452b5`，见 [PR #142](https://github.com/Wifabric/AISC/pull/142) 和[第 13 批交接](owners/implementation/HANDOFF.md)。
