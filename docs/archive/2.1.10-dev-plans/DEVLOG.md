> 原日志 L1528–1819 · [时间线](../../DEVLOG.md)

# v2.1.10-dev (2026-09-07 ~) — F1 剥离封存 · CLI 远程化（分支 develop）

> 规划入口：`docs/plans/2.1.10-dev-plans/`（README 阶段表 + decisions.md D-1..D-6 +
> r0-vscode-remote-and-hpc.md + f1-strip-plan.md）。周期主题：VS Code Remote 式
> CLI 远程化（D-4 全特性本周期交付；D-5 文件面=远端 FS API 远端权威模型）。
> VERSION 冻结前保持 2.1.9.dev0。

- **R0 调研（D-1..D-5）**：VS Code 三路线对照（Remote-SSH stdio 拆分式为模仿
  对象——server 按需 bootstrap + commit 配对 + ssh 进程 stdio 隧道零额外端口）；
  Slurm/PBS HPC 实况三模式（Yale/Anthropic/Harvard/Aalto 等中心实践：agent 跑
  计算分配、tunnel sbatch 托管、集群无 Docker）；AISC 耦合面代码盘点——关键
  发现：**数据面已是子进程 stdio 流**（`open_session`→`spawn_pipe_session(pin, argv)`，
  命令面 8 模块 ~38 spawn 点全 envelope stdio），远程化=把 pin 换成
  `ssh <alias> aisc ...`，协议零改动。差距 G1-G7（resize 文件通道/P4 直连失效/
  文件面/网关端口/serve 模式/机器页/远端 bootstrap）。结论：可行且比 VS Code
  当年轻（无扩展生态负担，caps 即配对机制）。
- **S0 F1 SSH 工作区剥离封存（D-6）**：用户裁决 mutagen 同步方案为错误尝试，
  周期首任务剥离。Rust 删 `sync.rs` 1577 行（10 个 IPC command）+ lib/settings/
  workspace/watcher 接触点 + tauri.conf externalBin/resources 两键；TS 删 ipc F1
  块/类型/stores 动作/Picker SSH 表单/RuntimeSidebar 同步面板/SettingsForm ssh
  节 + i18n 双语 ~58 键；构建链删 3 条 workflow 的 mutagen staging +
  `tools/stage-mutagen.sh` + .gitignore host-bin；Python 侧唯一触点 =
  data_root overlap guard 的 `sync-workspaces` 豁免（死代码削弱防线，摘除，
  测试改写为 fail-closed 断言）。封存载体 = tag `v2.1.9-dev` + 归档设计文档
  （2.1.9-dev-plans/decisions.md 已盖印）。门禁：cargo 286+33 绿 / vitest 439
  绿 / vue-tsc build 绿 / pytest 1188 绿（Docker 集成除外——环境性，干净树
  同样跳过）。用户数据处置清单见 f1-strip-plan.md §3，待逐项确认。
- **S0 手测 PASS + 数据清理（2026-09-07）**：Windows 侧 dev 手测确认无 F1
  残留 UI/报错；用户逐项授权后清理 4 项残留——数据根 `sync-workspaces/`
  （2.1 GB，7 个影子工作区）与 `mutagen/`（87 MB 托管二进制）删除、
  `~/.ssh/config` 受管段（BEGIN/END AISC 标注段）删除（备份留存）、
  settings.json `ssh_profiles` 键移除。S0 收口。
- **S0 合并 `a8f73eb`（`--no-ff`，四 lane CI 绿）**：NSIS 11m26s / Bundle
  7m35s / cli-sidecar 2m2s / Workbench CI 1m50s 全绿；本地分支已删，
  远程 `origin/s0-f1-strip` 待用户示意删除（权限分类器拦 push --delete）。
