# preview.7 安装版验收 · 2026-12-13 至 14 日（UTC+8）

<!-- acceptance
{"preview":7,"release_decision":"D-52","upgrade_decision":"D-53","upgrade_target":"E:/AISC Workbench","version":"2.2.2-preview.7","commit":"e844fef080e930ab508099075c5c38dd5fe27597",
"sha256":"49225c4bc93e67f7592c85af651ac63fff8963d531f8a82e3e6c2832253b82bf","image_id":"sha256:a0fc3329d351bf035af4b269356a7fc523a0b512a2ba616de1391d4bbf03608d",
"source":"PASS","release":"PASS","fresh":"NOT RUN","upgrade":"PASS","automation":"PASS","intervention":"none","desktop":"PASS","recovery":"FAIL","manual":"PASS","decision":"ACCEPTED","decision_id":"D-54",
"close_decision":"D-55","waivers":{"fresh":"D-58","recovery":"D-59"},
"report_sha256":[
  "0cabcedaeec96dede5c21852119a4f9255296e7c69fca7d0a254466ef7ce0542",
  "639dc40fa3c6de654a5076814b4746d9449febeb71156580706aad0159e9d39f",
  "7902129bdc3bafa415de89c94983767dfde2340eca83f48c834d32003c92ae07",
  "e12aeacc6d1bf204cf50659e9a7994e3181f56db79310b02e4ddee59191449fb",
  "fe09fa74457886337e999416c8c573dcecc67424d26e3c969cf2d84a3593faa3"
]}
-->

