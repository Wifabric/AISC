> 原日志 L1069–1168 · [时间线](../../DEVLOG.md)

# v2.1.12 收官（2026-09-19）

- **阶段收官，进入 v2.1.13**。用户裁定：软件未稳，v2.1.12 **保持 preview 不发
  final**（final 经明确要求再发）——v2.1.12-preview.1 维持在架即为阶段发布物。
- 阶段成果：provider 模板化 + codesome 专项（手测通过）、每模型思考等级 +
  压缩阈值、编辑删除链路健壮化（DB-only 舞步）、D-8 发布模型重构（preview
  渠道自动化发布链）、版本双轨规约、阶段开发流程规约（DEVELOP_WIKI §1.1）。
  详见下方 codesome 专项实施条目与 `docs/archive/2.1.12-dev-plans/`。
- 收官状态：develop 全绿（pytest 1297 / vitest / cargo / vendor 1516）；
  plans 归档 `docs/archive/2.1.12-dev-plans/`；转期清单固化于 todo
  v2.1.12 收官段（自更新端到端、旧卷迁移、r2 观察、Slurm 阻塞项等）。
- 版本切换：Workbench 线 2.1.12 → **2.1.13**（tauri.conf + package.json）；
  CLI 线 0.1.2.dev0 不变。

# D-8 发布模型重构裁定（2026-09-19）

- **背景**：用户实测 Workbench 自更新（A7）发现端到端从未成立——release 里的
  `-setup.exe` 是 artifact.yml 用 Inno 打的 **CLI 安装器**，Workbench NSIS
  （nsis-installer.yml 产物）从未附到 release；且双轨版本号使
  `version_gt(CLI 版本, Workbench 版本)` 恒假（0.1.x 永远 < 2.1.x）。
- **裁定（全文见 decisions.md D-8）**：①每个 release 附双安装器——CLI 包
  改名 `aisc-cli-<版本>-installer.exe`（让出 `-setup.exe` 后缀）+
  **Workbench NSIS** `AISC-Workbench-<版本>-setup.exe`（自带打包时最新
  CLI，装 UI 顺带装 CLI）；②**发布版本号以 Workbench 为准**（release tag
  = Workbench 版本线，自更新比较语义随之恢复）；③更新器资产匹配改
  「Workbench 前缀 + `-setup.exe` 后缀」双条件；④PyPI 解耦——CLI 版本
  发布走 pip 独立节奏，CLI tag 改 `cli-vX.Y.Z` 前缀（artifact.yml 只匹配
  `v*` 不误建 Release），pip 用户更新 CLI 后 `aisc update` 更镜像。
- 实施批已落地（09-19）：nsis-installer.yml v* tag 触发 + release-preview
  job（prerelease，AISC-Workbench-<tag>-setup.exe + sha256，notes 取
  docs/releases/<tag>.md）；update.rs preview 通道重写（资产匹配
  AISC-Workbench-* 前缀双条件，CLI 安装器永不匹配）；pypi-publish 接受
  cli-v 前缀 tag；aisc update 在线热换退役（重定向 pip/Workbench）。
  **首个 preview 已发布：v2.1.12-preview.1**（prerelease，双资产就位）。
  错发的 v0.1.0/v0.1.1 release 已删；陈旧远程分支清理被权限拦截，
  命令已交付用户执行。

# 2.1.12 codesome 专项实施（2026-09-18）

- **双模板 + 全局去预置**落地（D-1/D-2/D-6/D-7，分支 2.1.12-codesome-templates
  并入 develop）：preset 模块改为模板数据源（codesome 拆 v3/2in1，claude_env
  含官方核心三行、零模型键；S9a 端点分离；key_prefix/acquire_url 元数据；模型
  目录镜像 OpenAI 官方页 + codesome 文档 terra/sol）；迁移 v10 指纹清除历史
  预置行（6 个 retired id，用户行不动）；entrypoint seeding 退役、
  AISC_PRESET_PROVIDERS 退役。
- **provider 模板化 UI**：全链 `templates` op（CLI 子命令 → 应用层 → Rust
  `cc_switch_templates` → ipc/store，旧镜像回退静态清单）；添加 provider
  默认选中置顶的 codesome 模板、表单下「获取服务」直达（aff，无赞助字样）、
  行 ID 可编辑（slug+查重，支持 codesome-v3-lite/-max 多分组多实例）、key
  前缀醒目软 warn（不拦提交）、思考深度（codex `model_reasoning_effort`，
  替换硬编码 high）与压缩阈值（claude `CLAUDE_AUTO_COMPACT_*` / codex
  `model_auto_compact_token_limit`，预填 800k/900k，清空不启用）。
