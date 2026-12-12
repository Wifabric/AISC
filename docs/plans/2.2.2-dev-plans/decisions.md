# 开题裁定

核对日期 2026-12-06。目标版本 Workbench 2.2.2（CLI 0.3.2 独立定版）。主开发：wangyuncepu。

## 已确认

**D-1 · 版本号 2.2.2**　Workbench 下一版定为 2.2.2（PATCH）。CLI 独立定版，当前 `src/aisc/VERSION` = 0.3.2。版本事实源（`workbench/src-tauri/tauri.conf.json`、`src/aisc/VERSION`）由主开发独占。

**D-2 · U-9 工作区身份区分 host → 纳入**　同一路径在不同机器上应视为不同工作区；当前仅凭路径风格（盘符=本地 / POSIX=远端）定机器，导致同路径两机碰撞、远端容器被停。影响面：工作区身份模型（Python / Rust 镜像）+ 碰撞检测逻辑。验收要点：两台机器配置相同路径时识别为不同工作区，互不碰撞、不误停远端容器；为工作区身份引入 host/machine 维度。需真机两机 HANDTEST。

**D-3 · U-10 文件/文件夹选择弹窗 → 纳入（本机原生 + 远端重做）**　不做完全统一；本机保留 Windows 资源管理器，远端工作区选择页单独重做。影响面：远端「选择文件/文件夹」选择页组件。验收要点：远端走重做后的工作区选择页，本机行为不变。

**D-4 · U-11 cc-switch 官方订阅凭据托管 → 纳入**　官方订阅在 UI/聚合候选层已与第三方同权（2.2.1 D-11 反转），真实请求派发到官方端点仍需 cc-switch 托管账号凭据。影响面：cc-switch 适配（凭据存储 + 派发）。验收要点：官方订阅凭据由 cc-switch 托管存储，直连模式下真实请求能派发到官方端点（官方仅直连、不参与路由/聚合，见 D-20 子项 6）；含真机派发 HANDTEST（容器无 Docker）。

**D-5 · V-1 连接模式/供应商 UI 视觉 shadcn 化 → 纳入**　2.2.1 已做 #3 语义重做，视觉层未重做。影响面：供应商/连接模式 UI 组件（纯前端视觉）。验收要点：视觉达标（截图对比），直连/路由/聚合三模式与「供应商实例」语义不变。

**D-6 · W-1 离线依赖刷新一条脚本 → 纳入**　五步手工刷新收敛成一条脚本。影响面：`scripts/check-release-deps.sh` 或新增 `scripts/refresh-offline-deps.sh`。验收要点：一条命令完成 bump+stage+manifest+refresh，复跑 `check-release-deps.sh` 绿。

**D-7 · W-2 adapter 派发真机 HANDTEST 判据 → 纳入（文档）**　影响面：`AGENTS.md` 或 `GLOSSARY.md`。验收要点：写入「容器无 Docker → adapter 派发 NOT RUN → 真机 HANDTEST 兜底」判据；路由/聚合「活动供应商选择/派发」类改动验收含真机字段级 HANDTEST 项。

**D-8 · W-3 发布后验证主开发执行 → 纳入（文档）**　影响面：`AGENTS.md`「发布」节。验收要点：写明「发布后验证由主开发在 Windows 执行、或明确裁定跳过」。

**D-9 · W-4 git/gh 凭据恢复入口 → 纳入（家目录仓）**　影响面：家目录仓 `contracts/skills/home-repo/scripts/check-git-auth.sh` 增 `--fix`；AISC 侧「发布前纳入 checklist」。

**D-10 · PROJECT_MAP §3 拆两张表**　Linux 容器测试环境（本容器核验，Docker 必装 NOT RUN）+ Windows 发布环境（UNVERIFIED）。本容器 `check-env` 只报 Docker 硬前置 BLOCKED；Docker 相关批次在真机验证。

## 较早待办去向

