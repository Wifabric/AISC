# Batch 2 独立审查修正复验

2026-12-28，分支 `2.2.3-b2-review`，基点 `336f9f96ca125a9eee483a8e0a9fffe2806c94bf`。按 [SPEC](../../SPEC.md) 和 D-195 至 D-197、D-200、D-203 核对。对应 Spec 报告 S01 至 S14，Standards 硬项记作 R1 至 R9，Fowler 判断项记作 F1 至 F4。报告随集成提交 `b2544666` 保存。

Windows x64，Python 3.12.7、Node 22.24.0、Rust 工具链 1.100.1、Docker Desktop Linux 29.10.1。使用专属树、合成数据和临时目录。容器用本机 super-claude:latest，断网、只读挂载随包材料、运行后清理。Claude Code 2.1.346、Codex 0.177.4、cc-switch 5.13.0，接收方为容器本地可计数上游。未碰个人凭据、日常容器、虚拟机、安装版、版本或发布引用。

## 交付与验收

- **S01 / R6，T05 #181、T16 #192，阻断待裁。** [原标签恢复](../T16/README.md) 缺新进程末屏，[完整连续性](../T07/README.md) 超时。保留原产品 FAIL，未修改终端产品代码，未以新增专项冲抵该失败。
- **S02，T02 #178、T07 #183、T16 #192，验收缺口已补。** 首测交换同名节点的工作区身份，旧夹具未识别，实际错误集为空。按工作区、引擎、节点区分凭据并在实际接收方比对。调度器复跑 `--exchange-keys` 32.328 秒，main、other 各检出 Claude 与 Codex 的交换，共 4 个错误身份。正向 `--isolation` 56.938 秒，同时两工作区，主工作区 Claude 11、31、41、73 到 A，74 到 B，Codex 21、83 到 A，84 到 B。另一工作区 Claude 51、52 和 Codex 61、62 均到自己的 A。逐轮身份正确。两个专项已加入 `--full`，完整计划由 51 增至 53 项，调度测试 26 项通过。此处只实跑新增专项与下列抽验。
- **R9 之暂停，T05 #181、T07 #183，验收缺口已补。** 旧组件替身只检验提示。新专项在预检后破坏一次性容器的 A、B 行，真实切换与复核均失败。旧 PTY、进程和会话仍活。两引擎各送合成键入与 Ctrl+Shift+V 粘贴，送进 PTY 的字节和上游实收增量均为零。还原后点击重新核实，能向 A 发消息，热切 B 后继续发送，原 SID 不变。Chromium 运行真实 Vue、Pinia、xterm 和暂停逻辑，测试桥将 IPC 转入 Linux PTY、适配器和真实引擎，剪贴板读取用合成值。未跑系统剪贴板、安装版 Tauri 或真实外网。
- **S03 / R9 之取消，T11 #187，传输修正及验收。** 原前端 mockIPC 只量到发出取消。Windows 实跑 Rust `cli_op_target`、协议 4、当前树的 `aisc serve --stdio` 和本地磁盘。A 为 64 MiB 单行，B 为普通 3 字符，先读 B 热身，A 在途 50 ms 后取消。旧实现串行等待取消返回后再发 B，取消 Future 的 P95 仅 55.7 微秒，B 响应 526.04 ms。改为每个目标独占租用空闲历史进程，取消或超时时停掉该进程树并等待，控制操作与 PTY 不共用它。最初仍串行测得 124.69 / 508.90 ms，未通过。按阅读器实际切换行为在发出取消的同时启动 B，分别测到 A 终止与 B 完整响应，20 次取升序第 19 项，**127.72 ms ≤300 ms、378.58 ms ≤500 ms**。300 ms 约束取消，普通预览按 SPEC 的 500 ms，保留最初曾将两者都按 300 ms 判定的失败。跨层实测从 Rust 发请求开始，未覆盖 SSH、WebView 绘制或安装版。
- **S04，T15 #191，验收缺口已补。** 将合法但错误的 refresh-error 代入连续写失败，旧判据放行。安装验收按场景精确匹配 write-error，桌面 `node --test scripts/acceptance/desktop/screen.test.mjs` 17/17 通过。真实来宾剪贴板归 Preview。

## 认证与隐式入口

