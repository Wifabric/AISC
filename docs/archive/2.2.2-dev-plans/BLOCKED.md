# 交付待验项与第 7 批复核差异 · 2026-12-14

## 第 15 批 · preview.7 安装版验收

[结果与范围](preview7.md) · [U-28](decisions.md#U-28) 官方刷新首次确认失败 · [U-29](decisions.md#U-29) 终端恢复滚动断言失败。主开发已签收，按 [D-56](decisions.md#D-56) 将 U-28 转下一版。按 [D-57](decisions.md#D-57) 保留以下补验项。

- 在干净 Windows 上用同一摘要的安装器完成本机首装。CI 首装结果单列。
- 在隔离桌面验证系统剪贴板，并在 DOM 和 WebGL 下复验持续输出、回底和恢复。保留两份首次失败报告，另存复验结果。
- 跟进 [U-25](decisions.md#U-25) 的独立 Docker 安装失败恢复及原工作区实操，补验面板双语、分屏、后台、已退出标签、第二工作区连续请求和回滚核验失败场景。故障注入仅限隔离环境。

[D-58](decisions.md#D-58) 和 [D-59](decisions.md#D-59) 分别豁免本次首装 NOT RUN 与恢复 FAIL。保留原始状态，不阻断本轮收尾，不适用于正式版或后续预览。

第 8 批已解决下表 T3、T5 的可复现代码问题，见[集成验证](README.md)。原现场根因仍未知。最新状态见文末第 10–11 批。下表记录第 7 批复核时的基线。

| 检查 | 记录与现场 | 解除条件 |
|---|---|---|
| 基线 | `git rev-parse develop 'v2.2.2-preview.2^{commit}'` 均为 `44a94866`。集成 HEAD 为 `fdba1ec5`。本地不存在后续预览标签。 | 复测和审查以集成内容为准，勿用 develop 上的独立实验覆盖。 |
| T3 | b22 的空串清除测试通过。空模型列表仍在排序中被跳过。b23 仅提供自定义命令，旧实验补丁在原生选择器显示来源，两者均不满足第 8 批裁定。 | U-13 已纳入，U-15 已明确留空按默认参与排序，按 b24 验证聚合模式原生选模、无来源及旧入口移除。 |
| T5 | b21 的 MCP 生成测试通过。自更新目录可独立复现 Node 包解析失败，原容器已不存在。 | U-14 已纳入，已选自动回退，U-16 已确认，分别验证出厂与自更新入口。历史原因保持 UNKNOWN。 |
| 环境 | Git Bash 执行 version-cycle 的 `scripts/check-configured.sh .` 返回 1，地图、环境、发布凭据检测均未通过。各项见下。 | 在交付环境复核配置并跑项目门禁，保存实际输出。 |
| 交付 | 集成点仅复跑 3 个测试模块。完整门禁、安装升级及真实供应商复测未在本次核验中执行。 | 规格与工单图均已确认，集成门禁已执行。交付待预览产物和字段级证据。 |

## 配置检查的适用范围

- `check-boundaries.sh .` 通过。`check-map.sh .` 报 2 条路径未解析，分别是独立工作树的 `.venv/bin/python` 与 `workbench/node_modules`。测试容器只读挂载主仓虚拟环境，不代表本工作树两项已配齐。
- `check-env.sh .` 报 Python、pytest、vitest、vue-tsc 及 Docker。脚本读取 PROJECT_MAP 的旧容器 `NOT RUN` 标记判 Docker 缺失。本机 `docker --version` 及 `docker info --format "{{.ServerVersion}}"` 实测均为 29.10.1，隔离测试实际运行成功。两个环境的证据分开记。
- 发布凭据探测未通过。无令牌 HTTPS 地址无法证明外部凭据助手的授权状态，本次未读取凭据或尝试发布，发布权限 UNKNOWN。

[第 8 批裁定与技术问题](decisions.md) · [复核命令及结果](owners/preview2-recheck.md) · [复测草案](HANDTEST-supplement.md)

## 第 9 批 · 2026-12-13

b26 已在本地集成。开发镜像没有 Cargo，发布前在有完整工具链的环境跑 Rust 测试，或用同一干净候选提交成功的 Workbench CI 运行补证。当前无远端 CI 结果。安装包、真实供应商和 Workbench 界面复测仍为 NOT RUN。见[批次证据](owners/b26.evidence.md)。

## 第 10–11 批 · 2026-12-13

[Windows Rust 验证](owners/b27.evidence.md)、[本地构建及覆盖升级](owners/b28.evidence.md)已有结果。尚缺真实供应商请求、原生模型选择、Workbench 标签页故障注入及旧会话复测。详见[手测补充](HANDTEST-supplement.md)。未做外部发布。

## 2026-12-13 · 本地 preview.3 复测未通过

- 阶段 4 要求基线合入和绿色 CI。集成点 851ec9b9，`git rev-list --count develop..HEAD` 为 26，`git ls-remote origin refs/heads/develop` 指向 44a94866。远端 `git ls-remote --tags origin 'v2.2.2-preview.*'` 仅见 .1 和 .2。b28 的 .3 是本地包，不能据此签收。候选 CI 结论 UNKNOWN。
- T5-A FAIL，见[实测补充](HANDTEST-supplement.md)。供应商验收未通过交付门，见[第 12 批规格](SPEC.md)。U-17、U-18 见 [decisions](decisions.md)。
- 范围、两轮技术裁定、四个验收入口及 CI 安排已确认。第 12 批规格正文已确认并发布至 [GitHub #123](https://github.com/Wifabric/AISC/issues/123)。8 张子工单及依赖关系已确认并发布。剩余条件为完成修复和门禁、合入 develop 并核验同提交 CI，再由主开发发布递增的 CI 预览包，核对安装包与哈希，完成新装及升级复测。

## 2026-12-13 · 第 12 批集成后仍缺交付证据

- 从 `851ec9b9` 开始的 8 张工单已合入集成分支。[PR #132](https://github.com/Wifabric/AISC/pull/132) 的早期提交 `6ab71cb1` 通过 Windows 发布门禁和 [PR CI](https://github.com/Wifabric/AISC/actions/runs/49021613413)。这两项结果仅对应该提交。
- 代码更新至 `854b5d52`，已修复两轮评审发现的 3 项规范问题和 5 项规格问题。见[修复证据](owners/b12-review.evidence.md)与[交接](owners/implementation/HANDOFF.md)。Docker 联测使用 mockIPC，未覆盖原生 WebView 和 Rust 命令桥。
- 本地 preview.3 的 T5-A 仍为 FAIL。`854b5d52` 已通过 [Workbench CI](https://github.com/Wifabric/AISC/actions/runs/49023394732) 和 Windows 发布门禁。待核验交接文档提交的 PR CI、合入 develop 并核实同提交 CI。主开发发布递增预览标签后，核对 CI 安装包及哈希，分别新装和覆盖升级，按[手测补充](HANDTEST-supplement.md)复测 T5-A 与 T3。交付确认仍未通过。

## 2026-12-13 · preview.4 交付确认

PR #132 已合入 develop，三条 CI、标签构建、哈希核对、覆盖升级通过。[真机复测](preview4.md)已覆盖桌面回退提示及六向守卫。供应商卡片显示 FAIL，完整双机、新装、个人账号等场景未签收。按 D-23 计 .1、.2、.4 三次 CI 预览，U-19 已按 D-26 纳入本期并阻断交付，待复验。D-23 未规定次数上限。

- U-20 · D-22 同一容器 stop/restart 仍保留已关的 Docker socket。新建后不挂载，见 [T4 对照](preview4.md)。D-25 已纳入本期，阻断交付，待安装版复验。
- U-21 · [旧工作区 GitHub MCP 残留](preview4.md#u-21)导致 Codex 标签和 Bash 启动失败。仅清理当前配置后冷启动复发。D-24 已纳入本期，安装版仍为 FAIL，待修复与复验。
- U-22 · [原生路由与旧聚合配置迁移](preview4.md#u-22)已按 D-27 纳入本期。允许同项目 CLI 升级。Q9 已裁定本期移除聚合入口及相关 UI，聚合功能转期。路由按 Q8 采用原生队列，原聚合引擎自动迁移至路由，沿用聚合已启用名单及排序，空名单保持为空并提示手动启用供应商。第 13 批已按 D-28 开批，已选 Matt，规格与工单图已确认（D-30、D-31）。后续 preview.5 独立授权见 D-36。

第 13 批已选 Matt（D-29）。0.8.0 开工检查预检 check-batch.sh --ready docs/plans/2.2.2-dev-plans/evidence/batch-13.txt b13 preview.4 返回 STOP 需要 grill-with-docs，当前为 waiver。U-20、U-21 按 D-25、D-24 记录豁免，旧脚本不识别。0.9.0 复检已识别 waiver，停在 U-20 裁定证据检查。主开发确认两项原因后，已在[裁定记录](decisions.md) D-32 分项补登记并核对原话。2026-12-13 用 0.9.0 再次执行上述命令，返回「OK 开工前记录结构齐全，仍须核实主开发原始答复」。本批开工阻断解除，安装版复验待完成。

## 2026-12-13 · 第 13 批发布依赖检查

在 `bf88ea3d` 复跑 `bash scripts/check-release-deps.sh`，返回 1（`RELEASE DEPS: DRIFT`）。唯一版本差异为 Codex 固定 0.177.3、上游 0.177.4。离线包与校验和一致。部分镜像探活失败，另有三个镜像及直连返回 HTTP 200。

按 [D-35](decisions.md) 保持 0.177.3，先完成 8 张工单。发布准备阶段的版本已由 D-36 裁定，更新后须复跑发布依赖检查。保留上述 FAIL 记录。

## 第 13 批交接 · 集成代码 `36f452b5`

- **集成与发布**　[评审修复和本地验证](owners/implementation/HANDOFF.md)已完成。[Workbench CI 通过记录](https://github.com/Wifabric/AISC/actions/runs/49068543141)仅对应 `a46130b0`。后续 [PR #142](https://github.com/Wifabric/AISC/pull/142) 的验证与发布条件见下方 D-36。
- **安装版交付**　未取得新安装器，未执行安装或覆盖升级。[工单 08](owners/b47.evidence.md) 的供应商面板、Docker 生命周期、旧工作区 Codex 启动及双引擎路由均为 NOT RUN。官方登录只在隔离环境用合成数据验证。保留 preview.4 的失败记录，待取得对应 CI 产物后逐项复测。

## 2026-12-13 · D-36 已授权 preview.5，待验证

1. 依赖更新前的 `39d0d3f5` 已通过 [PR CI](https://github.com/Wifabric/AISC/actions/runs/49070611337)。按 [D-36](decisions.md) 将 Codex 更新至 0.177.4，复核依赖与更新后的 PR，验证通过后合入 develop。
2. 同一干净 develop 提交须通过 Workbench、CLI、Linux/macOS 三条 push CI 和发布门禁。预览入口引用 `docs/plans/2.2.2-dev-plans/decisions.md#D-36` 作为第四次 CI 预览的授权依据，核对远端编号后再触发 `v2.2.2-preview.5`。
3. 尚未构建或安装 preview.5。核对 CI 安装包和 SHA-256 后执行[工单 08](owners/b47.evidence.md) 的安装版真机验收。四项结果仍为 NOT RUN。

## 2026-12-13 · preview.5 已安装，验收未通过

D-36 的合并、依赖、CI 和发布门禁已完成。按 [D-37](decisions.md#D-37) 覆盖安装后，旧包残留导致校验失败，移出旧包后自动化通过。桌面 Codex 标签及 Bash 中启动 Codex 均未显示交互页。见 [U-23、U-24 与未覆盖项](preview5.md)。#141 保持待验，等待主开发裁定。

## 第 14 批 · preview.6 安装版验收

[U-25](decisions.md#U-25) · [首测、证据与缺项](preview6.md)。运行 python scripts/acceptance/status.py docs/plans/2.2.2-dev-plans 检查汇总。真实覆盖、14 项自动化和十组桌面通过。干净 Windows 首装手测、独立引擎故障恢复交互、系统剪贴板及人工签收仍缺证。保持 BLOCKED，未开下一批。
