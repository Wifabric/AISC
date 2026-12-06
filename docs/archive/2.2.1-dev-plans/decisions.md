# 开题裁定

## 已确认

**D-1 · 方案 D**　2026-12-01 用户确认三条同版、分两批验收。第一批覆盖 #51 和 #52 全部反馈，包括上下文窗口和自动压缩阈值；第二批覆盖需求 #11 的直连、路由与默认聚合，包括跨供应商选模型与故障回退。版本号、交付日期和具体切换行为另行确定。

**D-2 · 手动切换对已打开的对话生效（原 U-4）**　用户手动将默认供应商从 A 切为 B 后，保留原对话和标签。用户在原对话发送的下一条消息使用 B。验收时在同一个对话中先经 A 完成一轮，切换后继续发送一条消息，核对实际处理它的供应商为 B。

**D-3 · 聚合模式下开始回复前的故障回退（原 U-5）**

| 验收场景 | 预期行为 |
|---|---|
| 用户选择模型 M，当前供应商在开始回复前不可用；另一家已启用的供应商可提供 M。 | 自动切到可用的供应商，用 M 回答原消息。 |
| 已启用且可用的供应商只提供其他模型。 | 列出可选模型，等待用户选择；选择前不向其他模型发送原消息。 |

**D-4 · 需求 #11 同时覆盖 Codex 和 Claude Code（原 U-6）**　两种终端都支持直连、路由和默认聚合。以下六项分别记录实测结果；当前均未执行。

| 实测场景 | Codex | Claude Code |
|---|---|---|
| 在原对话手动从 A 切到 B，下一条消息实际由 B 回答 | NOT RUN | NOT RUN |
| 聚合模式下开始回复前 A 不可用，另一家已启用供应商使用同一模型回答原消息 | NOT RUN | NOT RUN |
| 聚合模式下只剩其他模型，显示选项，等用户选择后再发送 | NOT RUN | NOT RUN |

反馈 #51、#52 的官方账号与模型编辑范围仍限 Codex。

**D-5 · 路由模式按模型使用首选供应商（原 U-7）**　用户在设置里为模型指定或修改首选供应商。Codex 和 Claude Code 的终端里只需选择模型。验收示例：A、B 均提供 M，首选 A 时选 M 由 A 处理；在设置里把 M 的首选改成 B 后，原对话下一条使用 M 的消息由 B 处理。

**D-6 · 路由模式临时改用其他供应商须先确认（原 U-8）**　首选 B 在开始回复前不可用、另一家已启用供应商 A 也提供所选模型时，提示用户是否仅本次改用 A。确认后才把本次请求发给 A；取消时不向 A 发送。两种情况下，设置里的首选仍为 B。此规则适用于 Codex 和 Claude Code。

**D-7 · 周五交接点为 preview 验收完成（原 U-2）**　完成本版候选的真实安装与升级、两批功能实测和必要复测，用户对具体 preview 版本确认无问题，停在进入 final 之前。周五开会决定是否进入正式发布。使用 version-cycle 时发现的问题先记在 AISC 计划材料。

**D-8 · 直连可选任意一家已启用供应商**　Codex 和 Claude Code 的直连模式均允许选择官方或第三方供应商。当前选择固定为 B 时，请求只交给 B；B 不可用时显示失败，由用户决定是否手动切换，其他供应商不会自动收到该请求。手动切换后按 D-2 从原对话的下一条消息生效。

**D-9 · 实施工单图**　2026-12-02 用户确认五张工单。1、3 可独立调查，2 以 1 的官方模型清单对照为前置，4、5 以 3 的真实请求路径为前置。

**D-10 · 升级前绑定官方的旧 Codex 对话**　用户选择“一键另开”。从这类旧对话切往第三方时，保留原对话，显示目标供应商，让用户选择带入的上下文。确认后创建新 ID，只带入选中的内容。取消时保留原状。此项仅适用于原生 CLI 拒绝跨供应商恢复的旧官方对话。

**D-11 · 聚合和官方订阅账号**　Codex 和 Claude Code 的默认聚合仅使用已启用的第三方 API 供应商。ChatGPT 和 Claude 订阅登录的官方账号通过手动直连使用。即使官方账号提供相同模型，第三方故障也只在符合条件的第三方之间接替；只有其他模型时按 D-3 等待用户选择。