| 编号和工单 | 首测 | 修正和复验 |
|---|---|---|
| S05 / R1，T02 #178、T03 #179 | 已登录官方、当前第三方，删实时文件后真实 codex exec 返回 0，实收增加 1 | 无文件也核验 DB，核对实时受管端点、凭据及隔离目录。首版误拦合法路由，按实际隔离视图修正。迁移回放 direct、routing 各删除、改仅 openai、改端点，均失败并提示核实，实收增量 0。恢复后每种模式首轮 B 两请求含辅助、重启续接 B 一请求，错误身份 0，官方登录原件未动 |
| S06，T03 #179 | 删当前 A 时 B 仅有借用副本，旧路径仍会切换并删除 | 删除回退在既有变更锁内复用显式选择校验。SQLite 夹具拒绝借用 B，CLI 调用 0、快照不变。自有密钥的合法回退仍通过 |
| S07，T01 #177、T03 #179 | 损坏 default 被归入官方，另查出路由候选及检查器也会误认 | 列表、切换、启动、检查器和路由复用官方判定。损坏 default 单列，首次刷新拒绝，原行与登录标记保留，CLI 调用 0。路由与检查器两个红测修正后该组 43 项通过 |
| S08，T01 #177 | 无 auth.json 但数据库有旧 tokens 时误报 configured，不能删除标记时未报错 | 依据引擎实际登录来源提示 login_required，用不可删的目录替代登录文件可见清理错误。与 S06、S07 的单元用例均使用临时目录，无外发 |

## 历史及阅读器

| 编号和工单 | 首测 | 修正和复验 |
|---|---|---|
| S09 / R2，T08–T10 #184–186、T12 #188 | 助手、工具、附件原值可见。Markdown original=false 的正文已脱敏，分片仍泄露 | 在切段前处理正文、名称和详情。两引擎 65533 字符后跨段合成标记、工具结果、文件名和 URL 均脱敏，原文件不变。导入 original 真、假均检查分片和再导出。DOM 可见文件名含替代标记，未见合成密钥 |
| S10，T09 #185、T11 #187、T12 #188 | codex_image 的 session_meta 后垫 600 行各 1000 字符，重复相邻消息 | 按版本与偏移恢复有效会话。分页和导出只出现一条消息、一份图片 |
| S11 / R3，T08–T12 #184–188 | Claude 父子间隔 60 条各 28000 字符的助手消息，技能归属为空。Codex 同回合隔同量元数据，问题重复 | 按版本索引可靠标识与不可拆区间，归属仍由引擎解析器判断。逆向每页 13 条、正向分页导出、跨引擎两轮导入保留技能、顺序与单条问题。显式远距关联可能扩大读取窗口，未对数百 MB 跨距关联单独压测 |
| S12，T11 #187、T12 #188 | 分页导出 30 万字符 a，原地改为 b 再追加，旧游标仍被接受 | 对旧 EOF 前缀按文件版本计算摘要，返回前复核版本。改写后增长拒绝，纯追加仍按旧 EOF 完成 |
| S13 / R4，T08 #184、T10 #186、T12 #188 | 明确原文与块文字一致或脱敏改变长度时丢图文位置 | 保留一致的分块，按整段脱敏结果重算文字边界。alpha、图片、omega 顺序不变。两引擎合成敏感标记横跨图片两侧，保留替代文字和附件位置 |
| S14，T09 #185、T12 #188 | 同回合事件给 A、B，响应只含 A，双向输入均只剩 A | 保留完整附件，标示缺失，正反顺序及导出再导入核实 A、B |
| R5，T11 #187、T12 #188 | 旧端仍可改名、删除。Rust 和 Vue 负对照失败 | 实际对端检查两项历史能力，包含工作记录级联删除。界面和仓库层禁止请求，验证缺两项、缺任一及降级。Rust 定向 9 项通过 |
| R7，T11 #187、T12 #188 | 导入副本右键仍有恢复入口 | 隐藏右键恢复和派生，两个面板的按钮禁用并提示。组件验右键及行内入口 |
| R8，T11 #187 | 续段和 start=0 的前页失败均重试 latest | 保留失败操作和原游标，阅读器两项复测重试同一请求 |

## 判断项

四项均采纳。F1 由 `_PendingInputs` 统一关联淘汰上限，F2 由 `_HistoryCursor` 集中构造与校验，均由输入及分页套件覆盖，游标协议不变。F3 用 `targetIsOfficial`、`crossesAuthBoundary` 表述目标身份及切换，复跑供应商组件。F4 普通和旧会话路径共用 `_CODEX_RELAY` 与 `_CODEX_RETRIES`，复跑隔离迁移与供应商快速矩阵。

## 原时限复验

