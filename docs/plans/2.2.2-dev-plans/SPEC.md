# Workbench 2.2.2 阶段规格（SPEC）

阶段 2 计划 · 目标版本 Workbench 2.2.2（PATCH）/ CLI 0.3.2 独立定版 · 主开发：wangyuncepu · 日期 2026-12-06

## 目标

把 2.2.1 归档后遗留的 8 项悬账/WRITEBACK + 11 条反馈站新反馈 + 1 项新增功能（共 20 项 D-1…D-22）转变成 Workbench 2.2.2 交付物，为外部用户（发布后使用与反馈）与下一轮开题。

## In scope

覆盖全部 D-1…D-22，按主题归组：

1. **工作区身份 host/machine 维度（D-2）**：同一路径在不同机器上视为不同工作区，互不碰撞、不误停远端容器；引入自动机器标识 + 可编辑机器名，复用 `remoteMachines` 机器 profile。
2. **远端文件/文件夹选择页重做（D-3）**：远端「选择文件/文件夹」走重做后的工作区选择页；本机保留 Windows 资源管理器、行为不变。
3. **cc-switch 官方订阅凭据托管（D-4）**：官方供应商**仅直连**（不参与路由/聚合）；凭据由 cc-switch 托管存储，直连模式真实请求派发到官方端点。
4. **供应商/连接模式 UI shadcn 视觉重设计（D-5）**：纯前端视觉，不改直连/路由/聚合三模式与「供应商实例」语义。
5. **离线依赖刷新收敛成一条脚本（D-6）**：bump + stage + manifest + refresh 一键完成。
6. **adapter 派发真机 HANDTEST 判据固化（D-7，文档）**：写入「容器无 Docker → NOT RUN → 真机兜底」判据。
7. **发布后验证主开发执行（D-8，文档）**：写入 `AGENTS.md`「发布」节。
8. **git/gh 凭据恢复入口（D-9，家目录仓）**：`check-git-auth.sh` 增 `--fix`。
9. **PROJECT_MAP §3 拆两张表（D-10）**：Linux 容器测试环境 / Windows 发布环境（UNVERIFIED）。
10. **扩展市场「打开文件夹」+ cc-switch 管理文件夹同步（D-11）**：按钮打开 cc-switch 管理文件夹，增删改单向同步到 Claude/Codex。
11. **标签界面状态 ↔ 后台运行状态对账（D-12）**：修状态同步不一致；运行诊断日志记录标签/后台状态。
12. **工作记录预览修复（D-13 / D-14 / D-15 / D-21）**：斜杠命令保真、Argument/原始 prompt 归类、侧边栏后台刷新不闪烁、折叠状态持久化、超链接可点。
13. **内嵌软件版本联动（D-16）**：`versions.env` 覆盖全部可更新第三方工具 + zsh pin；安装包更新时 bump 到构建时最新稳定版。
14. **内置模块/成员卸载（D-17）**：内置模块真删可重装；内置成员单独移除、不连坐。
15. **自迭代注入来源标注（D-18）**：home-repo 注入的 skill/MCP/插件显示「本地/<技能名>」。
16. **codex 启动报错（D-19，blocker）**：`mcp_servers.github` 补 `type="http"`。
17. **供应商侧边栏功能错误（D-20，blocker，8 子项）**：切换提示、三模式独立配置、官方不可路由/聚合、claude 可编辑、路由/聚合排序生效等。
18. **工作区容器内置 docker CLI + 宿主 docker.sock 透传（D-22）**：镜像内置 docker CLI，运行挂载宿主 `docker.sock`，配置开关默认开。

版本事实源：`workbench/src-tauri/tauri.conf.json` = 2.2.2、`src/aisc/VERSION` = 0.3.2（主开发独占，D-1）。

## Out of scope（非目标）

1. 不重做 2.2.1 已落地的供应商三模式语义（直连/路由/聚合 + 「供应商实例」启用）；D-5 只碰视觉。
2. 不在本 Linux 容器假跑 Docker 依赖的 adapter 派发 / 容器复现批次；真机验证由主开发在 Windows/Docker 环境执行。
3. 不把 2.2.1 已归档的用户反馈当当期 bug 直接改（走反馈回路，新反馈进下一版 intake）。
4. 不处理 CLI 0.2.0 补发、leader 交付确认等与 Workbench 主线无关的旧账（单独记账）。
5. 官方供应商不参与路由/聚合（仅直连，D-4 实现决策，非本阶段功能范围扩展）。

