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

### U-19 · 2026-12-13 批次前复测

Windows Node 22.24.0，Chromium，借用 b37 的 providerLayout.html 夹具，Vite 在内存中从 v2.2.2-preview.4 加载 CcSwitchUiTab、ProviderCard、ModelRoutingSettings 和中英文词条。中文 Claude 模拟数据，五家供应商，Tauri IPC 模拟。补充此前安装版手测，不代表本轮重跑桌面端。

- 路由、聚合结果一致。800×600 窗口下 240、320 px 侧栏和 1920×1080 下 320 px 侧栏，五个名称 clientWidth 全为 0，三张卡片出现元素重叠。同一大窗口改为 600 px 侧栏，五个名称均可见，无重叠。ProviderCard 的排序、图标和操作区同排且不收缩，名称区最小宽度为零。
- 宽侧栏分别点击已启用和未启用项，均显示「启用」「设为当前供应商」，页脚描述单家直连。模拟 IPC 分别收到 eligibility 的 disabled 和 enabled。toggleCandidate 按原状态取反，按钮和提示未按模式和状态变化。
- 建议保留现有交互、排序与标签守卫，窄栏换行，长名省略并提供完整提示，按钮显示下一动作，提示按模式区分。已有 b37 分支证据单列，待主开发澄清和裁定。

## T4 · 同一容器重启后挂载未撤销

- PASS · 本机安装的 CLI 创建独立 project 工作区。默认状态容器内 docker --version 为 20.10.24+dfsg1，docker ps 可见该容器。
- FAIL · 工作区 config.json 中 defaults.mount_docker_sock 改为 false，config effective 返回 false，来源 workspace。运行 runtime stop 后 runtime restart，均退出 0，容器仍为 197f1b3cc741。test -S /var/run/docker.sock 仍成立，docker ps 退出 0。与 D-22 关闭时不挂载的验收判据不符。该命令当前按原配置启动旧容器，见 src/aisc/application/runtime.py 的 restart_runtime。未据此推断其他启动路径。
- PASS · 停止并移除该隔离测试运行时，在同一工作区重新 runtime start 后 ID 变为 3e3d397d4382。无 socket，docker ps 退出 1。测试运行时已清理。处理见 U-20，原容器 restart 的 FAIL 保留。

<a id="u-20"></a>
### U-20 · 2026-12-13 批次前复测

Windows Docker Desktop，已安装 Workbench 2.2.2-preview.4，随包 CLI 0.3.2。复用 tests/integration/docker/test_docker_socket_restart.py 的临时数据根和工作区夹具，内存中改用安装目录 aisc.exe。两组均用 direct，config effective 验证来源 workspace。测试容器按各自 runtime-id 清理。

| 操作 | mount_docker_sock | 容器 ID | inspect 有挂载 | test -S / docker ps -q 退出码 |
|---|---|---|---|---|
| runtime start | true | f138bca73f67 | 是 | 0 / 0 |
| 写 false 后同 runtime-id 执行 runtime stop、runtime restart | false | f138bca73f67 | 是 | 0 / 0，FAIL |
| 独立工作区 runtime start | false | 3541774528bb | 否 | 1 / 1，PASS |

关闭后应无 socket 且不能通过它访问宿主 Docker。标签 v2.2.2-preview.4 的 src/aisc/application/runtime.py 中 restart_runtime 解析旧容器后直接 docker start，沿用旧挂载。此轮只验证 CLI 重启与新建对照。已有 [b38 分支验证](owners/b38.evidence.md) 不能替代安装版结果。重建时容器可写层及临时数据可能丢失，待主开发澄清策略。

<a id="u-21"></a>
## U-21 · T5-A 补测 · 旧工作区升级后冷启动 FAIL（2026-12-13）

- 原 T5-A 的隔离用例保留 PASS。此次使用 Windows 已升级的个人工作区，Codex 0.177.3。用户反馈标签和 Bash 均失败，容器内复现 `url is not supported for stdio`，指向 `mcp_servers.github`。
- cc-switch 的默认标记仍在，`mcp_servers` 表中已无 github 行。安装版同步逻辑返回 `deleted`，启动修复跳过该条目。当前 TOML 和 `proxy_live_backup` 的 Codex 恢复配置中均有空 `command` 与官方 HTTP `url` 共存。
- 只清理当前 TOML 后，宿主机检查通过，重开工作区后冲突条目再次出现。备份并同时清理两处残留后冷启动，两处均未再出现该条目，数据库仍无 github 行。
- 本机处置后，Workbench Codex 标签及同容器独立 Bash 运行 `codex` 均到达目录信任提示，未确认信任或测试模型对话。此结果仅适用于清理后的工作区，preview.4 升级场景仍记 FAIL，待主开发裁定。