| 待办 | 去向 |
|---|---|
| handtest 镜像启动灰（环境/流程，非产品反馈） | 诊断环境/流程，不纳入产品需求 |
| Windows 升级验收脚本进程退出竞态 | 转期（脚本层小修，视资源） |
| 偶发卡死（用户暂缓、未复现） | 继续收集复现，不声明已解决 |
| CLI 0.2.0 补发正式 PyPI | 主开发单独决定，与 Workbench 主线分开 |
| leader 对整版交付清单的确认 | 等结论，不阻塞 |
| 真实 PR 多人交接 + 通用元 Skill | 待真实贡献者 PR 证据再议 |

## 新反馈追加裁定（2026-12-06 拉取反馈站后）

主开发裁定：以下 11 条反馈站新反馈全部纳入 2.2.2。来源均为反馈站 `Wifabric/aisc-issues-feedback`。

**D-11 · #12 需求：技能/MCP/插件「检查更新」旁加「打开文件夹」按钮 → 纳入**　按钮打开 **cc-switch 管理文件夹**（Claude/Codex 技能/MCP/插件的唯一事实源）；增删改后单向同步到 Claude/Codex——新增默认两侧启用、删除（用户删源文件后）从 Claude/Codex 移除、修改同步两侧。影响面：扩展市场 UI + cc-switch 管理文件夹同步。验收要点：按钮打开 cc-switch 管理文件夹；文件夹增删改后自动同步到 Claude/Codex（新增默认两侧启用，删除只移除 Claude/Codex 条目、不碰磁盘源文件）。

**D-12 · #23 标签偶发卡住 → 纳入**　界面卡住（codex 显示 working）但后台实际已运行完。影响面：终端渲染/探针 + 会话状态同步 + 运行诊断日志。验收要点：修「标签界面显示状态 ↔ 后台运行状态不一致」；运行诊断日志记录标签/后台运行状态，供「偶发卡住」复现收集（偶发卡住本期不盲目修）。

**D-13 · #53 工作记录预览显示出错 → 纳入**　斜杠命令被翻译、Argument 与原始 prompt 归类错误。影响面：工作记录预览渲染。验收要点：预览保持斜杠命令原样；原始 prompt 归入「思考与执行中」。

**D-14 · #54 工作预览侧边栏刷新闪烁 → 纳入**　刷新显示「加载中」+动画，隔几秒闪烁。影响面：工作预览侧边栏刷新逻辑。验收要点：后台刷新，不显示加载动画；新会话仍实时进入工作目录。

**D-15 · #55 工作记录侧边栏默认展开全部 → 纳入**　影响面：工作记录侧边栏折叠状态持久化。验收要点：保留上次展开/折叠状态，点开不默认全展开。

**D-16 · #56 安装包更新需连同内嵌软件一起更新 → 纳入**　影响面：安装器 + 内嵌软件版本管理（`versions.env` 全部可更新第三方工具 + zsh；zsh 需补 pin 进 `versions.env`）。验收要点：安装包更新时把内嵌工具 bump 到构建时最新稳定版并联动刷新；zsh 一并纳入版本联动。

**D-17 · #57 扩展市场基础模块无法卸载 → 纳入**　影响面：扩展市场内置模块可卸载 + 模块内内置成员可移除。验收要点：科研基础/开发基础模块可删除，内置成员可移除。

**D-18 · #58 自迭代空间注入技能显示「本地/未记录仓库」有误 → 纳入**　影响面：扩展侧边栏来源标注。验收要点：home-repo 注入的 skill/MCP/插件显示为「本地/<技能名>」。

**D-19 · #59 codex 启动报错（blocker）→ 纳入**　`mcp_servers.github` 报 `url is not supported for stdio`。影响面：codex 启动配置 + MCP github server 的 url/stdio 配置。验收要点：codex 启动不再报此错；`mcp_servers.github` 配置正确。