## 成功标准

- [ ] 版本事实源：`tauri.conf.json` = 2.2.2、`src/aisc/VERSION` = 0.3.2（主开发独占）。
- [ ] D-2：reconcile/lease/registry 的工作区 key 含 machine 维度（不再纯路径哈希）；pytest 覆盖「同路径两机 = 不同 key」；真机两机 HANDTEST PASS。
- [ ] D-3：远端「选择文件/文件夹」走重做后的工作区选择页；本机行为不变（人工验证）。
- [ ] D-4：官方凭据由 cc-switch 托管存储；直连模式真实请求派发到官方端点（真机 HANDTEST 字段级项）；官方不可路由/聚合。
- [ ] D-5：视觉截图对比达标；三模式语义不变（`npx vitest run src/lib/__tests__/tokens.test.ts src/domain/__tests__/layerContract.test.ts` 绿）。
- [ ] D-6：一条命令完成 bump+stage+manifest+refresh；复跑 `scripts/check-release-deps.sh` 绿。
- [ ] D-7/D-8/D-9/D-10：`AGENTS.md`/`GLOSSARY.md`/`PROJECT_MAP.md`/家目录仓 `check-git-auth.sh --fix` 落地。
- [ ] D-11：按钮打开 cc-switch 管理文件夹；启动 + 打开市场全量 sync + 运行时监听增量；新增默认两侧启用、删除只移除 Claude/Codex 条目不碰磁盘源文件。
- [ ] D-12：标签 running 指示与后端 `runtimeState` 对账；运行诊断日志记录标签/后台状态。
- [ ] D-13：预览保留斜杠命令原样；Argument/原始 prompt 归入「思考与执行」。
- [ ] D-14：后台刷新不显示加载动画；新会话仍实时进入工作目录。
- [ ] D-15：保留上次展开/折叠状态，点开不默认全展开。
- [ ] D-16：`versions.env` 含 zsh pin + checksum；安装包更新时内嵌工具 bump 到构建时最新稳定版并联动刷新。
- [ ] D-17：科研基础/开发基础模块可删除；内置成员可单独移除（真删、可重装）。
- [ ] D-18：home-repo 注入的 skill/MCP/插件显示「本地/<技能名>」。
- [ ] D-19：codex 启动不再报 `url is not supported for stdio`；`mcp_servers.github` 配置 `type="http"`。
- [ ] D-20：8 子项逐条验收（切换提示、三模式独立配置、官方不可路由/聚合、claude 可编辑、路由/聚合排序 1 生效等）。
- [ ] D-21：预览超链接可点击；codex/claude CLI 输出文件尽量给绝对路径。
- [ ] D-22：`config.json` `defaults.mount_docker_sock` 默认开；开关打开时工作区 bash 里 `docker --version`、`docker ps` 可用；关闭时不挂 sock（真机验证）。

## 用户故事

