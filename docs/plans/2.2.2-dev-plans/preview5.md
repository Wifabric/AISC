# preview.5 真机验收 · 2026-12-13

<!-- acceptance
{"preview":5,"source":"PASS","release":"PASS","fresh":"NOT RUN","upgrade":"FAIL",
 "automation":"PASS","intervention":"files","desktop":"FAIL","manual":"NOT RUN","decision":"PENDING"}
-->

全新安装指同机完整手测，隔离解包和 CI 冒烟单独计。自动化结果为移出文件后复测。

**未通过，#141 待验。** [D-36](decisions.md#D-36) 和 [D-37](decisions.md#D-37) 已执行。以下两项反馈待主开发裁定，未开下一批。

## U-23 · 从 preview.4 覆盖升级后离线包校验失败

Windows 本机 14:18–14:24（UTC+8），安装前 Workbench 与受管容器已停止。同目录静默安装退出 0，注册表与 Workbench 均为 2.2.2-preview.5，CLI 和 Bundle 均为 0.3.2。两个原工作区目录均保留，未逐文件比对。super-claude:latest 从 e91ffbfc5738 重建为 sha256:74b5d7b7f6507a52aa7a7598351eaeec5c8387a2990e813264ceba9c4a92d0dd。

首次运行 scripts/acceptance/preview.ps1 -Full 在校验安装目录时退出，14 项均未执行。独立执行 packaging/artifact.py verify --bundle 指向安装目录的 aisc-bundle，报 npm preset stale or unexpected。container/downloads 中多出 codex-0.177.3.tgz 和 codex-linux-x64-0.177.3-linux-x64.tgz。两者均符合旧版 npm SHA-512，未包含在新安装器中。

仅在本机将这两个文件移出安装目录留存，复核摘要后校验通过。完整复测 **14/14 PASS**，未运行 0 项。此操作没有改变已发布的安装器，其他用户升级仍可能遇到。后续需在保留旧包的安装目录复现，验证无需手工处理即可通过校验。

独立解包时长路径下有 XSD 文件缺失提示，同份安装包换短目录提取 632 个文件后校验通过。隔离镜像 sha256:a6d58c4952e25023f71dd1314ebf1918dde6395a442bdbb455824fdd41a9d653 亦通过 14/14。

## U-24 · 桌面 Codex 双入口未显示交互页

安装版 Workbench 使用隔离的数据根、WebView2 和合成工作区，以隐藏窗口启动，1580×960，五项预检通过。Codex 标签选择「官方账号登录（进入 TUI）」仅见快捷提示和光标，Bash 输入 codex 回车仅见光标。超过 30 秒仍未出现欢迎或交互页。容器中同时存在两个 codex 进程。WebView 两次报 `ReferenceError: n is not defined at Nee.requestMode (index-f_tPmQfW.js:642:103744)`。尚未确认异常与空白的因果关系。未看到原 GitHub MCP stdio 报错。

需在普通可见窗口对照两入口，分辨窗口状态、终端显示和 CLI 输出。已关闭测试工作区并清理测试运行时。截图 codex-30s.png、bash-30s.png 和控制台日志仅留本地。

## [工单 08](owners/b47.evidence.md) 覆盖范围

随镜像验证 Codex 0.177.4、Claude 2.1.346、cc-switch 5.13.0。本地保留 upgrade.json、isolated-full.json、installed-full.json 和 installed-retest.json。

| 项目 | 实测结果 | 未签收部分 |
|---|---|---|
| U-19 | 双端全新默认官方直连，仅直连和路由。Bash 标签阻止 Claude 切模式。关闭标签后双端空路由提示手动启用，官方禁用，可回直连。Codex 刷新列表及官方重选确认后取消已测。 | 24 格布局仅自动化覆盖。未用真实账号验证重新登录、凭据保留和全部标签组合。 |
| U-20 | 隔离安装包 CLI 实测 socket 开→关→关→开→开，容器前缀 fd336863f18f → 9ab02d5e2b23 → 同前 → f08e4c1615c8 → 同前。挂载检测和 docker ps 随开关返回 0/1。策略变化才提示重建及可写层风险，1.5 CPU、2 GiB 和标记保留。 | 失败注入只做过源码测试，未验证安装版回滚。 |
| U-21 | 安装镜像 tmux 两入口通过出厂和删除默认项后残留 MCP 用例，重同步、恢复及自定义和禁用保护通过。锁和复制超时约 120 秒，分别返回 71、72。 | 桌面双入口见 U-24。 |
| U-22 | 本地模拟上游，双端原生代理 A→B→C、全失败、原生 /model 与实际请求通过。手选 B 后优先 A，命中 A/model-A。C 留空时 Claude 命中 C/claude-haiku-4-5，Codex 命中 C/model-X。全新、隐式、单项、空名单两轮冷启动通过，空名单零请求。 | 未连接真实外部供应商，未完成桌面端全流程。 |

## 发布证据

[PR #142](https://github.com/Wifabric/AISC/pull/142) 更新 Codex 后 [CI 通过](https://github.com/Wifabric/AISC/actions/runs/49072204202)。develop 与 v2.2.2-preview.5 同为 `c07fe4b7037d0531b0a8c7ee793a2f05627c069d`。[Workbench](https://github.com/Wifabric/AISC/actions/runs/49072424850)、[CLI](https://github.com/Wifabric/AISC/actions/runs/49072424877)、[Linux/macOS](https://github.com/Wifabric/AISC/actions/runs/49072424795) 均通过。发布门禁 30ed7d00d4fe PASS，Python 2103 通过、76 跳过，Rust 437 通过、2 忽略，Vitest 1080 通过。

第四次 [CI 预览构建](https://github.com/Wifabric/AISC/actions/runs/49073238588) 通过，含 Windows 静默安装、PATH 保留和 2.1.19 升级冒烟。[preview.5 安装器](https://github.com/Wifabric/AISC/releases/tag/v2.2.2-preview.5) SHA-256 核对一致，`7e8ad8c6f6c3a38482557bef6a2f796bd534362f303dab52bde52d1ee1309d48`。

## R1–R7 工具复核 · 2026-12-13

复测仍使用上文移出旧包后的安装目录，未更换安装器。用安装目录的隔离副本重新放入两个旧包，实际校验器退出 1，结构化报告准确列出两个相对路径。未执行新一轮覆盖安装。

按[安装版验收入口](../../../scripts/acceptance/README.md) 复核。首次探针存在面板加载时序、窄窗口及清理问题，修订后复测。可见窗口以 1580×960、DOM 渲染运行，面板及两个 Claude 入口均通过首屏和方向键检查。两个 Codex 入口均超时并报 Nee.requestMode 的 ReferenceError。Bash 读取到 0 个字符，Codex 标签有 163 个字符但未出现交互首屏。此前隐藏启动测试的同一异常也出现两次。尚未证明因果关系。可见窗口报告与原自动化报告汇总为 BLOCKED。

安装版 CLI 生命周期复测五轮通过，容器 ID 前缀依次 f3e3502ad78c、15f089111ed4、15f089111ed4、4e6ea2f99a58、4e6ea2f99a58。未补做安装版回滚故障注入。新增 CI 矩阵待后续已授权标签运行。未开启新批次。