**D-20 · #60 侧边栏-供应商功能错误（blocker，8 子项）→ 纳入**　影响面：供应商侧边栏 + cc-switch 切换 + 三模式配置独立 + 路由/聚合派发。验收要点（逐条）：
1. 切换供应商/cc-switch 模式时，若有打开的标签须提示关闭（2.2.1 升级后丢失，恢复）；
2. 直连/路由/聚合均视作 cc-switch 模式切换；
3. 直连/路由/聚合下启动/关闭某供应商（添加不算）也属切换供应商动作；
4. 供应商侧边栏「添加供应商」旁刷新按钮可删；顺时针按钮负责刷新「侧边栏-供应商」卡；
5. 三模式供应商信息一致一起管理，但配置独立（直连选定 vs 聚合/路由选定互不影响）；
6. claude/codex 官方供应商不能启用路由/聚合；
7. claude 供应商信息可编辑（类似 codex）；
8. 路由/聚合模式排序为 1 的供应商启用后，CLI 实际使用该供应商（/model 显示一致，不受直连影响）。

**D-21 · #61 工作记录预览超链接打不开（blocker）→ 纳入**　影响面：工作记录预览超链接 + CLI 输出路径。验收要点：超链接可点击打开；codex/claude CLI 输出文件时尽量给绝对路径而非文件名。

**D-22 · 工作区容器内置 docker CLI + 宿主 docker.sock 透传 → 纳入**　主开发 2026-12-06 追加：下一版本工作区容器镜像（`container/Dockerfile`）内置 docker CLI，运行容器时挂载宿主 `docker.sock`，使工作区 bash 里 `docker` 命令可操作宿主 daemon。影响面：`container/Dockerfile` 镜像构建 + `runtime.py` 容器启动挂载。验收要点：工作区 bash 里 `docker --version` 可用、`docker ps` 能列出宿主容器。安全注意：docker.sock 透传等价宿主 root，工作区内 AI agent / 任意命令可控制宿主 Docker。

  > **D-22 安全门裁定（2026-12-06，阶段 2 进入时）**：docker.sock 透传加**配置开关、默认开**——默认挂载，可显式关闭；验收要点在开关打开时验证，关闭时不挂 sock。

## 非目标

1. 不重做 2.2.1 已落地的供应商三模式语义（直连/路由/聚合 + 「供应商实例」启用）；V-1 只碰视觉。
2. 不在本 Linux 容器假跑 Docker 依赖的 adapter 派发 / 容器复现批次；真机验证由主开发在 Windows/Docker 环境执行。
3. 不把 2.2.1 已归档的用户反馈当当期 bug 直接改（走反馈回路，新反馈进下一版 intake）。
4. 不处理 CLI 0.2.0 补发、leader 交付确认等与 Workbench 主线无关的旧账（单独记账）。


## 阶段 2 技术澄清（S2 grill，2026-12-06）

对 22 个 D-N 逐条澄清技术框架与实现细节。裁定 6 项；「已定」项为纯 bug/文档，修复方向由代码事实锁定（各条附 `file:line` 证据）。

### 裁定（6 项）