1. 作为在 A 机与 B 机使用相同路径工作区的开发者，我要 Workbench 把两者识别为不同工作区，以便互不碰撞、不误停另一台机器的远端容器。
2. 作为远端 SSH 用户，我要「选择文件/文件夹」走统一的工作区选择页，以便与主页选择工作区的交互一致。
3. 作为官方订阅用户，我要凭据由 cc-switch 托管、直连模式请求派发到官方端点，以便无需手工维护账号凭据。
4. 作为供应商用户，我要连接模式/供应商 UI 用 shadcn 重新设计，以便视觉更清晰而不改变现有语义。
5. 作为发布者，我要离线依赖刷新收敛成一条脚本，以便 bump+stage+manifest+refresh 一键完成不再漏步。
6. 作为执行者，我要 adapter 派发真机 HANDTEST 判据固化进文档，以便每版不再重复悬置。
7. 作为发布者，我要发布后验证的责任写在 `AGENTS.md`，以便明确由主开发在 Windows 执行或裁定跳过。
8. 作为发布者，我要 git/gh 凭据恢复有一键入口，以便凭据被清时能快速恢复推送。
9. 作为维护者，我要 PROJECT_MAP §3 拆成测试/发布两张环境表，以便如实记录容器与 Windows 环境差异。
10. 作为扩展市场用户，我要「检查更新」旁有「打开文件夹」按钮，以便直达 cc-switch 管理文件夹。
11. 作为扩展市场用户，我要管理文件夹增删改后自动同步到 Claude/Codex，以便文件夹是唯一事实源。
12. 作为终端用户，我要标签 running 指示与后台真实运行状态一致，以便不再看到「卡住」的假象。
13. 作为终端用户，我要运行诊断日志记录标签/后台状态，以便偶发卡住能被收集复现。
14. 作为工作记录用户，我要预览保留斜杠命令原样、原始 prompt 正确归类，以便回看不被翻译与错分干扰。
15. 作为工作记录用户，我要侧边栏刷新在后台进行、不闪烁，以便不被「加载中」动画打断。
16. 作为工作记录用户，我要侧边栏记住上次折叠状态，以便点开不默认全展开。
17. 作为工作记录用户，我要预览里的文件超链接可点击打开，以便从记录直接跳转到产出文件。
18. 作为安装包用户，我要更新安装包时内嵌软件一并更新，以便 Claude Code/Codex/cc-switch/zsh 等保持最新。
19. 作为扩展市场用户，我要内置模块（科研/开发基础）可删除、内置成员可单独移除，以便按需精简、之后可重装。
20. 作为扩展市场用户，我要自迭代空间注入的技能显示「本地/<技能名>」，以便来源标注准确。
21. 作为 codex 用户，我要 codex 启动不再报 `url is not supported for stdio`，以便 MCP github server 正常可用。
22. 作为供应商用户，我要切换供应商/cc-switch 模式时有打开的标签会提示关闭，以便避免会话运行中状态被破坏。
23. 作为供应商用户，我要直连/路由/聚合的选定配置互不影响，以便各模式独立管理。
24. 作为供应商用户，我要路由/聚合模式下排序为 1 的供应商实际生效，以便 CLI 与 /model 显示一致。
25. 作为工作区容器用户，我要容器内置 docker CLI 并挂载宿主 docker.sock，以便在工作区 bash 里直接操作宿主 Docker。

## 实现决策

来自 `decisions.md`「阶段 2 技术澄清」；后端/shared-contract 断言均带代码事实核对（file:line）。

### 裁定（6 项）

- **D-2 机器维度**：复用 `remoteMachines` 机器 profile（`machine_name`/`machine_host`，`workbench/src-tauri/src/history.rs:104-112`、`target.rs:207-218`），把 machine 接进 reconcile/lease/registry 的 key（现纯路径哈希：`src/aisc/application/runtime.py:652-659`、`workspace_reconcile.py:169-181`、`workspace_lease_store.py:41-43`、`container_registry.py:330-356`）。**边角**：本地主机无 `remoteMachines` profile，需补「本地默认机」身份（切片内收口，断言覆盖）。
- **D-11 同步触发**：启动 + 打开市场全量 sync 兜底，运行时监听管理文件夹增量触发 cc-switch sync（cc-switch 无原生 watch，同步由 `container/cc_switch_skills.py:287-305` 脚本完成）。
- **D-16 zsh pin**：改走 release 二进制（同 yazi），`versions.env` 加 `ZSH_VERSION` + checksum，接 `Dockerfile` ARG + `models.py` + `build.py`（现 zsh 为 apt、无 pin：`container/Dockerfile:87-89`）。
- **D-22 开关落点**：`config.json` `defaults` 加 `mount_docker_sock`（默认开），并加进 `compute_config_fingerprint`（`runtime.py:46-74`）使切换触发容器重建；**非** `versions.env`（构建期 pin）。挂载点 `runtime.py:1183-1215`。
- **D-17 卸载语义**：真删（从持久化状态移除、按离线定义重装）+ 新增「内置成员单独移除」（现内置卸载走 `hidden_builtin_ids` 隐藏，`extensionModules.ts:40-53`；成员 `moduleCatalog.ts:4-13` 无单独移除路径）。
- **D-4 官方凭据托管 + 与 D-20 对齐**：裁定**官方 = 仅直连**（修正 D-4 验收旧口径「直连/路由/聚合」，与 D-20 子项 6 对齐）；托管形态分 provider——Claude 静态 key 存 `cc-switch.db`、Codex OAuth token 迁移（现官方凭据读原生 auth.json：`model_routes.py:137-142`、`aisc-cc-provider:3246-3254`）。**OAuth 托管可行性取决于 cc-switch 上游，落一张真机 HANDTEST 项**（草案状态，不转可执行）。

### 已定（纯 bug / 文档，修复方向由代码事实锁定）

