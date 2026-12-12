# Workbench 2.2.2-preview.4 真机复测

2026-12-13，上海时间。第 12 批，D-23。保留 preview.3 本地包 T5-A 的失败。此处记录本次单机复测，不替代主开发交付确认。

## 版本与来源

- [PR #132](https://github.com/Wifabric/AISC/pull/132) 合入 develop，提交 ab8dad194961b1769b37b725f73b4b1bd8679ac4，树与 [PR 末次 CI](https://github.com/Wifabric/AISC/actions/runs/49024229886) 的 7ecdf80a 相同。develop 同提交 [Workbench](https://github.com/Wifabric/AISC/actions/runs/49024813305)、[CLI](https://github.com/Wifabric/AISC/actions/runs/49024813275)、[Linux/macOS](https://github.com/Wifabric/AISC/actions/runs/49024813263) 均 success 后推送标签 v2.2.2-preview.4。标签解析至该提交。
- [NSIS 构建和发布](https://github.com/Wifabric/AISC/actions/runs/49025801520) success。[GitHub 预发布](https://github.com/Wifabric/AISC/releases/tag/v2.2.2-preview.4) 的 AISC-Workbench-2.2.2-preview.4-setup.exe 下载到本机，Get-FileHash SHA-256 与随附 .sha256 一致，均为 d00ef530288584fb8c15a5856fadfc43b82079937467c7830093663167fe44a9。
- PASS · CI Windows 2022 新装、PATH、保留测试及官方 2.1.19 升级启动。NOT RUN · 本机全新安装和新装后全套交互，保留原安装用于升级，未提供第二台干净 Windows。
- PASS · Windows x64 本机 05:23:36–05:29:27 从本地 preview.3 静默覆盖，退出 0。注册表 DisplayVersion、主程序 ProductVersion 与[关于页](evidence/preview4/about.jpg) 均为 2.2.2-preview.4，CLI / Bundle 0.3.2。packaging/artifact.py verify 返回 VERIFICATION: PASSED。对照 develop 的 Git blob，三个包装器或代理入口和三个 Python 模块均匹配。
- [启动预检](evidence/preview4/preflight.jpg)五项通过。Docker Desktop Server 29.10.1。super-claude:latest 从 6f9ce72da435 重建为 sha256:eb7bc44786f146eb2450953cacc32940812236c272fd4174adeaf4f0d34b6d1c。关于页工作站镜像字段显示未知，此处以 docker image inspect 为准。

## 供应商与会话

使用独立数据根和临时工作区。只使用合成配置。QA1–3 是容器内回环 HTTP 上游。通过已安装 CLI 新增供应商，桌面操作模式和顺序，向工作区生产代理 /v1/messages 发送 qa-common，核对每次实际接收方。另在新镜像以安装目录的 container、config 只读挂载运行隔离回归，复用工单夹具。首次漏挂 config/versions.env 导致版本用例失败，补挂后 110 通过、1 跳过、13 子测试通过。跳过的通知来源用例在两种模式分别启用并通过。

| 项目 | 结果 | 实际观察与边界 |
|---|---|---|
| T3-F | PASS | 保留一个 Bash 标签，三种模式六个方向及手动切换、启停均[提示先关全部会话](evidence/preview4/guard.jpg)，原标签及模式保留。清空后[切回直连](evidence/preview4/direct.jpg)、切换 QA1、转路由和聚合成功。 |
| T3-G | PASS | 路由实际收到 1、1→2、1→2→3，成功均 HTTP 200。全 503 时各收到一次，客户端 400，恢复后只到 1。带标签上移 QA2，下一请求只到 2。聚合同 ID 依次验证 2、2→1、2→1→3。停用 QA2 后只到 1，重新启用后只到 2。 |
| T3-I | PASS | [路由](evidence/preview4/toast.jpg)、[聚合](evidence/preview4/aggregate2.jpg)在真实桌面自动提示后消失。日志仅见引擎、模式、尝试次数 2 或 3 等诊断信息。安装 CLI 两次 pending 仅首次为真。取消及断开无成功提示由隔离回归覆盖。 |
| T3-H | PASS | 读安装包代理，在隔离 Docker 运行 6 组生产时限测试。仅延长客户端时限和模拟上游延迟，保留产品常量。两模式均验证及时接通、出站延迟 12 秒时转 B。持续心跳在 120.19 / 120.18 秒转 B。输出后空闲测试含成功对照合计 601.25 / 601.26 秒，收到超时，不重放。 |
| T3-B、J | PASS | 隔离新镜像真实 Claude 原生 /model 六次选模，独有 ID 不变，共同 ID 随顺序切换。两种模式在途重排旧请求 A→B、新请求 C，另验输出不中断与取消。使用模拟目录和上游，未连接付费服务。 |
| T3-A、C、D、E 完整矩阵 | NOT RUN | 默认模型优先、同一会话刷新、直连恢复、旧命令迁移及个人选项保护的定向回归通过。尚缺新旧会话完整角色字段、全新安装和独立旧版迁移的逐项人工核对。 |
| 供应商卡片可读性 | FAIL | [默认侧栏截图](evidence/preview4/route.jpg)。路由和聚合下三个同首字母供应商名称不可见，最大化后仍遮挡。已启用行按钮仍为「启用」，点击实际停用。下方仍说明只由当前一家处理，与实际自动回退不符。见 U-19。 |

## Codex 与工具链

- T5 PASS · 实际镜像返回 Codex 0.177.3、Claude Code 2.1.346、cc-switch 5.13.0、zsh 5.9.2、Yazi 26.9.1、Mihomo v1.19.33。隔离运行中出现 arg0 临时目录跨设备清理警告，未阻断启动。
- T5-A 进程入口 PASS · 同一缺 type、空 command 配置在旧镜像复现 url is not supported for stdio。新镜像中 AISC_AGENT=codex 及 Bash 手动启动各两次，tmux 伪终端约 0.52 秒出现欢迎页。另用真实 cc-switch 旧记录复现错误，包装器同步两次、切换 codex-official、重启 Docker 容器及启动 daemon 后双入口再验。仅保留 type、url、bearer_token_env_var，认证变量及官方地址正确。NOT RUN · 未在 Windows 图形内自动操作 Codex CLI，未读取个人工作区配置。
- T1、T2、T6 本包完整复验 NOT RUN · 未具备第二台主机或授权测试账号，本次未重复之前的 成员卸载重装测试。历史结果见[原清单](HANDTEST.md)，交付前由主开发补验或明确裁定范围。

- T5-B、C 受控故障 PASS · 独立容器使用安装包中的 Codex 和项目自更新包，真实占锁 120006 ms 后 fallback-lock 71，模拟复制阻塞 120007 ms 后 fallback-copy 72。每个容器调用出厂版一次，故障解除后 manual 和 workbench 均 exec-update 0.177.3。缺包、取消、已执行任务失败不重放由 CodexProjectMountUpdateShadowTests 验证。NOT RUN · 旧个人会话延续及超时回退后的图形首屏，本次计数使用 --version。
- T5-D PASS · 本机独立项目默认不产生日志，开启 AISC_CODEX_DIAGNOSTICS 后两入口记录版本、阶段和时间。移除并重建后日志仍为 655 字节，小于 64 KiB。故障原因见上述两组记录。

## T4 · 同一容器重启后挂载未撤销

- PASS · 本机安装的 CLI 创建独立 project 工作区。默认状态容器内 docker --version 为 20.10.24+dfsg1，docker ps 可见该容器。
- FAIL · 工作区 config.json 中 defaults.mount_docker_sock 改为 false，config effective 返回 false，来源 workspace。运行 runtime stop 后 runtime restart，均退出 0，容器仍为 197f1b3cc741。test -S /var/run/docker.sock 仍成立，docker ps 退出 0。与 D-22 关闭时不挂载的验收判据不符。该命令当前按原配置启动旧容器，见 src/aisc/application/runtime.py 的 restart_runtime。未据此推断其他启动路径。
- PASS · 停止并移除该隔离测试运行时，在同一工作区重新 runtime start 后 ID 变为 3e3d397d4382。无 socket，docker ps 退出 1。测试运行时已清理。处理见 U-20，原容器 restart 的 FAIL 保留。