- **R2 会话面（D-8，2026-09-07 夜，分支 r2-remote-sessions）**：
  **R2a**（`d9fc99c`）docker_gateway 流化——socket 原语提模块级 +
  `InteractiveStreamHandle`（字节面/resize/kill/EOF 驱动 wait_exit 含 #61
  容忍）+ open_interactive 重组装（194 既有测试锚定零回归；AISC_EXEC_POLL
  legacy 逃生门按 P2 计划退役）；application/session 提取
  `build_session_exec`；serve 协议 v1.1——`session.open` op + pty.* 帧族
  （base64）+ ServeRuntime 帧写锁 + PTY 注册表。**R2b**（`5945c5a`）Rust
  ServeSession 全双工重构（常驻读任务分发 result→oneshot、pty.*→sid 路由，
  单连接多路复用；shutdown &self）+ `spawn_serve_pty_session` 产出与 pipe
  模式同形 PtySession——**G1 根治：resize 走 pty.resize 帧无本地文件**
  （P6b 第二通道顺带清偿）。**R2c-lite**（`153475c`）target.rs（RemoteMachine
  配置 + ActiveTarget 状态 + target_get/set/clear IPC）+ session.rs 双路径
  分流（Local pipe 模式 bit 级不变）+ serve session.open 双 executor 修复
  （解析走 RealDockerExecutor、PTY 流走 SDK gateway——gateway 无
  run_captured 曾致 NOT_FOUND）。
  **e2e 实证（WSL 真容器）**：ready→session.open→pty.input 回显→resize
  （bash 重绘 100 列实证）→pty.output 帧→exit 帧，五环全通；「命令执行
  输出」一环时序待手测轮排查（见阶段表）。门禁：cargo 295 / vitest 439 /
  vue-tsc / pytest 1201 全绿。**续批**：runtime 16 点 target 路由 + lease
  直写降级 + docker_api G2 禁用。
- **R2 续批（2026-09-07 深夜）**：①**全仓 target 路由**——runtime/lease/
  cache/conversation/doctor/subscription 六模块 41 个调用点批量迁移
  `resolve_target` + `run_control_target/_input_target`，`run_build_stream`
  增 target 版（Local spawn bit 级不变）；②**G2 降级**——`runtime_poll_light`
  在 Remote target 时显式 Err（前端回退 CLI 轮询，即 P6a 审查 R1 语义）；
  lease P5b 直写心跳在 Remote 时禁用（远端 lease 文件不在本机数据根，
  恒走 CLI beat）；③**e2e 完整闭环 PASS**——此前「命令输出缺失」证伪为
  诊断脚本自身 readline 无超时死等；带 select 超时的复测全绿：PS1 渲染
  流回 + `echo` 命令回显**与执行输出**（双 MARKER 实证）+ kill 干净收尾。
  门禁：cargo 295 / vitest 439 / vue-tsc / pytest 1201 全绿。
