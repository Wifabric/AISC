# AISC 术语表

本表定义 AISC 项目使用的领域语言；只解释概念，不承载流程或实现细节。

## 产物线

**Workbench**：桌面端应用（Tauri + Vue），主线产物，发布为 Windows 安装器。
_Avoid_: 桌面端、客户端、GUI

**CLI**：命令行工具（Python 包 aisc-cli），独立定版，发布到 PyPI。
_Avoid_: 命令行、终端工具

**内嵌软件**：随安装包与工作区容器镜像一起分发、随安装包版本联动的第三方工具（Claude Code、Codex、cc-switch、mihomo、yazi、zsh 等）。
_Avoid_: 内置工具、捆绑依赖

## 运行时概念

**工作区（workspace）**：引擎会话运行的工作目录，保存 Provider 配置与运行状态。
_Avoid_: 目录、项目

**引擎（engine）**：Claude、Codex、Bash 三种会话类型。
_Avoid_: 会话、模型

**供应商**：配置实例：品牌 + 凭据 + 可编辑名；官方订阅与第三方同权（UI/候选层），但官方供应商仅直连、不参与路由/聚合。
_Avoid_: Provider、渠道

**集合（collection）**：工作记录的分组。
_Avoid_: 分组、分类

**覆盖升级**：安装器覆盖旧版本安装，保留原工作区数据与配置。
_Avoid_: 升级、更新

**机器标识**：工作区身份里区分机器的维度——同一路径在不同机器上属于不同工作区；由自动机器标识与可编辑机器名共同构成。
_Avoid_: host、设备名

## 反馈与交付

**反馈站**：用户问题与需求收集站点（Wifabric/aisc-issues-feedback，文件式存储）。
_Avoid_: 反馈、issue、工单

**统一 Preview**：把多来源输入合并到一个预览版本做验收。
_Avoid_: 预览、候选版

## 网络与代理

**容器代理（container proxy）**：容器内运行的 mihomo 代理实例。以 `network=proxy` 启动并导入订阅后 mihomo 运行、产出代理组；未导入订阅或未以 `network=proxy` 启动时 mihomo 不运行、无可用代理组，面板显示「未打开容器代理」空态（信号：`groupNames` 为空）。
_Avoid_: 代理容器、系统代理（另一词条，http_proxy 开关）

**出站模式（outbound mode）**：mihomo `mode`，规则（rule）/全局（global）/直连（direct）三选一，决定流量按规则路由还是全走单一出口。默认 rule。
_Avoid_: 模式、代理模式（与「系统代理」混淆）

**代理组（proxy group）**：mihomo 的 Selector 组（如 GLOBAL / SELECT / PROXY），一组可切换的节点；在组内选节点即切换该组的当前出口。
_Avoid_: 分组（与「集合 collection」混淆）、节点组

**系统代理（system proxy）**：容器内 `http_proxy`/`https_proxy` 开关，让 claude/codex CLI 显式走 mihomo 的 mixed-port。区别于 TUN。
_Avoid_: 宿主代理、Windows 代理

**TUN**：mihomo 设备级透明代理（`tun.enable`），不要求应用显式设代理。区别于「系统代理」。

**出站模式·全局 ≠ 代理组 GLOBAL**：前者是 `mode=global` 的「全局」；后者是 mihomo 内置代理组名 GLOBAL。二者不是一回事，UI 与文档不得混用。

**生效策略组（active proxy group）**：当前出站模式下实际生效的代理组（`mode=global` 时即 GLOBAL 组）。面板应可直接点选该组本身，不只点选组内节点。
_Avoid_: 当前组、活动组

**代理可用（proxy-usable）**：MCP/插件/技能下载与镜像构建必须能**经代理**走通，断代理即失败；代理是传输路径，不是可选项。
_Avoid_: 代理兼容（门槛更低：仅要求开代理不报错、允许绕过直连）

## 扩展市场

**内置模块**：扩展市场预置、默认可用的模块（如科研基础、开发基础）。
_Avoid_: 基础模块、系统模块

**内置成员**：内置模块里的单个条目（如单个 skill）；可单独移除，不连坐整个模块。
_Avoid_: 内置项

**卸载**：从本地移除某模块/成员，之后可从扩展市场重新安装（区别于「禁用/隐藏」）。
_Avoid_: 禁用、隐藏

**cc-switch 管理文件夹**：cc-switch 管理 Claude/Codex 技能、MCP、插件的目录，扩展市场「打开文件夹」按钮指向它；对它的增删改是同步到 Claude/Codex 的唯一事实源。
_Avoid_: 技能目录、扩展文件夹