**开发环境复核（原 U-3）**　2026-12-02 已通过配置检查。实施使用独立工作树，Linux 容器运行 Python 测试，Windows 验证原生工作台和安装包。两端基线的实测结果及 Windows 失败项目见[检查记录](BLOCKED.md)。各工单及集成分支还需针对实际改动重新运行门禁。

## 阶段 4 手测裁定（2026-12-04）

**D-12 · 手测问题分流**　2026-12-04 主开发对 preview.3 手测的 5 个问题裁定去向：

| # | 问题 | 判定 | 去向 |
|---|---|---|---|
| 1 | 远程 SSH 下供应商/连接模式报 `'cc-switch' cannot run over serve` | 小修（serve 闸门缺 allowlist 项/远端调错 argv） | 当期修复 → preview.4 |
| 2 | 同路径 `E:\projects` 两机工作区碰撞，远端容器被停 | 大问题（工作区身份仅凭路径风格，无 host） | 下一版 U-N |
| 3 | 供应商「固定直连」改为「启用」，三模式与供应商信息分离、UI 重设计 | 大问题，主开发裁定阻断当期 | 当期重做（扩 2.2.1 范围） |
| 4 | 文件侧边栏纯字母排序，未先按类型分组 | 小修（展示层） | 当期修复 → preview.4 |
| 5 | 选文件/文件夹弹窗行为不统一（本地资源管理器 vs 远端工作区页） | 需裁定统一行为 | 下一版 U-N |

**D-13 · #3 供应商 UI 重设计改写共享契约**　「供应商启用/禁用」作为供应商配置；直连/路由/聚合改为基于已启用供应商的三种选择/组合模式，与供应商信息填写分离。此裁定改写 D-2/D-5/D-8 的语义（取消「固定直连」按钮，供应商卡片改为「启用」）。实施前须重走开题/计划 seam 更新 SPEC 与工单图。

## 手测转期（下一版）

- **U-9 · 工作区身份区分 host**（#2）　同一路径在不同机器上应视为不同工作区；当前仅凭路径风格（盘符=本地 / POSIX=远端）定机器，导致同路径两机碰撞、远端容器被停。去向：下一版开题，为工作区身份引入 host/machine 维度。
- **U-10 · 文件/文件夹选择弹窗统一**（#5）　本机复用 Windows 资源管理器，远端统一弹工作区选择页，行为不一致。去向：下一版开题，先裁定统一到哪种行为。

**D-14 · #3 供应商 UI 重设计开题裁定（D-13 的落定）**　2026-12-04 主开发经 grill 确认 供应商 UI 重设计语义：

- **供应商 实例化**：供应商 = 配置实例（品牌 + 一套凭据 + 可编辑名）；同一品牌可多实例（不同 API key 或不同官方订阅账号）；官方订阅由 cc-switch 托管凭据，与第三方 API key 同权，进直连/路由/聚合三种模式（D-11 反转）。
- **「启用」随模式**：直连 = 设唯一「当前」（单选互斥、持久）；路由 = 进路由候选池（多选）；聚合 = 进聚合候选池（多选）；三模式启用状态独立，切模式互不删除。
- **模式选择器**：直连/路由/聚合 提为一级分段控件（每引擎一个全局单选）；「固定直连」按钮取消，改为「启用」。
- **路由首选/备份精确到 供应商 实例**，不是品牌。
- 改写 D-2/D-5/D-8/D-11。规格见 [SPEC-provider-ui.md](SPEC-provider-ui.md)。

## 修复批次转期（下一版）

- **U-11 · cc-switch 官方订阅凭据托管**（#3/R7 残留）　R7 已把官方订阅在 UI 与聚合候选层与第三方同权（D-11 反转），但真实请求派发到官方端点仍需 cc-switch 托管账号凭据。去向：下一版开题，接通 cc-switch 官方订阅托管（凭据存储 + 派发）。
- **U-12 · 远端 pooled serve 版本/mtime 驱逐**（#1/R1 残留）　远端 Workbench 的 pooled serve 无 mtime/版本驱逐，换盘上 CLI 不会换已在跑的进程，需人工重启。去向：**已拉进当期（D-20）→ preview.7**。实现改在 serve.py 侧自重启（mtime 探测 + os.execvp；客户端 reader 已把 mid-session re-banner 当 noise），本容器可验证；原「Rust 面」方案因容器无 cargo 降级为 Python 侧。

## 预览发布（2026-12-05）