- **D-19**：codex github MCP 补 `type="http"`（`default_mcp.py:179-214` 缺 type，Claude 侧 `:142` 有；`register_host_mcp.py:78-82` 同补）。
- **D-20 子项 6**：`eligible()`/`save()`/`control()` 硬编码「官方不可路由/聚合」（现 `model_routes.py:122-130` 无检查）。
- **D-13**：`conversation.py:714-732` 保留原始斜杠命令；Argument/原始 prompt 归入「思考与执行」（`conversationReading.ts:20-35`）。
- **D-14**：`workspaceExplorer.ts:807-820` `loadConversations` 加 silent 模式，不置 `conversationsLoading`。
- **D-15**：折叠状态持久化（现 `WorkRecordsView.vue:28-31` 组件局部 ref、默认全展开）。
- **D-12**：标签 running 指示与后端 `runtimeState` 对账（`workspaceRuntime.ts:838` 后端状态独立、`1392-1401` 仅靠 PTY exit 终结）+ 运行诊断日志记录标签/后台状态。
- **D-21**：CLI 输出绝对路径（`conversation.py:967-972` `_attachment_line` + 归一化）+ 预览链接化（现 `conversationReading.ts:48-87` 拒绝裸文件名）。
- **D-5/6/7/8/9/10**：视觉 shadcn / 脚本收敛 / 文档，无技术决策（D-10 已落地 `PROJECT_MAP.md` §3 拆两张表）。

## Preview.2 修复轮次（2026-12-11）

触发：HANDTEST T1–T6 回填（preview.1 产物），T6 PASS、T1–T5 FAIL。5 个 FAIL 均判**小修当期**（不改共享契约、不加范围、不引新依赖、可追溯已合入批次），grill 澄清结论见 `decisions.md`「批次流程裁定（阶段 4 修复批次 preview.2）」。分 3 张工单 b18–b20。

### b18 · T1 遗忘远程工作区 + machine 空格参数（D-2）

- **现象 A**：遗忘「工位电脑」工作区报 `quarantine rename failed: 拒绝访问 (os error 5) (WB_ERR_WORKSPACE_IO)`。
- **根因（方向）**：`workbench/src-tauri/src/workspace.rs:385 forget_execute` 的 quarantine rename 有 3×300ms 重试，但只针对「关窗后立即遗忘」的 sharing-violation（os error 32，2026-08-27 手测）；access-denied（os error 5）未挡——远程工作区 state dir 被运行中容器 bind-mount/句柄占用，rename 前未释放干净。
- **修复方向**：核对 forget 前「stop+remove AISC-owned 容器」（代码注释已声明该语义）是否覆盖 remote machine 维度并在 rename 前完成；对 access-denied 增加有界重试/降级（留 `.quarantine` + surface，不 fail 整个事务）。
- **现象 B**：进入远程工作区报 `无法识别的参数: --machine 工位电脑`。
- **根因（方向）**：machine profile name 含空格，`workbench/src-tauri/src/runtime.rs:519/540/563` 的 `--machine <name>` argv 传递未转义，被拆成两个参数。
- **修复方向**：machine 值作为 argv 元素传递时引号/转义，或对 machine name 做非法字符校验。

### b19 · T2+T3 路由/聚合派发链路（D-20 子项 5/8）

- **现象**：T3 排序/启用/弃用全失效、`/model` 显示不一致、请求连不上（grill Q4=C：shim 入口 + catalog-sync 两条都断）；T2 报 `cc-switch provider routing failed: usage: …`，后台自然触发（grill Q5=C）。
- **根因（方向）**：`model_routes.control()`（cc-switch `routing` op，`container/aisc-cc-provider` 唯一入口）失败导致排序/启用/mode 全不落库；`usage` = adapter argparse 收到不认的参数（host `_OPS`（`src/aisc/application/cc_switch_provider.py:24`）与容器内 adapter op choices 漂移，或 `_SCOPE_WRAPPER` 参数传递）。repoint/shim 入口/catalog-sync 均依赖该 op 成功。
- **修复方向**：定位 `routing` op 的 usage 根因；确保 mode 切换后 `_point_stub_at_shim` + `check_entrypoint` + `catalog-sync` 生效；供应商实例三模式共享（grill Q1=A，D-20 子项 5 已规定）。
- **不触契约**：实例共享 + 排序 1 生效均为 D-20 子项 5/8 已规定语义，本次是实现 bug，非需求变更。

### b20 · T4+T5 内嵌件/镜像版本联动（D-16 / D-22）