- **D-2 机器维度**：复用 `remoteMachines` 机器 profile（`machine_name`/`machine_host`，`workbench/src-tauri/src/history.rs:104-112`、`target.rs:207-218`），把 machine 接进 reconcile/lease/registry 的 key（现纯路径哈希 `src/aisc/application/runtime.py:652-659`、`workspace_reconcile.py:169-181`、`workspace_lease_store.py:41-43`、`container_registry.py:330-356`）。边角：本地主机无 remoteMachines profile，需补「本地默认机」身份（切片内收口）。
- **D-11 同步触发**：启动 + 打开市场全量 sync 兜底，运行时监听管理文件夹增量触发 cc-switch sync（cc-switch 无原生 watch，同步由 `container/cc_switch_skills.py:287-305` 脚本完成）。
- **D-16 zsh pin**：改走 release 二进制（同 yazi），`versions.env` 加 `ZSH_VERSION`+checksum，接 `Dockerfile` ARG + `models.py` + `build.py`（现 zsh 为 apt 无 pin `container/Dockerfile:87-89`）。
- **D-22 开关落点**：config.json `defaults` 加 `mount_docker_sock`（默认开），并加进 `compute_config_fingerprint`（`runtime.py:46-74`）使切换触发容器重建；非 versions.env（构建期 pin）。挂载点 `runtime.py:1183-1215`。
- **D-17 卸载语义**：真删（从持久化状态移除、按离线定义重装）+ 新增「内置成员单独移除」（现内置卸载走 `hidden_builtin_ids` 隐藏，`extensionModules.ts:40-53`；成员 `moduleCatalog.ts:4-13` 无单独移除路径）。
- **D-4 官方凭据托管 + 与 D-20 矛盾**：裁定**官方 = 仅直连**（修正 D-4 验收旧口径「直连/路由/聚合」，与 D-20 子项 6 对齐）；托管形态分 provider——Claude 静态 key 存 cc-switch.db、Codex OAuth token 迁移（现官方凭据读原生 auth.json：`model_routes.py:137-142`、`aisc-cc-provider:3246-3254`）。OAuth 托管可行性取决于 cc-switch 上游，落一张真机 HANDTEST 项。

### 已定（纯 bug / 文档，无需再裁）

- **D-19**：codex github MCP 补 `type="http"`（`default_mcp.py:179-214` 缺 type，Claude 侧 `:142` 有；`register_host_mcp.py:78-82` 同补）。
- **D-20 子项 6**：`eligible()`/`save()`/`control()` 硬编码「官方不可路由/聚合」（现 `model_routes.py:122-130` 无检查）。
- **D-13**：`conversation.py:714-732` 保留原始斜杠命令；Argument/原始 prompt 归入「思考与执行」（`conversationReading.ts:20-35`）。
- **D-14**：`workspaceExplorer.ts:807-820` `loadConversations` 加 silent 模式，不置 `conversationsLoading`。
- **D-15**：折叠状态持久化（现 `WorkRecordsView.vue:28-31` 组件局部 ref、默认全展开）。
- **D-12**：标签 running 指示与后端 `runtimeState` 对账（`workspaceRuntime.ts:838` 后端状态独立、`1392-1401` 仅靠 PTY exit 终结）+ 运行诊断日志记录标签/后台状态。
- **D-21**：CLI 输出绝对路径（`conversation.py:967-972` `_attachment_line` + 归一化）+ 预览链接化（现 `conversationReading.ts:48-87` 拒绝裸文件名）。
- **D-5/6/7/8/9/10**：视觉 shadcn / 脚本收敛 / 文档，无技术决策（D-10 已落地 PROJECT_MAP §3 拆两张表）。

## 批次流程裁定（阶段 3 启动，2026-12-06）

主开发选定 **默认 Matt 流程**（未改选自定义/成熟流程）。15 工单（b1–b15）分 4 批次，路径 B（每工单一实现子代理、隔离 worktree 并行，merger 逐个合入集成分支）。批次 1（b1–b5）无前置先行；串行链 b8→b6、b10→b9、b11→b10、b13→b8 按 blocking edges 顺序合入。

## 阶段 4 入口追加裁定（2026-12-07）

主开发追加两条裁定，preview 前落地：

- **b12 删除级联（追加）**：删除内置模块时，其内置成员按「共享引用」级联——成员若被其他模块公用则保留，未被任何其他模块公用则随模块删除（引用计数语义）。
- **b13 zsh 口径（修正）**：zsh 改用**官方 5.9.2 源码编译**，放弃 zsh-bin 5.8 二进制方案。

## 批次流程裁定（阶段 4 修复批次 preview.2，2026-12-11）

主开发选定 **默认 Matt 流程**（未选自定义/成熟流程）。修复批次走完整 seam：`/grill-with-docs`（裁修复范围 + 技术澄清）→ `/to-spec`（SPEC 更新「Preview.2 修复轮次」节）→ `/to-tickets`（拆工单）→ 逐张 `/implement`。