### 批次前诊断 · 2026-12-13 · U-21

主开发要求进入 preview.4 反馈的批次前诊断与澄清。先排查影响两种 Codex 入口的 U-21，再处理 U-20 挂载、U-19 卡片和 U-22。U-22 分开核验原会话刷新缺陷和原生能力接入需求。此前集成分支上的改动不代表本轮已获批准。

本机 Windows，preview.4 工作区镜像 e91ffbfc5738，Codex 0.177.3。以下为隔离对照，无网络、无宿主挂载。预期已删除的默认项不再注册，Codex 能加载配置。仅空 command 与官方 url 共存时连续两次解析失败，单留任一字段都可解析。解析成功不代表 MCP 可连接。

| 默认记录 | 当前配置 | 修复与同步结果 | codex-real mcp list |
|---|---|---|---|
| 存在 | 冲突 | 去掉空 command，synced | 0 |
| 已删，标记在 | 同一冲突 | 跳过，deleted | 1，url is not supported for stdio，mcp_servers.github |
| 已删，标记在 | 空 | deleted，未生成条目 | 0 |

安装版 default_mcp.py 的 repair_codex 在缺行时直接返回，synchronize 为保护可能重建的自定义项保留现场。结合上面的真机冷启动对照，单清当前文件不能防止代理恢复旧值。下列实验只验证配置修复和解析，未模拟代理恢复。待澄清能自动处理的旧默认项特征、两处一致性、无法确认归属时的交互及回归范围。未实施产品修复。

<details><summary>在同镜像复测（PowerShell）</summary>

```powershell
@'
import os,subprocess,pathlib,tempfile
home=tempfile.mkdtemp(dir="/root")
os.environ.update(HOME=home,CODEX_HOME=home+'/.codex')
conf=pathlib.Path(home,'.codex/config.toml')
conf.parent.mkdir(exist_ok=True)
header='[mcp_servers.github]\n'
url='url = "https://api.githubcopilot.com/mcp/"\n'
cmd='command = ""\n'
def check(config):
 conf.write_text(config)
 r=subprocess.run(['codex-real','mcp','list'],capture_output=True,text=True)
 print(r.returncode, r.stderr[-250:] if r.returncode else 'parsed')
import sys
sys.path.insert(0,'/usr/local/bin/lib')
import default_mcp as m
d=pathlib.Path(home)
db=m._connect(d)
db.execute('create table mcp_servers(id primary key,name,server_config,description,homepage,docs,tags,enabled_claude,enabled_codex)')
m._insert_default(d)
bad=header+cmd+url+'bearer_token_env_var = "GITHUB_PAT_TOKEN"\n'
for row,live in [(1,bad),(0,bad),(0,'')]:
 if not row:
  db.execute('delete from mcp_servers')
  db.commit()
 conf.write_text(live)
 m.repair_codex(d,conf.parent)
 print(row,bool(live),'after repair empty_command',cmd in conf.read_text(),m.synchronize(config_dir=d,project_dir=d,codex_config_dir=conf.parent))
 check(conf.read_text())
'@ | docker run --rm -i --network none --entrypoint python3 e91ffbfc5738 -
```

</details>

<a id="u-22"></a>
## U-22 · preview.5 待解决问题 · Claude 与 Codex 的原生路由及聚合（2026-12-13）

### preview.4 排查记录

- 随包为 SaladDay/cc-switch-cli 5.13.0。工作区采样时 Claude 为路由、Codex 为聚合。两端代理均已开启，原生自动故障转移均未开启。AISC 的 `aisc-model-shim` 接收请求，路由和聚合由 AISC 选择供应商，`model_route_worker.py` 为每次尝试启动单供应商 CC-Switch 代理。
- 同镜像断网隔离测试中，使用模拟供应商，将两端均设为路由。调序后当前供应商已更新，Claude 重新启用代理时模型显示名回到旧值。Codex 0.177.3 的磁盘目录已更新，原会话重开 `/model` 仍为旧列表，双向调序后执行 `/new` 均刷新。不同 provider ID 下恢复旧对话曾提示原供应商不可用。以上未验证真实上游请求或原生聚合能力。

### U-22 · 2026-12-13 原生代理对照

本机 preview.4 镜像 e91ffbfc5738，docker run --rm --network none，CC-Switch CLI 5.13.0，合成配置和回环 HTTP 服务 A/B/C（9000/9001/9002）。两端分别用 failover add 入队，通过 proxy config 和 proxy enable 启动后台代理（15990/15991），再 failover enable。直接请求 /v1/messages 与 /v1/responses，记录模拟上游收到的模型和顺序。绕开 AISC 派发，未连接真实账号。前台 proxy serve --takeover 对照显示 auto failover off，启用回退返回 requires daemon-managed proxy routing。