- **现象**：容器内 `zsh: command not found: docker`（T4）；codex 仍 0.166 而非 `versions.env` 声明的 `CODEX_VERSION=0.174.0`（T5）。
- **根因（方向）**：安装包 bundle 的内嵌件未按 `config/versions.env` 刷新——`CODEX_VERSION=0.174.0`（ca6b287f）未带进安装产物，装出 codex 0.166；`docker.io`（`container/Dockerfile:92` 已声明）未进最终镜像。
- **修复方向**：修 NSIS bundle 的 stage 链（`scripts/stage-npm.sh` + `packaging/artifact.py`）与 Dockerfile codex 离线闭包，确保每次构建按 `versions.env` 实时刷新 codex/docker；`scripts/check-release-deps.sh` 作门禁。

## Preview.3 修复轮次（2026-12-12）

触发：HANDTEST T1–T5 复测回填（preview.2 产物），T1/T2/T4 PASS，T3 FAIL（路由核心已通，剩「高级模式不对称切换」+「聚合无并集显示」）、T5 FAIL（codex 0.177.3 启动报错）。三处均判**当期**：T5/T3-① 确定性小修；T3-② 由主开发裁定范围扩展入当期（聚合语义 grill 结论见 `decisions.md`）。分 3 张工单 b21–b23。

### b21 · T5 codex MCP github 配置破坏启动（D-16 内嵌联动）

- **现象**：codex 0.177.3 启动即报 `Error: url is not supported for stdio in mcp_servers.github`，页签/终端表现为「光标无反馈、卡住」。
- **根因（方向）**：cc-switch 生成 codex `config.toml` 的 `[mcp_servers.github]` 带 `command = ""`（空串）。codex ≥0.174.0 严格校验 MCP 条目：出现 `command` 键即按 stdio 处理，随后拒绝同段 `url`。上一提交 `58311dd4` 只补了 `type="http"` 未删 `command`，实测 `command=""`+`type="http"` 仍报同样错误，故那次修复无效。
- **修复方向**：`container/lib/default_mcp.py::_codex_text` 写 `[mcp_servers.github]` 前 pop 掉 `command`/`args`/`env`/`cwd`（HTTP MCP 条目不得带 command 键）。

### b22 · T3-① 高级模式不对称切换（D-20 子项 5）

- **现象**：供应商1高级模式配了 Opus/Sonnet/Haiku/默认模型，供应商2留空；2→1 生效，1→2 后供应商2仍残留供应商1的 role 模型；两个都配时互不残留、可自由切（grill Q1=是）。
- **根因（方向）**：切到「高级模式留空」的供应商时，上一个供应商的 `ANTHROPIC_DEFAULT_{OPUS,SONNET,HAIKU}_MODEL` 等 role env 未清空——cc-switch `provider switch` 应用 settings_config env 时对空配置未覆盖/清除旧键（merge vs replace 语义）。
- **修复方向**：定位 switch 的 env 应用路径；确保切到留空供应商时清掉上一个供应商的 role env（回落默认，不残留）。

### b23 · T3-② 聚合模式并集显示（第 7 批历史方案）

> 第 8 批 b24 已取代下述入口方案。此前对原生选择器能力的判断有误，Claude Code 2.1.346 的隔离实验已验证可以通过 `modelPicker` 配置选项。

- **现象**：聚合模式看起来像路由，`/model` 看不到两个供应商的模型并集。
- **根因（方向）**：Claude 原生 `/model` 是 env 四槽（`ANTHROPIC_MODEL` + 3 个 `ANTHROPIC_DEFAULT_*_MODEL`）驱动，不走 `/v1/models` 拉取（shim 无 `/models` 处理、`fetch_models` 仅 codex），无法注入并集；shim `_aggregate` 派发已按「模型归属供应商」分流，缺的是显示入口。
- **修复方向**：自定义 slash 命令（`/models`）列出所有启用供应商的**去重并集**（不标注来源，同名去重），选中即切模型→供应商；派发复用 shim `_aggregate`（同名排序1优先）。
- **不触契约**：派发语义不变；仅补显示入口，不改三模式派发契约。

## 测试与验收形态（seams）

**测试 seam**（本容器可跑，绑定命令）：

- **前端**（`.vue`/`.css`/`.ts` 改动）：`npx vitest run src/lib/__tests__/tokens.test.ts src/domain/__tests__/layerContract.test.ts`（token 契约 + 前端分层契约，`AGENTS.md` 完成判据）。
- **后端 shared-contract（Python）**（`src/aisc/`、`container/` 改动）：对应 pytest 模块——工作区 key（D-2）、`model_routes`（D-4/D-20）、`conversation` 渲染（D-13/D-21）、MCP 配置（D-19）、`runtime` 挂载（D-22）。
- **Rust 镜像**（`workbench/src-tauri/src/` 改动）：`cargo test`（D-2 的 `history.rs`/`data_root.rs` 镜像）。