- **为何判小修**：HANDTEST T1–T6 回填（2026-12-11）：T6 PASS，T1–T5 FAIL。5 个 FAIL 均满足小修判据（不改共享契约、不加范围、不引新依赖、可追溯已合入批次 D-2 / D-4 / D-16 / D-20 / D-22）。
- **分流（3 张工单）**：
  - b1（T1）遗忘远程工作区 quarantine rename os error 5 + `--machine` 空格参数；
  - b2（T2+T3）cc-switch routing usage 报错 + 路由/聚合排序派发 + 「路由/聚合能否复用直连配置方式」调查；
  - b3（T4+T5）容器镜像缺 docker CLI + codex 0.166 未联动 0.174。
- **T3 调查**：主开发选「当场 grill 澄清」路由/聚合配置预期，再拆工单；若触及共享契约，该项转下版 U-N。

## 发布前 bump 裁定（preview.2，2026-12-12）

主开发裁定：preview.2 构建前跑 `scripts/refresh-offline-deps.sh`，把内嵌工具 bump 到 npm/GitHub latest（codex 0.174.0→0.177.1、claude 2.1.337→2.1.341、cc-switch v5.11.4→v5.13.0 等），满足 D-16「安装包更新时内嵌工具 bump 到构建时最新稳定版」。执行时机：b18–b20 合入集成分支后、preview.2 tag 前。

## 流程违规写回（preview.2，2026-12-12）

**U-12 · 修复批次跳 Gate（流程违规）**　preview.2 修复批次（Matt 流程）执行中，grill 澄清后未把 to-spec 的 seams/范围 与 to-tickets 的工单摆主开发确认，直接 auto 直达 implement。违反 Matt 修复批次 seam：to-spec 须先 check seams with user，to-tickets 拆出的工单须主开发确认范围才进 implement。主开发 2026-12-12 指正。落点：阶段 6 retro 写回成 `seams.md` 规则——修复批次 to-spec/to-tickets 产物必摆主开发确认，不得 grill 后 auto 直达。**→ 已写回（2026-12-12：seams.md 新增「Matt 修复批次的 Gate」+ version-cycle 0.5.12）。**


## 批次流程裁定（阶段 4 修复批次 preview.3，2026-12-12）

主开发选定 **默认 Matt 流程**（未选自定义/成熟流程）。修复批次走完整 seam：`/grill-with-docs`（裁修复范围 + 技术澄清）→ `/to-spec`（SPEC 更新「Preview.3 修复轮次」节）→ `/to-tickets`（拆工单）→ 逐张 `/implement`。to-spec seams 与 to-tickets 工单均已摆主开发确认（遵守 U-12 写回的 Gate）。

- **触发**：HANDTEST T1–T5 复测回填（preview.2 产物，2026-12-12）：T1/T2/T4 PASS，T3 FAIL（路由核心已通，剩「高级模式不对称切换」+「聚合无并集显示」）、T5 FAIL（codex 0.177.3 启动报错）。
- **分流（3 张工单，全部当期）**：
  - b21（T5）codex MCP github `command=""` 破坏启动（确定性小修）；
  - b22（T3-①）高级模式不对称切换（切留空供应商残留 role env）；
  - b23（T3-②）聚合模式并集显示（`/models` 去重并集）。
- **T3-② 范围扩展裁定**：初判「聚合=并集标注来源」超出 2.2.2「不重做三模式语义」契约、建议转下版 U-N；**主开发裁定入当期**，语义修正为：聚合显示**去重并集、不标注来源**（同名去重、同名派发排序1优先），落地面为自定义 `/models` slash 命令，派发复用 shim `_aggregate`。
- **grill 结论（2026-12-12）**：
  - T3-① 症状确认（Q1=是）：切到「高级模式留空」的供应商时，上一个供应商的 role 模型（Opus/Sonnet/Haiku/默认）未清空；两个供应商都配高级模式时互不残留、可自由切。
  - T3-② 语义（Q1–Q3）：并集去重、不标注来源；派发按「模型归属供应商」；同名模型排序1优先。
  - T3-② 落地面（Q2）：自定义 slash 命令（选项 A），不依赖 Claude 原生 `/model`（env 四槽驱动、非 `/v1/models` 拉取，shim 无 `/models` 处理、`fetch_models` 仅 codex）。

