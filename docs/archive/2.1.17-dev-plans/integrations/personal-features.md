# 2.1.17 个人功能整合记录

日期：2026-11-02。用户明确要求将已有个人功能直接合入独立的 2.1.17 副本；2.1.18 更新计划只包含四条反馈。本文件是实际整合记录，不是未来版本排期。

## 来源与合入方式

- 正式基线：Workbench `v2.1.17`，`bf95ce0aa9eaca0439b52679f97b91c46a25adeb`；CLI `0.1.10`。
- 当前工作分支 `codex/2.1.17-personal-integration` 从 develop `1d26f237206ef27dd263df6725e27383b3848174` 切出，该起点仅比正式基线多收口账本。
- 用户公开功能来源：[codex/topic-workshop-isaacgao](https://github.com/Wifabric/AISC/tree/codex/topic-workshop-isaacgao)，原作者 `isaacgao4396`，提交 `0ba638cf0b3cd179c5a9f54c86590d4ef6bff96c`。
- 采用包含后续主标签改动的本地来源 `66404c7241b022b47e0f383294d21a570947e4f4`，功能提交包括 `7660f30d`、`8bf37cfb`；不是只取旧远程侧栏版本。
- 用 Git 三方合并结果整合功能文件，公共祖先 `6c4fbb2afe9d2660aa3d81a882c77246aca6d8c8`。解开 Rust 模块声明和双语文件空行冲突，避免重复声明 work_record；保留正式版后来加入的会话恢复/fork、文件管理、扩展和安装器修复。
- 导入 46 个功能/相关测试/打包/README 文件；另复用来源中两份 Windows 测试夹具的 Git 安装路径/超时修正，用于本机回归。未整份覆盖旧源文件，未导入旧阶段 todo/devlog 或把旧阶段验收写成本次通过。

## 已合入能力

- 内置 topic-workshop skill 0.3.2、主题创建/激活/检查、资料引用与版本副本。
- 普通 Claude/Codex 主题会话的背景加载、对外消息同步、修订事件、迭代记录与手册/进度/成果/过程阅读。
- 主题主标签、标签菜单/扩展/会话横幅入口、独立于 PTY 的工作区运行时状态；沿用用户后续主标签形态。
- CLI / serve / Rust IPC / Pinia / Vue 调用链；Python package-data、冻结 CLI 与 bundle 的主题资源打包。
- README 中的主题使用说明与 CLI 命令入口。

用户原目录的未提交 README/WIKI 改版稿、个人主题、实际会话、output/tmp、Word 演示及安装备份均未复制或改动。按用户既有上传要求，新增主题测试文件/用例、内联测试与本地测试环境修正仅留本机；PR 只适配原有菜单测试的一处数量断言（3 → 4），不新增公开测试用例。个人示例改为通用占位说明，作者使用已确认的 GitHub noreply 身份。

## 验证

| 检查 | 本次结果 |
| --- | --- |
| Python 主题/会话/serve 定向 | 153 passed，15 subtests passed |
| 前端全量 | 首轮 875 passed / 1 failed；唯一失败为新 clone 缺少 Python 入口；创建项目 venv 后该项 1 passed。合计 876 项覆盖通过，不称作一次全量全绿 |
| 前端生产构建 | vue-tsc 与 Vite PASS；保留既有包体积警告 |
| Rust 全量 lib tests | 首轮 415 passed / 1 failed / 2 ignored；唯一失败为沙箱无法启动 Python，配置项目解释器后该项 1 passed。合计 416 项覆盖通过 |
| Workbench 编译 | `cargo build --offline --locked` PASS，未运行安装器 |
| 冻结 CLI | PyInstaller 构建 PASS；9 个真实 CLI 命令冒烟 PASS，主题副本 9 个技能资源逐字节对照源码通过 |
| Bundle stage/verify | 首轮缺少 clone 不携带的 yazi 目标资产；按原锁定版本和 SHA256 补齐后 stage/verify PASS，未升级运行依赖 |
| Python 全量 | 首轮 1734 passed / 27 failed / 55 skipped，212 subtests passed；Git 路径/进程级仓库信任等环境修正后，仅复测失败项，27 passed。合计 1761 项覆盖通过，55 skipped；不称作一次全量全绿 |
| 文档与范围 | 仓库文档检查 39 passed；反馈计划 21 个文件、38 处相对链接及六批需求/手测/todo 对应通过；diff whitespace 检查通过 |
| 用户客户端检查 | 2026-11-02：启动此副本的 Workbench 并显式选择配套 CLI；用户反馈“没有问题了，可以提交 pr 了”，授权提交 PR |
| agent CU / 真实模型 / Remote | agent 窗口截图因 Computer Use 审批超时未完成；真实模型与 Remote 未补测。用户检查不冒充这些项目的自动化 PASS |

验收日志留在维护者本机：`python-full.log`、`python-retry.log`、`frontend-test.log`、`frontend-build.log`、`rust-test.log`、`rust-retry.log`、`workbench-build.log`、`cli-build.log`、`frozen-smoke.json`，不随 PR 上传。表中数量包含本地扩展回归，远端 CI 的公开测试数量会较少。源目录只用于读取功能提交和已有工具，产物与测试数据均写到新副本或独立测试目录。

Workbench/CLI 版本号仍为 2.1.17 / 0.1.10；这是含个人功能的整合分支，不等同于官方 tag 的原始文件。用户已授权提交到 develop 的 PR；未授权合并 PR 或发布版本，也未替换已安装应用。四条反馈仍仅在 [2.1.18 计划](../../2.1.18-dev-plans/README.md) 中待确认实施。

范围核对：版本文件以及大小写重命名、工作记录右键菜单、磁盘设置界面、推荐目录等四条反馈的主要实现文件均未更改。本次源码改动仅为用户功能整合及来源中已有的测试环境兼容修正。