**D-15 · preview.4 版本号裁定**　修复批次（#1/#4/#3 + code-review 当期修）完成后发布 preview.4：Workbench 版本 `2.2.1-preview.3 → 2.2.1-preview.4`（`workbench/src-tauri/tauri.conf.json`）；CLI 线不动（`0.3.2`，独立定版）。注：2.2.1 的 preview.1/2/3 为本地构建、未 bump 版本事实源、未打 tag，本 preview.4 是首个 2.2.1 git tag。

## preview.4 实测裁定（2026-12-05）

**D-16 · preview.4 实测问题分流**　主开发安装 preview.4 实测，三条结果（见 [HANDTEST](HANDTEST.md)「preview.4 实测结果」）：

| # | 问题 | 判定 | 去向 |
|---|---|---|---|
| 1 | 更新后重建镜像 `aisc-handtest:2.2.1-preview.2-c0799f96`，构建完成但「启动」仍灰，阻断手测 | 小修（预检/image 刷新） | 当期诊断修复 → preview.5 |
| 2 | 远程 SSH 右键「在文件管理器中打开」与悬停文件夹弹窗 ≠ 主页选择工作区 UI | 大问题，裁定当期调 | 当期调整（统一 UI）→ preview.5 |
| 3 | 供应商/连接模式 UI 视觉不理想 | 大问题，裁定当期调视觉 | 当期再调视觉（shadcn）→ preview.5 |

#1/#2/#3 均进 preview.5 修复批次。#3 的 shadcn 视觉重做与 #2 的文件/文件夹选择 UI 统一范围待定后实施，功能项 P10/P12/P13/P14/P15 随重做一并验收。

## preview.5 修复批次流程裁定（2026-12-05）

**D-17 · preview.5 修复批次流程**　本批次含 #1/#2/#3 三票，主开发裁定拆两路（seams.md「批次启动流程选择」）：

| 票 | 内容 | 流程 | 跳过的 seam | 保留的 seam |
|---|---|---|---|---|
| R8 = #1 | 灰按钮自动重建 | 自定义（小修） | grill/to-spec/to-tickets | 实施 + code-review + HANDTEST |
| R9 = #2 | 文件管理器选择 UI 统一 | 自定义（小修） | grill/to-spec/to-tickets | 实施 + code-review + HANDTEST |
| R10 = #3 | shadcn 视觉重做 | Matt | 无 | grill → to-spec → to-tickets → implement-spec |

判据：#1 为 KI-4 挂账的 bug 修复，不改共享契约/不加范围/不引依赖；#2 为 UI 一致性、不改契约/不引依赖；#3 引新依赖(shadcn) + 改共享契约(#3 SPEC UI 层) + 加范围，非小修。SPEC 对 #1/#2 降级为「Preview.5 修复简记」（见 SPEC.md）。


## preview.5 #3 视觉 SPEC 裁定补记（2026-12-05）

**D-18 · R10 视觉 SPEC 的语义层简化与 D-17 澄清**　原型阶段（`SPEC-provider-ui-visual.md`）与主开发逐条确认，补记如下：

1. **路由/聚合 UI 层简化**：per-model 首选/备份（D-5/D-14「路由首选精确到供应商实例」）降级为**全局有序回退链**——候选回退优先级直接由卡片拖拽顺序表达，去掉独立「模型路由」编辑器与「聚合候选」池面板。这是对 `SPEC-provider-ui.md` UI 层的一处简化（原 story 15/16 被改写）；直连语义不变（唯一当前、无备份，沿用 D-8）。
2. **D-17 表述澄清**：D-17 判据写「#3 引新依赖(shadcn)」，但 grill 已裁定 **B 模式**（不引 Tailwind/shadcn/reka-ui，用现有语义 token 实现）。以 B 模式为准。

随 R10 实施顺带改正 `GLOSSARY.md`「供应商」定义（→「配置实例：品牌 + 凭据 + 可编辑名，官方订阅与第三方同权」，见 D-14）。

**U-13 · R10-2「卡片顺序=回退链」后端不支持（待裁定）**　实施调查确认 adapter 无法持久全局顺序：routing op 无 reorder、DB `sort_index` 可读不可写、`aggregate_providers` 强制 current 排第一、`mode=routing` 硬性要求 per-model rules 非空。D-18 的 UI 层简化无法纯前端落地，R10-2 标 blocked（详见 [BLOCKED.md](BLOCKED.md)）。二选一：**(A)** 补后端 reorder op + 全局链语义（#3 扩到后端；本容器无 Docker，无法验证容器内 adapter）；**(B)** 撤回 D-18 简化、保留 per-model 路由并 shadcn 化（#3 回到纯前端视觉，推荐）。**已裁定：A，见 D-19。**