[fd5c51d8 的 CI](https://github.com/Wifabric/AISC/actions/runs/52305503728/job/161762710529) 出现 keyUsage 两个字典各超 5000 ms、Claude 超 45000 ms、Codex 在 conversationCli.test.ts 原第 140 行复制标题读到 undefined。[336f9f96 的 CI](https://github.com/Wifabric/AISC/actions/runs/52307713962) 已通过。两提交间该前端用例无改动，本机改前单跑 3/3，文件耗时 31.61 秒，未复现偶发错误，无法判定远端唯一原因。

跨层用例现按每引擎启动一个源码协议 4 常驻进程，逐次匹配请求 ID，等待点击所触发的连续分段读完和 DOM 更新后再验复制。仍保留每请求 15 秒、每引擎 45 秒、字典 5 秒及原值断言。连续三轮各 3/3，文件耗时依次 13.24、13.12、12.84 秒。与 keyUsage 同跑 6/6，中文 685 ms、英文 655 ms、Claude 4808 ms、Codex 4688 ms。测试桥仍模拟 Tauri 和剪贴板插件，实际取消另由 S03 验证。

## 复测入口与记录

在根目录 `. ./scripts/agent-env.ps1`，Vitest 最大工作数设 3。Docker 专项另开环境，按 [T07](../T07/README.md) 设置 AISC_RESUME_BUNDLE。Rust 单跑指定当前树的 aisc 和空临时数据根。

```powershell
$env:AISC_TEST_CLI = (Get-Command aisc).Source
$env:AISC_DATA_ROOT = (New-Item -ItemType Directory -Path (Join-Path $env:TEMP ([guid]::NewGuid()))).FullName
cargo test --manifest-path workbench/src-tauri/Cargo.toml --lib real_cancel_history -- --ignored --nocapture
python scripts/provider-regression.py --output .tools/provider-quick
Push-Location workbench
node src/features/terminal/__tests__/nativeContinuity.mjs --exchange-keys
node src/features/terminal/__tests__/nativeContinuity.mjs --isolation
node node_modules/vitest/vitest.mjs run --maxWorkers=3 conversationCli.test.ts keyUsage.test.ts --reporter=verbose
Pop-Location
```

- 供应商快速矩阵 12/12 PASS，Claude 和 Codex 各直连、路由，均跑正常、官方超时、恢复。16 个主请求、24 个辅助请求，全部到 B，官方命中 0，身份与会话断言全过。S05 用同一调度模块的 docker 构造器运行 replay_provider_migration，参数 codex direct 和 codex routing。S02 两项复验用调度模块的 suite 和 continuity 判据。
- [T11 测量脚本](../T11/measure.py) 沿用原样本与缓存条件，20 次，P95 单位 ms。千条冷列表 242.61，单次最大 4942.77，强制重新取列表 106.73，普通预览 107.80，超长首段 96.98，100 MB 首屏 119.42，历史前页 113.24，500 MB 105.32。500 MB 未崩溃，末十轮工作集 38.42–40.03 MiB，末轮 39.32 MiB。另测 Pinia 千条已缓存 0.049，Claude、Codex 已载技能 2.88、1.86，前端发取消 0.73。强制重取与已缓存显示分开统计。
- 定向 pytest 涵盖 conversation 四组、CLI 夹具、P02、serve、工作集合、供应商适配与检查、调度、路由升级、个人能力及预设归属。长路径首次建夹具失败，按本仓 Windows 门禁使用独立短临时路径后 546 通过，40 子测试通过，1 项因符号链接不可用跳过，31 条既有 locale 告警。Vue 8 文件 239 通过，含令牌与分层约束，vue-tsc 通过。
- 先暂存再刷新 vendor。后补的两处隐式检查使首次扫描提示两项摘要不符，按索引原始字节更新后 616/616 通过，无缺项。干净工作树未收录的下载归档沿用外部只读随包目录。

## 提交门禁

在未设置 AISC_RESUME_BUNDLE 的 Windows 会话运行 `pwsh -NoProfile -File scripts/agent-gates.ps1 -Scoped -Base 336f9f96ca125a9eee483a8e0a9fffe2806c94bf`。编号 `0ae5862b552b`，**PASS**，522.3 秒，提交前复算输入摘要与门禁起止相同。代码提交 `ddba63808700ccc9d4f4bedb54d6157148ed7b04`。

Python 2737 通过、76 跳过、2 预期失败、298 子测试通过。Rust 448 通过、6 忽略，含需独立跑的真实取消测试，结果见 S03。Vitest 118 文件 1154 通过，2 文件 4 项跳过。vue-tsc、计划检查及 vendor 通过。保留现有 Rust 未使用项与 jsdom Canvas 提示。本记录相对代码提交的增量仅此文档。完整自动矩阵和发布检查待发布前，中英文安装版及主开发手测归 Preview。