**真机 HANDTEST seam**（容器无 Docker，`NOT RUN` → 真机兜底，D-7 判据）：

- D-2 两机碰撞（真机两台机器同路径）。
- D-4 官方凭据派发（含 Codex OAuth 托管可行性，草案）。
- D-20 路由/聚合「活动供应商选择/派发」（终端下一条请求由哪家处理，字段级）。
- D-22 docker.sock 透传（`docker --version`/`docker ps` 列宿主容器）。
- D-16 安装器联动 + D-17 卸载重装（Windows 发布环境）。

**验收形态三型**：命令型（`check-release-deps.sh`、`docker ps`）、测试型（vitest/pytest/cargo）、人工型（视觉截图对比、真机 HANDTEST）。

## 约束

- **平台**：Linux 容器测试环境（本容器核验）+ Windows 发布环境（UNVERIFIED，主开发在真机验证）；Docker 是运行时硬前置，本容器如实记 `NOT RUN`。
- **安全**：D-22 docker.sock 透传等价宿主 root，工作区内 AI agent / 任意命令可控制宿主 Docker → 配置开关默认开、可显式关闭，关闭时不挂 sock。
- **禁区**（不进提交）：`.env`、`.env.local`、`api-keys`、`.git-credentials`、`.claude/`、`.claude_keys`、`.cc-config/`、`.aisc/`、`.claude/mihomo/`。
- **兼容**：覆盖升级保留原工作区数据与配置；CLI 0.3.2 独立定版。
- **性能**：D-14 后台刷新不闪烁；D-11 运行时监听增量同步（非每次全量）。
- **版本事实源**：主开发独占，阶段 5 不得开工前必须已确认。

## 关联

- D-N：`decisions.md`（D-1…D-22 + 「阶段 2 技术澄清」节）。
- INTAKE：`INTAKE.md`（阶段 1 开题汇总 + S1 回补 grill）。
- 上一版交付：`docs/archive/2.2.1-dev-plans/`（Workbench v2.2.1 / CLI 0.3.1）。
- 域词汇：根 `GLOSSARY.md`（供应商/机器标识/内置模块/内置成员/卸载/cc-switch 管理文件夹/内嵌软件）。

## Preview.3 修复轮次 · 第 8 批（2026-12-13，主开发已确认）

> Matt `to-spec` 定稿。范围、两个验收入口及分段超时口径已确认。工单图单独审阅。

### Problem Statement · 用户问题

在 Claude 的路由和聚合模式中，排第一的供应商即使已启用，也可能因为高级配置留空而被跳过。用户切换供应商后，无法确定下一条默认请求会发给谁。聚合模式下，原生 `/model` 里选不到其他供应商的模型，额外列出一份清单仍要用户手动切换。

在 Windows 挂载的工作区中，Codex 自更新后可能无法解析已安装的平台包。等待安装锁或复制运行文件时，标签页和 Bash 都可能长时间没有提示。原现场已不存在，已复现的两条路径不能直接认定为原故障的唯一原因。

### Solution · 用户体验

**b24**　留空即使用默认模型。只有聚合模式在 Claude 原生 `/model` 提供启用供应商的去重选项。用户直接选模型，下一条请求按模型可用性和供应商顺序派发。选择器不显示来源，取消 AISC 自定义 `/models`。

**b25**　Codex 标签页和 Bash 共用启动行为。准备自更新版本时显示当前步骤。若尚未开始用户任务就确认启动失败，自动尝试出厂版本一次，并说明原因和实际版本。

### User Stories · 用户故事