## 第 8 批流程裁定（阶段 4，2026-12-13）

主开发明确将两项纳入 Workbench 2.2.2 当期，选定 **Matt**。两项均承接既有 T3/T5，沿用原版本范围和第 7 批交付判据。

- **U-13 已裁定 → D-20 补充** · [b24](owners/implementation/tickets/b24.md) 处理 Claude 空配置供应商被排序过滤及默认角色派发。保留去重、不标来源、同名按序派发。入口按下方第 8 批补充裁定执行。
- **U-14 已裁定 → D-16 补充** · [b25](owners/implementation/tickets/b25.md) 处理项目自更新目录的 Node 平台包解析和启动等待。b21 的 MCP 清理独立验收。原容器已不存在，历史故障原因 UNKNOWN。

### Matt 交接

输入为[第 7 批复核](owners/preview2-recheck.md)和[补充复测草案](HANDTEST-supplement.md)。技术澄清与规格已确认，工单图确认记录见本节末尾。此前的规格与工单草案仅为输入。按 U-12 依次提交规格范围、工单图供主开发确认，再实施、评审、验证和复盘。恢复时先核对集成分支、计划状态、裁定与证据，禁止复用实验分支门禁作为交付证明。

### 第 8 批技术澄清（2026-12-13）

- **U-15 已裁定 → D-20 补充**。Claude 高级配置留空表示使用默认模型。路由和聚合中，已启用的 A 排第一且留空，B 显式列出相同默认模型 ID 时，仍优先选 A。撤销此前「显式目录优先」的建议。仅 B 提供的非默认模型仍归 B。保留既有启停、官方直连。
- **U-16 已裁定 → D-16 补充**。等锁、复制各限 120 秒，两段串行最多约 240 秒，另计其余启动开销。确认用户任务尚未执行且自更新启动失败时，提示原因并自动回退出厂版一次，显示实际版本。取消、正常退出或无法排除任务已经执行时不得重放。

### b24 聚合选择入口补充裁定（2026-12-13，取代第 7 批 b23 的入口方案）

主开发明确取消 AISC 自定义 `/models`。仅在 Claude 聚合模式下，用户打开原生 `/model` 即可从启用供应商的模型并集中直接选择，不显示来源。沿用同名去重和按序派发。无需修改 Claude Code 本体，禁止向选项标题或说明写入供应商信息。直连、路由不注入聚合列表。b23 的原始工单及测试结果作为历史留存。

### 代码依据（集成点 fdba1ec5）

- `container/aisc-model-shim:446–462` 从请求体读取 model，无选择来源字段。相同默认 ID 无法区分用户显式选择和角色默认值，采用相同排序。`container/lib/model_routes.py:229,401` 过滤空模型目录，`:287` 和 `container/aisc-model-shim:490–491` 按模型匹配，均须纳入验证。
- `container/codex-wrapper:54–62,80–112` 只在没有可执行候选时回退出厂版，复制与等锁无时限。启动采用 exec，不能把运行中的任意失败当作可重试的启动错误。`container/Dockerfile:435–437` 在安装包装器前保存出厂入口。

### 第 8 批验收入口核对（to-spec，2026-12-13）

- Claude：集成点 `fdba1ec5` 的 `container/lib/model_routes.py:258–270` 已有有序去重目录。`tests/test_model_routes.py:140,417,558` 覆盖并集、排序、直连往返，`tests/test_model_shim.py:143–218` 提供 HTTP 往返测试。需补原生选择与下一条实际派发的联合验证。旧入口打包见 `container/Dockerfile:361,461–463,492,534`，升级同步见 `container/entrypoint.sh:145–155`。
- Codex：`tests/test_cc_switch_runtime.py:1346,1398–1405` 检查启动优先级和包装器文本，无法证明平台包可加载或回退只执行一次。补实际进程与两种入口的行为验证，沿用现有工具链挂载和 MCP 测试。
- 2026-12-13 主开发确认 Matt `to-spec` 第 8 批规格，含以上两个验收入口及 U-16 分段超时口径。规格保存在本地，未创建 GitHub Issue。U-12 的工单确认已单独记录。

