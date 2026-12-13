# preview.6 真机验收 · 2026-12-13

<!-- acceptance
{"preview":6,"release_decision":"D-45","upgrade_decision":"D-46","upgrade_target":"E:/AISC Workbench","version":"2.2.2-preview.6","commit":"b9372dc9ae48da46064486a5696154992ec140e1",
 "sha256":"1e831e714f2fa3fc477d1cea4396d130938f7eb2f053cd13334f763ed5d1ad77","image_id":"sha256:8dbfd9c37599a446ba6e6f93923afab470414daed147e5ac54a6fb92e494464a",
 "recovery":"PENDING","legacy_reports":{
 "480cc7b48718f68fe2cee4c9bcd8a6dc5723c952405c424e27e2a4f904cb9891": "b9372dc9ae48da46064486a5696154992ec140e1",
 "10c9081f19463b49bf37a4016a6b0d58b379ee527cbf129ec9fd3f50ecf5dc83": "b9372dc9ae48da46064486a5696154992ec140e1",
 "5182d88898d7a3f8fc80311bf642877dcc6b510290130c150f81dcd1ba071b2f": "b9372dc9ae48da46064486a5696154992ec140e1",
 "b9c8108bb07957b9dcac10c0ed2159122fcff175d63e06e699036bb95102379b": "b9372dc9ae48da46064486a5696154992ec140e1",
 "a562d2cae0c4f25716a54ea56d22eb83c9f39afab3253be6de20d859bc005d0a": "b9372dc9ae48da46064486a5696154992ec140e1"
},"source":"PASS","release":"PASS","fresh":"NOT RUN","upgrade":"PASS",
 "automation":"PASS","intervention":"none","desktop":"PASS","manual":"NOT RUN","decision":"PENDING"}
-->