1. 作为 Claude 用户，我希望把高级模型配置留空时仍能使用默认模型，以便按供应商排序决定请求去向。
2. 作为路由模式用户，我希望排在首位的留空供应商优先处理默认请求，以便另一家填写相同 ID 后不会抢占我的首选。
3. 作为聚合模式用户，我希望在原生 `/model` 中直接选到每家启用供应商的独有模型，以便无需记住或手输 ID。
4. 作为聚合模式用户，我希望同名模型只出现一次且不显示供应商信息，以便只按模型选择。
5. 作为聚合模式用户，我希望选择模型后下一条请求立即使用它，以便列表中的选择与实际执行一致。
6. 作为有多家供应商的用户，我希望两个供应商都支持同一模型时优先采用排序靠前的一家，以便调整顺序即可改变首选。
7. 作为使用自定义模型的用户，我希望独有模型只交给提供它的供应商，以免把请求误发给留空的供应商。
8. 作为正在对话的用户，我希望在接连切换已配置和留空的供应商时，当前会话与新会话都使用各自应有的默认角色，以免继承上一家的映射。
9. 作为管理供应商的用户，我希望编辑、停用或重排后再打开选择器就看到最新选项，以免选到已停用的模型。
10. 作为只配置默认模型的用户，我希望聚合池中没有自定义 ID 时仍能选择默认模型，以便保持对话可用。
11. 作为使用官方订阅的用户，我希望官方供应商仍只用于直连，以免聚合或路由请求误用订阅。
12. 作为自定义 Claude 的用户，我希望离开聚合模式后恢复个人选择器配置，以免临时列表影响直连和路由。
13. 作为升级 Workbench 的用户，我希望旧版内置命令退出后，我自己创建或修改的同名命令依然可用，以便保留工作习惯。
14. 作为 Codex 用户，我希望从标签页和 Bash 都能启动同一工作区的自更新版本，以免入口不同导致结果不同。
15. 作为首次启动的用户，我希望知道当前是在等锁还是在复制运行文件，以便判断是否需要等待。
16. 作为再次启动的用户，我希望复用已经准备好的版本，以便避免重复复制。
17. 作为同时打开多个标签页的用户，我希望新标签页只用完整的运行文件，以免干扰正在运行的会话。
18. 作为遇到启动故障的用户，我希望自更新包无法使用时自动切换到出厂版本，以便继续工作。
19. 作为需要排查故障的用户，我希望回退时看到失败原因和实际版本，以便准确报告当前环境。
20. 作为使用命令行参数的用户，我希望回退后保留本次传入的参数和权限选择，以免执行行为被悄悄改变。
21. 作为恢复环境的用户，我希望下次启动重新尝试自更新包，以免一次失败永久锁定出厂版本。
22. 作为执行任务的用户，我希望主动取消、正常退出或任务失败都不会触发第二次执行，以免重复产生副作用。
23. 作为两个版本都无法启动的用户，我希望得到明确的终止错误和非零退出码，以便停止等待并排查问题。

### Implementation Decisions · 实现决策

#### b24 · 默认模型与聚合选择

- 路由和聚合分别使用各自已启用的第三方供应商，按卡片顺序判断可用性。高级配置全留空的供应商支持原生默认角色。显式列出相同默认 ID 不提高优先级。对于相同 ID，无论来自默认角色还是手动选择，都遵循相同排序。
- 对已配置的角色沿用现有映射。对于独有的自定义 ID，只匹配实际提供该模型的供应商。留空不会匹配任意未知 ID。模式切换、启停、重排和实际请求采用一致的资格判断。
- 聚合模式复用有序去重目录，通过 Claude Code 支持的 `modelPicker` 配置填充原生选择器。保留默认选项，不虚构 ID。选项不追加供应商名、地址或来源说明。仅靠另一个命令打印列表不满足交付条件。
- 启停、编辑、重排或重启后重新打开选择器，列表应与当前目录一致。退出聚合时撤回 AISC 写入的选项，恢复原有个人设置并保留后续用户修改。
- 新安装不再提供自定义命令及其专用脚本。升级时仅清理可核实为未修改出厂副本的旧命令，无法确认归属时保留用户文件。

#### b25 · 自更新启动与出厂回退

- 保留项目工具链优先级和平台依赖的可解析目录结构。首次准备显示等锁、复制等步骤。缓存命中直接复用，只有完整副本可供其他会话使用。
- 等待安装锁和复制分别采用 120 秒上限，两段串行等待最多约 240 秒，不含其余启动开销。提示和警告不污染供程序读取的标准输出。
- 未安装自更新包时照常使用出厂版。已选自更新包但遇到准备超时、复制失败、平台包缺失等明确的启动前失败时，提示原因并自动切换出厂版一次。保留调用参数和权限选项，展示实际版本。下次启动重新尝试项目工具链。
- 出厂版也无法启动时报告错误并以非零状态结束。只在能确认用户任务尚未执行时回退。取消、正常退出、已执行任务失败或不能排除已执行的情况都不得重放。

### Testing Decisions · 测试与验收