### 第 8 批工单确认（2026-12-13）

主开发已单独确认 b24、b25 拆分与工单图。两项从集成点 fdba1ec5 独立实施，串行核验容器校验清单。来源为已确认的模板工单，按版本循环 S4 直接实施、TDD 与代码评审。

### 第 9 批流程裁定（2026-12-13）

第 8 批复盘提出七项改进，主开发要求全部落实。沿用 Matt 方式，按一个本地工单 b26 串行实施，以测试先行和双轴评审验证。新增诊断默认关闭。版本流程经验单独提交到迭代仓。本次未作发布、远端同步或安装决定。

### 第 12 批 · 2026-12-13

主开发选定 Matt。确认三种模式相互切换时有任意标签就阻止并提示先关闭全部标签，不自动关闭。路由按已启用供应商排序自动逐家回退，启用或重排后刷新。聚合用原生 /model，只有同名冲突才按供应商排序取优先项。

- U-17 已裁定 → D-23 · 本地 .3 与 CI 入口不一致。仅计 .1、.2 两次已打标签预览，保留本地 .3 的失败记录，为保证覆盖升级递增，下一次 CI 使用 .4（发版前复核远端编号）。主开发确认先合入 develop 并核验 CI，再由主开发打标签触发安装包和哈希构建。尚未发布。
- U-18 已裁定 → D-19、D-20 补充 · 两项均为当期 blocker。本轮修复启动、模式限制、自动回退和原生选择。路由从人工确认单次备选改成自动遍历，主开发已确认该契约变更。沿用 D-20 第 3 项，启停仍需先关标签，重排不强制关闭。规格与工单分两次确认。