- **手测修复三轮（同日，均 CI 全绿）**：①获取服务 window.open 在 Tauri 内
  无效 → 接入 plugin-opener；②baseUrl 回补并响应式预填（清单异步到达后
  回填，手改后停手，切模板/切格式重新武装）；③端点跟随上游格式联动
  （anthropic→S9a 端点，openai 原生→OpenAI 侧基址；格式下拉成为权威值）；
  ④每模型思考等级多选（8 级枚举 + 默认深度，adapter 目录写手
  supported_reasoning_levels/default_reasoning_level 落盘，快照往返）；
  ⑤claude 压缩水位 150k→800k（1M 时代）。期间踩坑记录：tauri-build 在
  dev 实例运行时拷 sidecar 撞文件锁（关实例即过）；vendor 刷新两次漏跑
  （容器文件改动后必须 refresh——已两度被 bundle CI 拦截）。
- 官方事实（workflow 对抗验证后入档）：V3 端点 cc.codesome.ai（codex 原生
  /v1）、二合一 /api 与 /openai、`CLAUDE_CODE_ATTRIBUTION_HEADER=0` 为官方
  常见错误 #1、503→模型必须 gpt-5.6-terra、403→先查分组、倍率动态。
- 门禁：pytest 1292 passed / vitest ccswitch 19/19（panelLayout 9 失败为本机
  jsdom localStorage 环境问题，与改动无关，CI 全绿证实）/ cargo check ✓ /
  vendor 1516/1516 / 远程四流水线全绿（35341697xxx、35350491xxx、35353638xxx）。
- **手测结论：用户确认通过（2026-09-18）**——获取服务跳转、baseUrl 预填与
  联动、思考等级多选、压缩阈值均验证 OK。
- **手测修复轮二/三（09-19，CI 全绿，用户复测确认通过）**：①添加页拉模型
  requires --id——adapter 的 id 门先于 stdin 读取，重排后放行内联探测；
  ②「映射 1 个 /model 出来一堆」——S9 在线目录合并收敛为只填充空目录
  （映射表即契约）；③每模型思考等级 cc-switch 桌面版多选下拉（可搜索勾选
  + 默认等级自动）落位模型映射行内（首版误做成 provider 级字段已撤）；
  ④快照回显思考深度/压缩阈值（此前表单硬编码默认，存了看不见）；⑤编辑
  唯一 provider 报「无路可切」——去预置连带回归，舞步改 DB-only（删/建走
  数据库，尾部切换回写 live）；⑥上游 5.10.5 拒绝空配置 codex 行热切换
  （bearer 写入守卫空文本，上游源码实锤）——官方行保底最小合法配置
  `model = "gpt-5.2"`（插入/补写/创建种子三处一致）。踩坑：上游 codex
  热切换会把 live 配置（含密钥）写进切换目标行存储——任何借道上游切换的
  实现都会克隆用户配置（实测实锤后定案 DB-only 舞步）；`aisc build` 不带
  --events 会在后台无 TTY 时交互问 tag 直接 Cancelled；vendor 刷新两次
  漏跑均被 bundle CI 校验门拦截。手测污染容器已清理（default 克隆删除、
  official 复位）。

# 2.1.12 阶段开题裁决（2026-09-18）

- r1（provider 模板化）裁定 **D-1/D-2/D-3**：**纯静态 AISC 自有模板**路线——维持现有
  「添加时选预设」形态与清单（5 家含 codesome），否决上游 `--config-file` 委托混合路、
  不镜像上游内置；cc-switch 8 个返佣赞助商模板**完全不出现**（无开关），
  **codesome 为 AISC 自有赞助商例外**；存量卷一次性迁移（marker bump 去第三方行、
  保留 official 与用户行）。去预配置改造时统一模板清单事实源——
  前后端漂移实证：`CcSwitchUiTab.vue:111` 硬编码 4 项 vs 容器预配置 5 项（UI 缺 codesome）。
- r2（codex computer use）裁定 **D-4**：**暂不原生实施**，闭环转观察（上游
  openai/codex#20851 契约稳定为重启先决；路线三按 §12.1 永久否决不变）；
  文档补「用户自挂 MCP 浏览器服务器」尝鲜路径。
- 本阶段新增 **codesome 专项（D-5）**：系统性修配置问题（UI 添加列表缺失、历史
  预配置配置项错误、切换超时之 codesome 适配、显示异常；完整清单待用户开题补充）。
- 裁决日志：`docs/plans/2.1.12-dev-plans/decisions.md`（D-1~D-5）。