测试从用户操作到可观察结果。检查模型列表、实际接收请求的供应商和模型、首屏、版本、调用次数及退出码。配置文件的内容、脚本中出现某段文字或进程存在都不能单独证明交付。

#### 入口一 · Claude 原生选择器与下一条请求

沿用候选排序、聚合去重、直连往返及代理 HTTP 往返测试。使用本地模拟供应商记录接收请求的模型和次数，覆盖供应商管理、模型目录与派发代理。原生选择器的可见性由实际安装后的 Claude 验证。

- [ ] T3-A / T3-D：A 留空、B 显式列出同一默认 ID。路由和聚合分别执行 A 在前、B 在前、禁用 B，默认请求依次到 A、B、A。已配置和留空之间双向切换，原会话和新会话都不残留旧映射。
- [ ] T3-B：两家各提供独有模型和一个同名模型。原生选择器可直接选择两个独有模型，同名只显示一次，没有来源信息。逐项发请求核对归属，反转顺序后同名请求改走新首选。未知 ID 不发给留空供应商。
- [ ] T3-C / T3-E：编辑或停用后重开列表，旧选项消失。全留空仍有默认选项。切回路由和直连，个人设置可恢复，官方订阅始终只直连。新装及覆盖升级分别核对旧命令消失、用户同名文件保留。

#### 入口二 · Codex 标签页与 Bash

沿用项目挂载、工具链选择、启动参数和 GitHub MCP 配置回归测试。补充真实包装器进程测试，在隔离目录中提供可记录调用次数的自更新版和出厂版，使用可控的锁、复制故障和时钟。两种入口均需在 Windows 与 Docker 的真实挂载环境验收。

- [ ] T5-A：出厂版正常进入欢迎页或交互界面。已有 GitHub HTTP MCP 配置重复初始化后仍能启动。
- [ ] T5-B：验证首次、再次及并发启动。等待时有提示，成功后能进入目标版本，正在运行的会话不受干扰。分别模拟等锁超时、复制超时和复制失败，确认不会复用半成品。
- [ ] T5-C：模拟平台包缺失和准备失败，核对警告、出厂版本、实参及一次回退。解除故障后下次启动重新使用自更新版。两个版本均失败时停止。让任务留下可计数的执行记录后再报错，确认任务只执行一次。取消和正常退出均不回退。

### Out of Scope · 非目标

不修改 Claude Code 本体，不展示供应商来源，不新增选模命令，不重做官方直连和现有故障处理策略。不改变 Codex 内嵌版本、用户凭据、权限策略或 MCP 托管方式。不覆盖用户的个人命令或配置，不对已经执行的任务自动重试。本批规格不包含发布、打标签或版本号变更。

### Further Notes · 验证与交付

本批承接 Workbench 2.2.2 的 D-20 与 D-16。b24 取代第 7 批 b23 的显示入口，保留去重与按序派发。b25 与 b21 的 MCP 配置修复分别验收。历史测试与独立实验仅供对照。交付时记录安装包版本及摘要、镜像标识、安装方式和脱敏证据，分项标记 PASS、FAIL 或 NOT RUN。

本地核对材料见[第 8 批技术裁定和代码依据](decisions.md)、[复核记录](owners/preview2-recheck.md)及[真机复测草案](HANDTEST-supplement.md)。

## 第 9 批 · b26 开发环境与启动诊断

来源为第 8 批复盘，主开发要求「全部落实」。基线 d8afd478。范围覆盖以下可验证行为。

- 主实施者与子代理开工时核对当前计划、集成分支和 HEAD，拒绝歧义或错位，保留用户修改。指引兼容不同 Harness 的独立 worktree。
- Bash、PowerShell 共用 PASS / PARTIAL / FAIL 与范围外 N/A。日常允许部分验证，发布缺项阻断。已提交、暂存、未暂存、未跟踪路径共同决定检查范围。
- Windows 提供 Docker Scoped、Full、Smoke 三入口。复用依赖，按当前工作树验证，保留用户索引和环境。
- Claude Code 或 cc-switch 改版触发原生默认模型、聚合去重、HTTP 派发和个人配置恢复契约复核。
- Codex 启动诊断默认关闭。显式开启后在项目挂载数据目录留下入口、等锁、复制、版本探测耗时、回退原因及最终运行版本。限制容量，拒写时仍能启动，不留任务文本、密钥或原始环境。
- 常驻指令只留关键边界和导航。通用基线、门禁和跨 Harness 经验在 version-cycle 独立迭代空间验证。