- **R3 远端 FS 面（D-9，2026-09-08，分支 r3-remote-fs）**：D-5 远端权威模型
  落地。**R3a**（`9633d97`）serve fs.* op 族（v1.2）：root 相对路径语义 +
  服务端 containment（绝对路径/.. 越界拒绝）+ ignore 与本地等价 +
  分页对齐 LIST_PAGE + write 原子替换 + watchdog watcher（100ms 防抖批量 →
  预留 event 帧 fs.change，change 类型与本地 notify 分类对齐；优雅退出
  150ms 宽限 flush）。坑：observer.schedule 须传 handler 实例（传类 =
  dispatch 未绑定，事件全丢）。**R3b-e**（`76c07f1`）Rust：ServePool（每
  target 池化 serve 连接）+ fs_op + 事件订阅扇出；workspace 读写面/open
  （下载临时副本+系统 opener——「本地软件打开」D-9 语义）/watcher（
  RemoteWatcher 复用同一 debounce_loop——批处理/忽略/sticky-created 共享
  非复制）/canonical_workspace_for（Remote 门=fs.list 探活，R2 演示时
  本地绕行的根除）全分流，本地路径 bit 级不变。
  **三层自动化全 PASS**：Python 12 用例；Rust 真 SSH fs 集成 0.79s（中文
  往返/containment/根删除拒绝）；**CDP UI 面**（真实 Windows Workbench：
  远程树 23 条目 ignore 等价/懒展开/VERSION 预览/create_file/**watcher
  全链**——ssh 触发远端真文件变化 → 前端 workspace://changed 事件）。
  门禁：cargo 295 / vitest 439 / pytest 1213。重跑手册
  scripts/README-r2-tests.md（含 R3 节）。
- **R4 远程收官 + FIX-1（2026-09-08，分支 r4-machine-ui）**：**R4a**
  （`ccc1ccd`）svc 网关端口转发——ensure_gateway_tunnel 按需建
  `ssh -L 127.0.0.1:P:127.0.0.1:P -N` 同端口隧道（canonical URL 零改动），
  TCP 探活后交 opener；(target,port) 注册表复用；target 切换/清空全量
  拆除（旧机隧道不得遮蔽新机同端口）；真 SSH e2e PASS（建立/探通/幂等
  复用/拆除；自演环境端口空间重合两断言按语义调整）。**R4b**（`90bd18a`）
  机器管理页——SettingsForm「远程机器」组（remoteMachines 增删改 + Rust
  patch 链）+ WorkspacePicker 驱动切换条（本机/machines 下拉 + 远程徽章）；
  F-A01 契约：target 状态/动作全走 settings store（layerContract 测试抓
  住组件直连 ipc 后迁回 store——契约测试又一次立功）；CDP UI 自动化
  FULL PASS（切换条渲染/切 remote/远程树 23 条目/回 local）。
  **FIX-1**：历史对话 agent 图标辨识度——纯文字 badge 改 ✳/◈ 双色
  字形（claude 暖金/codex 冷蓝 + 底色块）。**FIX-3（面板拖动折叠）留
  下一轮**（resize 敏感区，需用户在场手测迭代）；**FIX-2（CLI 命令优化）
  待与用户深入讨论**。
- **FIX-2 F2-A/B 远程体验补全（2026-09-09，分支 fix2-a-serve-cli，D-10 落地）**：
  **F2-A 控制面迁 serve**：Python 通用 `cli` op——argv 进程内复用 one-shot
  CLI 分派、stdout 捕获解析 envelope（帧通道走缓存 stdout 句柄不受重绑
  影响）、denylist 拦交互/流式/自引用、--format json 强制、stdin 载荷 +
  AISC_RUN_ID 穿线；协议 v1.2→v1.3（serve_protocol 字段 1→3 跳变=无兼容
  承诺，ready 帧加 home）；Rust run_control_target/_input_target Remote
  分支全走 serve::cli_op（传输级失败逐出缓存会话重拉一次），ServePool
  迁进程级 global_pool()（trace ring 静态先例，lib.rs manage 摘除 9 调用
  点跟迁）。**实测 nas：281ms/op（per-op ssh）→ 27ms/op（serve 帧）=10 倍**；
  硬门真机实证（旧远端 → "serve protocol mismatch client 3 remote 1 —
  upgrade"，action=UpgradeCli）。**F2-B 远端浏览器**：remote_browse 走
  ServePool fs.list 钉根 $HOME（v1.3 home），normalize_under_root 段归一化
  + containment；弹层两轮手测打磨——资源管理器心智（单击选中/双击进入/
  选定提交）、只列目录+隐藏 dotfile（◌/● 切换可显示）、跨页去重（v-for
  按 name key 碰撞防御）、S5 matcher 抽 lib/search.ts 共享做模糊搜索、
  固定高度内滚。**顺手三修**：①HNS 幽灵占——Docker Desktop 运行态对
  47000-47999 整段产生 netstat/excludedportrange 双不可见的预留，纯
  bind 全 10048 而 docker publish 正常（HTTP 200 实证），#3 的
  wsl --shutdown/管理员保留配方两版实测均救不回纯 bind——分配器加
  connect-probe 降级（无监听者=可发布，docker 分配器为冲突权威），
  52 个 runtime 测试红全塌；②Windows 测试双死锁：#[tokio::test] 默认
  current-thread 在 Windows 死锁于 tokio::process 子进程 stdio（多线程
  flavor 即通，产品走 tauri 多线程无恙；09-07 PTY 集成当时在 WSL/Linux
  跑所以单线程无事——跨平台盲区再现）+ ServeSession 无 Drop 兜底杀
  （全局池会话超出测试二进制寿命时 orphan reaper 挂住 runtime 永不退出；
  evict-retry 也会漏孤儿 ssh——真产品泄漏）；③RemoteWatcher 泵三处
  Err→return：D-10 后会话 evict/重建属正常运维，一次瞬断即永久退场
  （文件只剩手动刷新）——attach 循环有界退避重连+重挂 fs.watch。
  用户手测 PASS（远程操作体感显著改善；浏览器两轮反馈全清）。
  挂账：bash 偶发冻结（PTY 独立连接已排除 F2-A 连带，待复现取证）。
  门禁：pytest 1188 / vitest 443 / cargo 306 / 真 SSH 集成（cli op 往返
  +remote_browse 四断言 0.81s）全绿。
- **F2-C 手测两轮收官（2026-09-09，分支 fix2-c-run-decouple，`a516aef..39a7fc3` 十二提）**：
  **r1（nas 真机）**：#1 `aisc ps` split-brain——run 注册在 workspace
  state dir 而 ps 仍读 locate_aisc_root(cwd) 锚定的另一份注册表，run 后
  ps 恒空；改机器级扫描（workspaces 的 registry_entries/docker_states
  公开化复用，缺席=gone、docker 不可达全 ? 不猜、active 标 * 置顶）。
  #2 同工作区重复 run 堆容器——用户先裁决替换（`710022b`）再修订幂等
  复用（`b9c4baa`）：live 提示复用不重建（含进入方式与重建指引）、
  dead 清尸重建、docker 探活失败不下判断直走建流；GUI（lease 单例）
  与 --label 槽位永不触碰。#3 detached run 残留 "Container finished."
  前台文案。#4 tab 补全——argcomplete 接入（optional import，依赖缺席
  只损失补全）。#5 help 中文化——用户裁决改**随系统 locale**：parser
  英文 help 为唯一事实源，zh locale 输出层 patch argparse（`9dd703b`；
  `1044fe1` 补组标题构建期求值——安装须在 _build_parser 前）。
  **r2（全流程真机 + 用户裁决批 A-K）**：#1 stop --all 批量 dict 误入
  单停文案 KeyError 栈崩（json 模式无恙的测试盲区）。#2 stop --name
  工作区外一律撞数据根守卫——resolve_target 无条件把 cwd 解析成
  workspace，--name 名字即地址，cwd 解析失败降级空注册表放行
  （`8719f4a`）。**裁决批**（`365fdea`）：A label 注册 set_default=False
  ——旁路不抢裸 `aisc claude` 主入口；B ps 星标=default 指针容器（非
  同 workspace 全标）；C 异名系列=改名意图清尸重建（_name_series 剥
  hash 段，别名与容器名保持一个故事）；D-K 文案/提示批（批量停止摘要
  别名优先、workspaces 星标、runs 提示补别名键、ps 孤儿清理指引、
  八处错误中文化、shell `--` 透传对齐 agent 糖、无目标报错温和化）。
  **收尾两提**（`125ef53`/`39a7fc3`）：回归暴露 shell/status/restart/
  switch/provider-set-key 无参仍走 cwd 锚定——「无参走 active」抽
  _active_registry_root 六点统一接线；workspaces label 旁路行 [label]
  标注防与主行混淆。**用户手感轮 PASS**（REPL/TUI/shell 透传/新语义
  体感全过）。门禁：pytest 1198→**1212** / 72 skip（手测轮 +14 测）；
  nas wheel 全程同步部署，CLI 日志（cli_exit 计时/退出码）定位「用户
  自 stop 后再 stop 报错」一段乌龙全靠它还原。
- **v2.1.10.dev0 封版（2026-09-10）**：四件套冻结（VERSION / tauri
  2.1.10-dev / envelope fixture / notes `docs/releases/v2.1.10.dev0.md`
  ——主题「CLI 远程化 + 工作区体验补全」）+ plans 归档
  `docs/archive/2.1.10-dev-plans/`。周期总账：R1-R4（serve 通道/远程
  会话/远端 FS/机器管理+网关转发）+ FIX-1/2/3 全批 + UI 审查落盘
  （2.1.11 输入）。tag `v2.1.10-dev` → Draft release（NSIS + sha256，
  发布按钮在用户）。
- **FIX-3 手测 PASS 收口（2026-09-10，用户验收「无明显 bug」）**：A-D
  十条全过。手测期间环境性拦截一起：起工作区报「No free host port in
  47000..47999」（2026-09-10 复发，现场实证空闲口 connect 被吞非 RST、
  错误时为 bind 全挡+connect 全应答的 loopback 拦截变象——双探针同时
  说谎）。`e4b8c92` 根治：全应答态不再硬失败，盲选首个 exclude 外候选
  交 Docker 权威裁决（真冲突 docker run -p 大声失败、publish-retry 双侧
  start_hint+1 换口吸收）；GatewayPortError 收窄为 exclude 占满全段唯一
  死局。pytest 1213；sidecar 四处重建同步。至此 2.1.10 三大件
  （R1-R4/FIX-2/FIX-3）全收官，剩 VERSION 四件套冻结 + release。
- **FIX-3 面板拖动折叠实施（2026-09-09 夜，分支 fix3-panel-resize，`e6078c7..603e84a` 四提，待手测）**：
  用户裁决：折叠=VS Code 式窄条（40px rail + » 展开）；tab 行拖动=
  TabBar↔终端分界线。**三能力全复刻先例**：拖动=PaneTree pointer 模式
  （window move/up + role=separator + 键盘微调 + 显式 focus +
  touch-action:none）；折叠动画=token Transition；持久化=localStorage
  模块态（theme.ts 先例；WorkspaceView 按 runtime id keyed 重挂故状态
  必须模块级——`lib/panelLayout.ts`：explorerWidth 240..600/
  explorerCollapsed/tabbarHeight 40..120(null=自然高)）。**审计四修正**
  （Plan agent 实证）：①App.vue 三条 compact scoped 规则（explorer/
  status/sidebar）**出生即死**（data-v 永不匹配子组件元素）——删除，
  响应式诉求迁 WorkspaceView 自有 scoped（App 新传 :tier）；②TabBar
  下限 40 非防 32（自然高 39，overflow-x:auto 下溢出即竖向滚动条）；
  ③折叠必须同步内联 minWidth（240 地板会把 40px rail 顶回）；④拖动期
  禁 width transition（把手永久滞后指针），.anim 只挂折叠/展开路径。
  **zoom 免疫**：增量式 newW=clamp(startW+ΔclientX/appScale)，scale=
  innerWidth/.app offsetWidth（placeMenu 同式；勿用 ui.font_scale——
  被窗口尺寸钳制）；零 rect 读取双引擎免疫。终端侧零改动——150ms
  settle-once/veil/sendResize 串行化护栏直接受益，fitDiag 浮层为手测
  振荡信号。TabBar border-bottom 移除由分界线接管（防 7px 双线）。
  门禁：vitest 452→**462**（lib +9、源码契约 +10——jsdom 无布局按
  paneCloseHit 范式钉死 width/minWidth 同步/compact 让位/v-show 保活/
  拖动瞬跳/aria/增量公式/i18n 双键）。手测清单落盘
  fix3-manual-test.md（A-D 十条）；PASS 后推 develop。
- **FIX-2 F2-C run 解耦（2026-09-09，分支 fix2-c-run-decouple，`9025044`）**：
  `aisc run <路径>` 即 detached 激活（`docker run -d` 不 `--rm`、registry
  default 指针、激活摘要），`aisc claude`/`aisc codex` 顶层糖（活跃工作区
  容器内 exec、`--workspace` 覆盖、`--` 后参数透传），`aisc stop` 显式
  stop+remove（`--all` 只清 CLI-owned，workbench 拥有者不碰），`aisc runs`
  历史 + `aisc run --resume <序号|路径>` 快照恢复（数据根 config/
  cli-runs.json，绝对路径 + 配置快照，独立于 Workbench history）。**附
  2026-09-09 addendum**：①别名 alias——`--name` 即工作区别名（默认
  `super-claude-station`=未命名），record 落 alias、resume 按别名（最强键
  同名覆盖）、`aisc runs` 显示 `@别名`；②`aisc workspaces` 机器级视图——
  扫数据根全工作区 registry join 别名 + docker 状态，`--stop` 批量清
  运行中 CLI 工作区。**修 9025044 三缺陷**：`_resolve_by_workspace` 误按
  list 迭代 `list_containers`（实际 name→meta dict）+ 用错 locate_aisc_root
  （应 workspace_state_dir）→ `aisc claude --workspace` 必崩；`cmd_stop_all`
  同 list/dict 错位（registry.json 旧文件名残留）；激活文案 emoji 双重
  转义成字面 `\U...`。
  门禁：pytest 1198（含 F2-C 新测 +10）/ 72 skip；真容器 e2e 待手测。
- **R4 手测三轮收官（2026-09-08/09，批次 field-fixes-r4-1/2/3/4 全合入）**：
  R4 面全验收 + 远程链**真机首验**（nas = Debian 13/zsh 真远程机，非 WSL
  自演）。修复账：一轮 #1/#4/#5（`27adac6` 会话列表容错/远程浏览禁用/
  title 防护）；二轮 #1/#5（`31b50f1` recent 机器感知 + path_exists 按
  target 探活 + 跨机自动切换）；#3（`0cc241d` GatewayPortError WSL2/HNS
  指引）；r4-3（`c54579b` 图标带名 + 切换去硬编码）；**r4-4 本批三修**：
  **#7 ssh 远端参数 shell 转义**——ssh 把 host 后 token 拼成一条命令串由
  远端登录 shell 二次解析，host-mcp URL 的 `?` 在 zsh 当通配符直接
  "no matches found"（bash 无匹配原样透传——WSL 门禁全绿、nas 一击即中；
  zsh 是第一只真测试机）。shell_quote 惰性字符集裸传保持 argv 形状字节
  稳定、其余 POSIX 单引号包裹；spawn_pieces 收敛到 spawn_argv 单一构造点
  （双实现正是漂移温床）；同批：Remote target 跳过 --host-mcp-url 注入
  （URL 指本机回环，远端容器内 host.docker.internal 解析到远端主机——
  不可达噪音，远端容器按 whitelist-off 语义运行）+ 修 develop 既有
  Windows 红测（SYS_SSH 绝对路径钉死后断言没跟，Linux 门禁绿掩盖——
  cfg 盲区再现）。**#8 normalizePath 保留远端 POSIX 形态**——G-07 本地
  规约在 Windows 无差别翻斜杠，远端工作区入 history 即 `\home\…`：徽章/
  自动切换双失效 + 本机探活误报「已移动或删除」；sameWorkspace 远端比对
  改大小写敏感（远端是 Linux fs）。**#9 未出生工作区不留 history**——
  launcher 槽本身是 workspace 实例（出生通道），失败路径照进 recent；
  doSave 过滤当前 launcher id，晋升实例保留 id 出生后补记。环境侧工程：
  nas 装 CLI（本地 wheel + scp + `~/.zshenv`——zsh 非交互 ssh 不读
  .zshrc）+ `docker save|ssh docker load` 运 super-claude 镜像。
  **D3 HNS 数据点**：47000-47999 整段被 Windows HNS 动态保留（netsh
  excludedportrange 实证；容器 HostConfig.PortBindings 在而
  NetworkSettings.Ports 空 = 静默死），wsl --shutdown + 重启 Docker
  Desktop + 关闭重开工作区后恢复——**分配时 bind-probe 防不住**（用户态
  bind 可过、Docker 的 HNS 绑定静默死）。PASS 面：A1/A3/B3/B4/C3/C4/
  D1/D2/D3/F1；A2/A4/E1-E3 未测（可选）。backlog：预检失败页缺「清除
  记录」入口 / HNS 活映射校验（启动后验 NetworkSettings，死绑定→#3 指引
  或换口重建）/ 远端 bootstrap G7（pip 装的 CLI 无 bundle，`aisc build`
  裸远端不可用，镜像靠 save|load 运输）/ command-not-found 报错直说远端
  未装 CLI / recent 不记机器归属（多机时跨机点击切错机风险）。
  手测清单 `docs/plans/2.1.10-dev-plans/r4-manual-test-round3.md`。
  门禁：cargo（lib 305 + 集成 30）/ vitest 441 / vue-tsc 全绿。
- **R2 手测自动化（2026-09-07 深夜，用户授权全代测）**：三层替代人工——
  ①**Rust 真 SSH 集成**（`tests/serve_ssh.rs`，AISC_TEST_SSH/RUNTIME_ID 门控）：
  0.62s 全环 PASS（PS1/命令执行输出/G1 resize/kill-exit）；排查两坑：readline
  逐字着色打散回显（断言改连续 marker 行）、kill 后 waiter 在 EOF-but-Running
  settle 死循环（`InteractiveStreamHandle.wait_exit` 观察 kill 快退——kill 语义
  =断流、exec 容器内继续）。②**真容器 e2e**：serve PTY 命令执行输出双 MARKER
  实证。③**UI 面 CDP 自动化**（`scripts/r2-ui-cdp-test.py`，WebView2
  remote-debugging-port 9223 + vite `/@id/` 动态 import invoke/Channel）：
  **真实 Windows Workbench 进程内** target_set(wsl) → open_session(Remote:
  Windows→ssh→WSL serve→Docker) state=running → PtyEvent 流经 Channel 到前端
  → write_session 命令执行输出确认 → resize_session → close/exit 事件 →
  target_clear，**FULL PASS**。途中根治一产品 bug：**Windows GUI 进程 PATH
  可能解析到 Git msys ssh**——`CliTarget::Remote` 在 Windows 固定用
  `C:\Windows\System32\OpenSSH\ssh.exe` 绝对路径。xterm 像素渲染未自动化
  （组件逻辑 vitest 覆盖）。重跑手册 `scripts/README-r2-tests.md`。
- **R1 serve 通道 + 传输抽象（D-7，2026-09-07）**：双通道模型落地——低频
  控制面 per-op ssh / 流式面 serve 长驻。三件：
  **R1a** `aisc serve --stdio`（Python，`7112e18`）：帧协议 v1（ready 横幅
  serve_protocol+cli_version 配对握手 → 请求/响应单帧承载 envelope →
  log/event 帧类型预留）；op 直调 application 层（version/doctor/ps，doctor
  exit_code 保真）；坏帧/未知 op 回错误帧进程不死；EOF/SIGINT/SIGTERM 优雅
  退出；stdio 无 token（D-7：SSH 即认证，TCP 模式须重新裁决）。9 用例。
  **R1b** `CliTarget` 抽象（`02a663f`）：`run_control_target/_input_target`
  新入口；`run_control_inner` 参数化（Local 原样 / Remote=ssh
  -p/-i/BatchMode=yes/ConnectTimeout=15 host aisc argv）；旧签名 wrapper
  保留，41 调用点零改动零行为变化；KI-6 PATH 注入仅 Local；4 个 argv 形状
  单测。
  **R1c** Rust serve 客户端（`540a6b2`）：`ServeSession`（spawn_local/
  spawn_ssh 复用 spawn_pieces）；握手硬门 serve_protocol==1、cli_version
  记录展示（AISC 兼容面=envelope 协议+caps，与 VS Code commit 等值配对
  设计源不同）；id 关联 + 陈旧帧跳过 + log/event 透明略过；shutdown EOF
  优雅 + 3s 宽限。线级函数流泛型 duplex 可测（6 单测）+ AISC_TEST_CLI 真进程
  腿（venv aisc 三 op 往返 4s 跨语言实证）。坑：duplex 对端互通——client 读
  自己写的帧永久阻塞（首轮测试卡死源）。
  本地门：cargo 297 / vitest 439 / pytest 1197 全绿。**A5 手测 PASS（双条）**：
  ①本地直连（用户执行，version+ps 双帧干净往返）；②真 SSH 链路——WSL 内
  一次性 sshd :2222（22 被 Windows 侧占用反射进 WSL，bind 失败，换口绕开）+
  BatchMode 公钥认证，serve 帧协议跨机端到端（ready+version/doctor envelope）。
  坑入库：WSL 内 ss 无监听者但 bind 22 报 already-in-use = Windows 端口占用
  投射（phantom 端口坑近亲）。