**ACCEPTED**（[本机首装 NOT RUN](decisions.md#D-58)、[终端恢复 FAIL](decisions.md#D-59) 逐项豁免） · [主开发已签收](decisions.md#D-54) · [收尾裁定](decisions.md#D-55) · [发布授权](decisions.md#D-52) · [升级边界](decisions.md#D-53) · [验收工单 #160](https://github.com/Wifabric/AISC/issues/160) · [上一轮](preview6.md)

第 15 批已合入 [PR #161](https://github.com/Wifabric/AISC/pull/161)。[预发布安装器](https://github.com/Wifabric/AISC/releases/tag/v2.2.2-preview.7) 共 387810536 字节。清单中的 SHA-256 与发布元数据、配套摘要、本机安装器及六份升级报告一致。原始文件位于本机集成树 `.tools/checks/2.2.2-preview.7-49126771392/`。脚本和故障注入只使用临时工作区及测试数据，未改候选包和日常工作区配置。

## 发布与安装

| 项目 | 首测 | 证据与边界 |
|---|---|---|
| 源码 | PASS | 同提交发布门禁 adee9e3f7370。Python 2159 通过、76 跳过，Rust 437 通过、2 忽略，Vitest 1104 通过。依赖、构建、布局、真实派发与重启通过。 |
| develop CI | PASS | [Workbench](https://github.com/Wifabric/AISC/actions/runs/49125560722)、[CLI](https://github.com/Wifabric/AISC/actions/runs/49125560507)、[Linux/macOS](https://github.com/Wifabric/AISC/actions/runs/49125560594) 均在推送标签前通过。 |
| 安装器 | PASS | [NSIS](https://github.com/Wifabric/AISC/actions/runs/49126771392) 首装、重装、升级与发布通过。[升级证据](https://github.com/Wifabric/AISC/actions/runs/49126771392/artifacts/16683041048)共 62/62 步，含 2.1.19、2.2.1、preview.6 及 preview.5 三组离线包残留场景。 |
| 本机全新安装 | NOT RUN | 无独立干净 Windows，CI 首装另计。 |
| 本机升级 | PASS | Windows 10 Pro 19045，Docker 29.10.1。12 月 13 日 23:53:17 至 14 日 00:01:16，preview.6 原位静默覆盖退出 0，程序、注册表均为 preview.7，PATH 归属保留，镜像重建完成。见 before.json、install.json。未逐文件校验个人数据。 |
| 安装版全量 | PASS | first.json 首次 14/14，含默认及手动 Codex、MCP、锁与复制失败回退、双端真实 CLI、四种冷启动。lifecycle.json 五轮重启与持久性检查通过。 |
| 主开发手测 | PASS | 12 月 14 日签收。按 [D-56](decisions.md#D-56) 转出 U-28，按 [D-57](decisions.md#D-57) 保留恢复失败和未覆盖项，后续补验。 |

## 面板与实收

安装版可见 WebView2 使用独立临时数据根。通过面板操作真实 IPC、容器与 cc-switch，在同一隔离工作区对两个引擎各配置三家本地模拟上游。按 CLI 实际配置向回环地址发请求并核对接收方。真实 CLI 流式连续性另见 first.json。只使用合成登录标记，不使用个人凭据。

- U-26 的中英文记录见 panel-zh6、panel-en2。两端排序 ABC 首选 A，模拟首家和前两家失败后实收分别为 AB、ABC。禁用 A 后实收到 B，重新启用并重排 BAC 后仍到 B。两端同时可用。
- 旧端口且有 Bash 标签时，面板调整为 ABC 并重试，状态保持 waiting_tabs，旧队列实收到 B。关闭面板再关最后标签，Claude 自动恢复至 A。隔离占用 Codex 目标端口时，回滚后实收仍到 B，重试余额从 3 耗尽至 0，释放占用后点击重试，实收到 A。期间另一端请求抽检正常。
- U-27 徽标、按钮、三个入口提示、顶部只刷列表、第三方重新应用、官方取消和 Codex 确认通过。**Claude 首次确认失败**，见 [U-28](decisions.md#U-28)。面板联验整体未通过。
- 首次探针未处理默认 Bash 和 Windows 确认框，早期排序使用固定等待，未等排序完成就断言。panel-zh 至 panel-zh5 原始报告保留。后续只调整临时探针，在新隔离根中按按钮文字和实际顺序复核。英文探针首轮缺少语言配置版本，panel-en2 已更正。未对安装器、本机安装或工作区作修复。

- panel-zh7 使用全新默认配置复验。保留 Bash 标签时，两端均禁止切换模式和禁用最后一家，仍可启停其他供应商。Claude 端口占用回滚后释放端口，自动重试成功。Codex 耗尽三次再手动恢复成功。panel-en2 和 panel-zh7 均复现 Claude 首次确认标记仍在，第二次消失。
- 未用真实账号登录。分屏、后台、保留已退出标签、第二工作区连续请求、真实安装版回滚核验自身失败的交互，以及全部组合的双语逐项人工签收尚未覆盖。隔离容器回放不能代替这些入口。

## 终端与恢复

可见 DOM 和 WebGL 的 desktop.json 各 6 项 PASS。供应商面板及下列十组终端均显示内容，输入响应符合 30 秒要求，已复核 matrix.jpg。单位为从启动到响应的毫秒数。

| 入口 | DOM | WebGL |
|---|---:|---:|
| Bash 启动 Codex | 1255 | 1261 |
| Codex 标签 | 2416 | 2435 |
| Bash 启动 Claude | 2332 | 2047 |
| Claude 标签 | 2740 | 2551 |
| 普通 Bash | 1890 | 2015 |

recovery-dom 和 recovery-gl 首测均 FAIL。两份 exercise.json 中任务身份未变，按键计数为 1、1、2、3、3，协议应答各一次，自动恢复、手动恢复、结束和关页均有记录。两端 scroll=true、bottom=false，恢复脚本最终断言失败。系统剪贴板未测。

[U-29](decisions.md#U-29) 的独立观测保存在 scroll-DOM、scroll-WebGL 和 many-DOM、many-WebGL。仅改测试输入与取样，无产品干预。对照证明能够滚到底，不能据此改写原报告。未在日常环境做安装失败注入。