**BLOCKED · 待补验和主开发签收。** [D-45](decisions.md#D-45) · [D-46](decisions.md#D-46) · [U-25](decisions.md#U-25) · [第 14 批手测单](HANDTEST-supplement.md#b55) · [#151](https://github.com/Wifabric/AISC/issues/151)。保留 [preview.5 的原始失败](preview5.md)。

## 版本与环境

[PR #152](https://github.com/Wifabric/AISC/pull/152) 合入 develop，提交 b9372dc9ae48da46064486a5696154992ec140e1，标签 [v2.2.2-preview.6](https://github.com/Wifabric/AISC/releases/tag/v2.2.2-preview.6)。AISC-Workbench-2.2.2-preview.6-setup.exe 共 387807041 字节，SHA-256 为 1e831e714f2fa3fc477d1cea4396d130938f7eb2f053cd13334f763ed5d1ad77。安装包、配套摘要、Release 元数据与六份 CI 升级报告一致。

Codex 按主开发授权在 Windows 10 Pro 19045 执行，UTC+8，WebView2 133.0.3065.92，GTX 1660 驱动 32.0.15.6094，另有 OrayIddDriver 17.50.19.949，Docker Desktop 引擎 29.10.1。以下本地文件均相对集成树 .tools/checks/2.2.2-preview.6-49093349556/，原始报告和截图不入库。

| 环节 | 首测 | 证据与边界 |
|---|---|---|
| 源码 | PASS | 同提交发布门禁 .tools/gates/32aba2a6333d，Python 2130 通过 76 跳过，Rust 437 通过 2 忽略，前端 1094 通过。三条 push CI [Workbench](https://github.com/Wifabric/AISC/actions/runs/49092338730)、[CLI](https://github.com/Wifabric/AISC/actions/runs/49092338787)、[Linux/macOS](https://github.com/Wifabric/AISC/actions/runs/49092338722) 全绿 |
| 发布 | PASS | [NSIS 构建和发布](https://github.com/Wifabric/AISC/actions/runs/49093349556) 成功。本机等待时 TLS 中断，使用 -VerifyOnly 恢复核验，未重推标签 |
| 本机全新安装 | NOT RUN | 无独立干净 Windows 实例。CI 首装单计，未卸载日常版本 |
| 本机覆盖 | PASS | 18:03:33–18:10:33，before.json、install.json。preview.5 同目录静默升级退出 0，程序、注册表均为 preview.6，PATH 仍属安装器，DockerHint 为 rebuild_complete。两个工作区目录均早于升级，未进入个人工作区或逐文件比对 |
| 自动化 | PASS | first.json，preview.ps1 -Full 14/14，未干预。lifecycle.json 另测五轮重启、挂载策略、容器复用和持久标记通过，未在日常安装中注入回滚 |
| 界面交互 | PASS | dom、gl 各自 desktop.json、webview.json 和截图，五入口与供应商面板通过。hidden 为额外 DOM 隐藏窗口复测，通过 |
| 主开发手测 | NOT RUN | 无人工签收结论。未登录真实账号，未外发模型请求 |

## 安装矩阵

[CI 升级证据](https://github.com/Wifabric/AISC/actions/runs/49093349556/artifacts/16668501652)已留存为 windows-upgrade-acceptance.zip。六份报告共 62 步全部通过。以下列明每条已验证的范围，无修改候选包后的复测。

| 场景 | 首测及证据 | 剩余范围 |
|---|---|---|
| 全新 | CI 静默安装冒烟 PASS | 本机全流程 NOT RUN |
| 稳定版 | 2.2.1 升级 9 步 PASS，含数据、历史、供应商 SQLite 和窗口 | 同机未降级 |
| 前一预览 | 2.2.2-preview.5 升级 9 步 PASS，另有本机真实升级 | 本机此前移走过旧包，原工作区交互待验 |
| 历史残留 | CI main、platform、both 各 10 步 PASS，含 0.177.3 残留自动清理 | 本机升级前无旧包 |
| 同版重装 | CI 静默重复安装和 PATH 检查 PASS | 未在日常目录重复安装 |
| 用户文件 | CI 2.1.19 未知包阻止替换，用户样本保留 PASS | 同名篡改包和笔记完整人工矩阵待验 |
| 回滚 | CI 2.1.19 错误 43、44、45 均保留文件、用户数据和注册，旧版可启动，重试通过 | 限额卷空间不足待验 |
| 镜像 | 本机正常重建 PASS。隔离标签用安装版 CLI 注入构建失败，退出 6，旧镜像 84b21e647b29 可读标记。重试退出 0，新镜像 fb7fefa506ab 保持标记，见 image-qa | 未对日常引擎注入中断。独立引擎中安装后提示、取消、再启动和确认重试流程待验 |

日常镜像从 74b5d7b7f6507a52aa7a7598351eaeec5c8387a2990e813264ceba9c4a92d0dd 变为 8dbfd9c37599a446ba6e6f93923afab470414daed147e5ac54a6fb92e494464a，隔离试验后未变。

## 终端矩阵

可见窗口，1580×960，临时 WebView、数据根及工作区。表内为首屏 / 按键响应，单位为自各次启动起的毫秒数。核对实际渲染器、截图、方向键或 Bash 标记。两组均无页面错误，未发生 WebGL 回退。

| 入口 | DOM | WebGL |
|---|---|---|
| Codex 标签 | PASS 1668 / 2665 | PASS 1530 / 2555 |
| Bash 中 codex | PASS 275 / 1273 | PASS 268 / 1268 |
| Claude 标签 | PASS 1695 / 2710 | PASS 1860 / 2862 |
| Bash 中 claude | PASS 1601 / 2595 | PASS 1336 / 2345 |
| 普通 Bash | PASS 1751 / 2114 | PASS 1724 / 2067 |

## 持续输出及故障注入

仅在临时工作区使用 qa/ 中的本地探针副本自动操作已安装窗口，复用 stream.py、screen.mjs 和原有写入故障注入。recovery-dom、recovery-gl 的 qa.json、desktop.json 与截图单独保留。两组均 PENDING，不代替人工签收。

| 实际模式 | 初始 → 自动恢复 → 手动重载 → QA-END 的 step | 持续失败与关闭 |
|---|---|---|
| DOM | 21 → 140 → 340 → 341 | 故障命中 1、2、2，5 个终端减少为 4 个 |
| WebGL | 20 → 140 → 343 → 345 | 故障命中 1、2、2，5 个终端减少为 4 个 |

两组 sid、pid、会话摘要保持连续，按键计数 1、2、3，ANSI 与私有查询应答始终各 1。持续失败等候超过 15 秒，显示三项操作，手动重载和关闭成功。已发送滚轮和页面缩放操作，未证明回看起点。隔离剪贴板拦截未生效，未点击复制，真实系统剪贴板和诊断脱敏待专用环境验证。以上无产品文件、配置或依赖干预。