**D-19 · R10-2 补后端 reorder op + 全局有序回退链（U-13 裁定 A）**　主开发裁定保留 D-18 的「卡片顺序=回退链」，补后端支持（不撤回简化）。#3/R10 从纯前端视觉升级为**前端 + 后端语义变更**。后端改动：`container/lib/model_routes.py` 增 `action:"reorder"`（routes DB 新建 `provider_order` 表，隔离于 `sort_index`，避免扰动 preset 排序）、`aggregate_providers` 与 routing `candidates` 改按全局有序链、`mode=routing` 放宽 rules 非空；aggregate 全链自动回退；routing 仍 2 级（preferred→alternate + 询问确认，D-8）；补 `tests/test_model_routes.py`。本容器无 Docker，容器内 adapter 运行时验证转真机 HANDTEST。

## preview.6 实测裁定（2026-12-06）

**D-20 · preview.6 实测三条反馈全小修当期（U-12 拉进当期）**　主开发安装 preview.6 实测，三条反馈（见 [HANDTEST](HANDTEST.md)「preview.6 实测结果」），grill 裁定三条全小修当期、U-12 拉进当期，走自定义小修（跳过 grill/to-spec/to-tickets，保留 实施 + code-review + HANDTEST）：

| # | 问题 | 根因 | 去向 |
|---|---|---|---|
| 1 | 侧边栏供应商报错 `'cc-switch' cannot run over serve (interactive, streaming or self-referential)` | U-12：远端 pooled serve 无版本/mtime 驱逐，换盘上 CLI 旧进程仍存活（旧白名单缺 routing/new-thread） | 当期修（serve.py 自重启）→ preview.7 |
| 2 | 工作记录刷新闪「加载中」动画 | 刷新走 `load()` 置 `loading`，空态闪加载中 | 当期修（刷新静默）→ preview.7 |
| 3 | 路由/聚合没把排序1当优先供应商 | `control()` mode 动作用 catalog（sort_index）序选 dispatchable，且 active 时跳过重指，旧 is_current 残留 | 当期修（按 provider_order + 总是 op_switch）→ preview.7 |

> #3 是 D-19「卡片顺序=回退链」的真机首测缺陷：shim 逐请求链正确（provider_order），但「活动供应商」（cc-switch is_current / 代理兜底）选择键错。真机 adapter 派发是 r10.evidence 的 NOT RUN 项，本容器无 Docker。

## preview.7 实测裁定与 final 发布（2026-12-06）

**D-21 · preview.7 实测全绿，交付确认通过，进入正式发布**　主开发安装 preview.7 实测，D-20 三条修复字段级核对（P22/P23/P24）与全部手测项（P1–P24）均 PASS、无新问题（见 [HANDTEST](HANDTEST.md)「preview.7 实测结果」）。交付确认通过，转入阶段 5 正式发布：Workbench 版本 `2.2.1-preview.7 → 2.2.1`（`workbench/src-tauri/tauri.conf.json`）；CLI 线不动（`0.3.2`，独立定版）。

## 已知缺口（挂账/KI-N）索引（2026-12-05）

代码注释用「挂账/KI-N」标记的已知缺口与设计折衷，集中在此供诊断命中（避免重走代码链路）。新增「挂账/KI-N」标记时同步补一行。

| 标记 | 位置 | 含义 | 状态 |
|---|---|---|---|
| KI-4 容器随镜像同步更新 | `src/aisc/application/runtime.py` 等 | 重建镜像后旧容器 image_id 变更→冲突，需删旧建新 | 已解决（R8 自动重建） |
| KI-6 Docker 路径回退 | `src/aisc/adapters/docker_.py` | 每用户「Install for me」布局不在 PATH，直接终端 CLI 看不到运行中引擎 | 已解决（补回退路径） |
| KI-7① `--mode` 默认 None | `src/aisc/cli/main.py` | argparse 真值默认会覆盖 stdin 的 `mode:"custom"` | 已解决（默认 None） |
| 挂账① transport split | `src/aisc/application/network_subscription.py` | Rust(reqwest) 下载器把 body+userinfo 交 Python 持久化 | 设计折衷，保留 |
| 挂账② node-name 回退 | `src/aisc/application/network_subscription.py` | 无 userinfo header 的机场把套餐事实伪装成假节点，需扫描原文回退 | 回退方案，保留 |