| 测试 | Claude 与 Codex 观察 |
|---|---|
| A 首位，failover move B up，再移回 A | 下一请求接收方依次为 A、B、A，不重启代理 |
| A、B 各返回 503 | 同一请求依次到 A、B、C，C 返回 200。取消故障后下一请求回到 A |
| A、B 均不监听，仅 C 可用 | 两端均由 C 返回 200 |
| A/C 配 deepseek-v4-pro，B 配独有模型，A 首位时请求 B 的模型 | 两端均到 A。Claude 把 claude-opus-5-5 改为 A 的模型，Codex 原样发送 gpt-6.2-astra。Claude 回退经过 B 也出现按供应商配置改写模型 |
| GET /v1/models | 两个端口均只见一个 slug。B 提到首位后 Codex 端口只见 gpt-6.2-astra，Claude 端口仍只见 deepseek-v4-pro。HTTP 列表不能代替原生 CLI 菜单验证 |

结论限于上述配置。后台队列能按序回退，未验证按模型筛选、保持目标模型、原生聚合列表或在原会话热刷新均能达标。模拟上游接受任意模型，200 只说明请求到达。尚未核验其他上游版本，不新增 AISC 自研派发路径。待主开发通过 /grill-with-docs 澄清。

### 验收条件（按 U-22 Q1–Q11 更新，待验证）

- Claude Code、Codex 均保留随包 CLI、直连与路由 UI、模式守卫和排序。按 Q9 移除聚合入口、状态和专属提示。U-19 本期按两引擎、两语言、两模式和三种侧栏宽度验收 24 组，历史三模式实测记录保留。CC-Switch 原生选路、转发及路由故障回退，不经 AISC 自研派发、模型映射或重试。
- **路由** · 按已启用第三方的排序值从小到大验证 A → B → C。配置留空仍使用默认模型，默认模型可随供应商变化。按 Q8 保留原生 `/model`，不限模型交集。用下一家未配置手选模型的场景验证原生队列，记录接收方、实际模型及错误，允许模型变化或请求失败。不得由 AISC 另行筛选、改写或重试。
- **升级迁移** · 分别验证 Claude 聚合、Codex 聚合及两端均聚合。旧聚合实际启用 A、C，旧路由仅启用 B 时，迁移后路由仅启用 A、C 并保持顺序。显式停用和官方项不入队，继承状态按升级前的有效值判定。另一端原为直连或路由时保持原配置。迁移后手动调序再重启，确认旧配置不会重新覆盖新顺序。原聚合无启用项时，验证升级及重启后仍为路由空名单，提示手动启用供应商；即使原路由有候选或存在官方账号，也不自动选用或向其派发。
- **聚合（Q7 暂缓交付，以下为后续验收目标）** · 原生 `/model` 展示去重合集，允许原生 `ccs-` 前缀，不另标来源或新增 `/models`。同名优先排序值较小者。选中供应商故障允许报错，不要求自动回退。
- **会话** · 调序后下一请求按新顺序派发。分开验证请求去向、当前模型和菜单。已加载模型可在原会话切换。目录变化时 Claude 即时刷新，Codex 可提示手动重启，禁止自动重启或中断任务。
- **能力缺口** · 分别核验随包 CLI 对两端的原生支持，本期核验路由及菜单刷新，聚合转期。若无法满足，列出缺口交主开发裁定，不自行补写 AISC 请求路径。

<a id="u22-upstream"></a>
### U-22 · 2026-12-13 上游对照

- 随包 CLI 5.13.0 的[供应商选择](https://github.com/SaladDay/cc-switch-cli/blob/v5.13.0/src-tauri/src/proxy/provider_router.rs#L27-L77)按应用与队列处理。[模型接口](https://github.com/SaladDay/cc-switch-cli/blob/v5.13.0/src-tauri/src/proxy/handlers.rs#L46-L74)读取 Codex 托管目录。因此上文 Claude 端口的 HTTP 返回值不能证明 Claude 菜单内容。
- 桌面上游[聚合说明](https://github.com/farion1231/cc-switch/blob/main/docs/user-manual/zh/4-proxy/4.6-aggregation.md)说明非默认供应商通过 ccs- 前缀区分，聚合不启用故障转移。[切换说明](https://github.com/farion1231/cc-switch/blob/main/docs/user-manual/zh/2-providers/2.2-switch.md)区分后续请求换供应商与模型目录刷新。Codex 聚合目录变化需彻底重启，可能打断任务。桌面文档不代表现有容器具备该能力，尚未验证无界面部署。