2026-12-13 已确认第 12 批规格与 preview.4 安排。[工单图](owners/implementation/SPEC.md#第-12-批工单图)按 S3 模板生成，待独立确认。

#### 第 12 批技术澄清补正

原模板规格及工单生成前遗漏独立的技术澄清。主开发已触发 grill-with-docs，保留 D-19、D-20 和 D-23 已裁定范围，原工单仅用于讨论。技术共识确认后依次复核规格、工单，再实施。

#### 第 12 批技术澄清 · 第一轮（主开发全部确认）

1. D-19。追查错误写入源头，Codex 每次启动前检查存量 GitHub MCP，仅自动修复 AISC 托管的错误配置。保留自定义配置、真实 stdio 和用户删除状态，不借启动重新安装或启用。标签与 Bash 两入口同验。
2. D-20。手动切换模式、切换供应商及启停前，当前工作区内任一会话标签未关闭都要拦截并提示。含 Claude、Codex、Bash、后台、分屏和已退出但仍保留的标签。其他工作区不受影响，不自动关页。重排和请求内回退不属于手动切换。
3. 路由在尚未向客户端输出时，连接失败、网络超时、401/403、429、5xx、空响应或提前断开均自动尝试下一家。400 直接报错。已开始输出后中断不重放，用户取消即停。候选耗尽明确报错。
4. 每条新请求从当时已启用且支持目标模型的供应商中按排序从小到大尝试。无冷却期，不记住上次成功的备选，不改变配置顺序。
5. 聚合保留同一模型 ID 按序自动回退。同 ID 全部不可用后才由用户决定是否换模型，禁止自动改选。这一裁定取代原模板中“自动回退仅针对路由”的歧义表述。

#### 第 12 批技术澄清 · 第二轮（主开发全部确认）

6. 每家供应商建立连接限时 10 秒，等待首个有效响应限时 120 秒，开始输出后空闲限时 600 秒。前两段超时可回退，输出后超时直接报错，不重放。
7. 请求中途仅调整排序时，在途请求继续沿用发起时的候选顺序，含后续回退。下一请求按最新顺序开始，不中断正在生成的内容。
8. 聚合与路由共用第一轮第 3 项的故障判定和上述分段超时。聚合只在同一模型 ID 内自动回退，改选其他模型仍由用户决定。
9. 自动回退成功时 Workbench 短暂提示并记录脱敏诊断日志，无需确认，不中断对话。原生 `/model` 不显示来源。

规格复核时需区分上游连接和本机代理连接。现有 `container/lib/model_route_worker.py` 暴露本机代理，连接该端口不能证明上游已连接。验收应覆盖真实上游连接阶段、只有心跳或启动帧却无有效响应、重排时在途回退、提示与日志。以上为验证注意事项，尚未实施。

#### 第 12 批 to-spec 验收入口与代码核对（2026-12-13）

主开发确认 Codex 双入口、Workbench 供应商界面、代理与三家模拟上游、Claude 原生选模四个验收入口。以集成点 851ec9b9 静态核对，以下为修复前事实，不是测试通过记录。

- `container/lib/default_mcp.py:195–208,222–259` 含 HTTP 清理与所有权分支。`container/aisc-extensions-adapter:889–892` 存在扩展同步调用，尚未定位现场最后写入者。
- `workbench/src/features/ccswitch/CcSwitchUiTab.vue:133–151,254–287` 依据当前引擎活动面板执行部分拦截，官方边界另走重连，不能覆盖全部会话标签。
- `container/lib/model_routes.py:397–410` 过滤支持目标模型的路由候选。`container/aisc-model-shim:511–529` 只取一家备选并等待确认，尚不满足自动遍历。
- `container/lib/model_route_worker.py:43–56` 返回本机代理地址。`container/aisc-model-shim:255–283,412–440` 过滤启动帧，但网络请求只传入 600 秒超时，未证明上游分段超时。
- `container/aisc-model-shim:478–509` 聚合先遍历同 ID 再询问改选。`tests/test_model_routes.py:140,619` 覆盖目录与选择器配置，仍须真实选模后核对派发。

#### 第 12 批规格正文确认（2026-12-13）

主开发确认 to-spec 正文。已通过 GitHub 连接器发布至 [GitHub #123](https://github.com/Wifabric/AISC/issues/123)，回读核对七节正文一致，状态为 open，标签为 `ready-for-agent`。本次确认仅针对规格。原工单仍为讨论材料，待主开发触发 to-tickets 并确认拆分后再实施。

#### 第 12 批 to-tickets 确认（2026-12-13）

主开发确认[八张工单及依赖](owners/implementation/SPEC.md#第-12-批工单图)，原五张讨论稿由本次拆分取代。GitHub #124–#131 均为 #123 的子工单。#129、#130 分别受 #127 阻塞，#131 受 #126 和 #127 阻塞，其余无前置。GitHub 回读确认 8 个子工单、4 条阻塞关系、正文和标签一致。父规格正文及状态未变。尚未启动实施。

## U-19 · 2026-12-13 · preview.4 交付待裁定

[实测](preview4.md)中路由和聚合供应商名称被按钮遮挡，已启用项仍写「启用」且点击停用，操作提示仍描述单家直连。D-23 下已有三次 CI 预览。建议将卡片显示与操作文案列入下版候选，主开发裁定本期交付影响及余项补验范围。未授权追加预览或发布正式版。

## U-20 · 2026-12-13 · D-22 原容器重启未应用挂载关闭

[本机证据](preview4.md)。runtime restart 复用原挂载，即使工作区配置已经设为关闭，容器仍可访问宿主 Docker。重新创建运行时后关闭生效。建议作为交付阻断，主开发裁定是否按恶性问题例外处理。当前建议关闭挂载后重新创建运行时，并验证没有挂载。未授权改实现、推新标签或转正式版。
