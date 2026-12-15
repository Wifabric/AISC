> 原日志 L1378–1527 · [时间线](../../DEVLOG.md)

# v2.1.11-dev (2026-09-10 ~) — Provider 体验 · UI 对标 · 历史生命周期（分支 p1-quick-batch）

> 规划入口：`docs/plans/2.1.11-dev-plans/`（README 阶段表 + decisions.md）。
> VERSION 冻结前保持 2.1.10.dev0。P1 收官记录见
> `p1-manual-test.md`（r1-r8 全 PASS）；S2 传输统一见 D-5。
> 封版与发布补记（2026-09-16 补录）：封版提交 0db2b13（四件套冻结 +
> plans 归档，2026-09-12），dash tag `v2.1.11-dev` 打于该提交，GitHub
> Pre-release「AISC v2.1.11-dev Preview」当日发布（资产 NSIS setup.exe
> + sha256.txt，沿 2.1.9 先例取 NSIS lane 产物手工附上）。2026-09-16
> 裁决：2.1.11 final 不再单独发，该 Preview 即 2.1.11 最终对外产物
> （0.1.0 D-1）。

- **P1-1 provider API key 显隐（六层链 + 四轮修复）**：编辑已配置
  provider 的 key 字段占位态「已配置——留空保存不变」+ 眼睛按钮按需
  取回明文（ProviderEditPage → ccSwitchUi.revealKey → Rust
  `reveal_id` → CLI `list --reveal-id` → 容器 adapter 命中行附全文，
  其余行与所有快照恒掩码；SQLite WAL 宿主直读不可靠故走容器 adapter）。
  手测八轮揪出三层真凶：①输入框宽度 r2-r4 三连修，终局
  `.field > span.key-row`（0,2,1）压过标签规则的 `width:90px;
  flex:none`（0,1,1）；②眼睛无声无息 = Rust `CcSwitchProvider` 缺
  `api_key` 字段 serde 静默剥明文（`8c7c860`——教训：端到端验证必须
  穿透到消费端，此前只验到 CLI 层）；③17:00 两次瞬时失败 = 容器内
  cc-switch daemon WAL checkpoint 锁 `mode=ro` 连接——`read_snapshot`
  改 `mode=rw+query_only`（可参与恢复、语句级写保护不变）+ 三次退避
  （`42a5dc5`）。失败可见化三件套（r5 `af16a15`）：store 不吞错 +
  banner 渲染 technical_detail 第二行 + 取回中脉冲。
- **P1-2 spool 回放顶部空白根治**（`5916605`）：linearize 过滤器
  剥离屏幕编排序列——加载更早输出后顶部不再出现大片空白。
- **P1-3 忘记/清除记录生命周期治理**（`6034a53`）：勾选清理（默认勾，
  绝不碰工作区用户文件）+ 先导出 zip（Tauri save dialog）。
- **r4 增补·搬迁工作区 recent 守门**（`edd534c`）：Enter 快捷键绕过
  禁用按钮直启 → docker `-v` 静默重建旧路径为空目录。`startEnabled`
  判定提升进 workspaceRuntime store，按钮/Enter/store action 三处同源。
- **r6 增补·serve 闸门放行 envelope 子命令**（`682b7a4`）：远程
  provider 全不可用真凶——`_SERVE_CLI_DENY` 按顶层命令一刀切拒绝
  `cc-switch`（设计意图拦裸 TUI，误伤 workbench 驱动的六个 envelope
  子命令）。allowlist 化（default-deny 不变）+ 测试以「报错文案是否
  含 cannot run over serve」钉住闸门内外。远端交付：CLI 包 rsync 到
  NAS + 镜像重建（NAS docker daemon 死代理 `127.0.0.1:7897` 拦拉取，
  本机 `docker save|load` 推 node:20-slim + legacy builder 绕过）。
- **r7 增补·本地 provider 切驻留 serve（传输统一 step 1，`e1c9df5`）**：
  用户实测远程 provider 比本地快且全生效——远程 D-10 驻留 serve op
  进程内分发，本地逐次 spawn 冷启 aisc.exe（PyInstaller 解压+解释器+
  Defender ~0.5-1s 启动税）。两步走裁决（decisions.md D-5）：step 1
  仅 provider 操作切池化 serve（ServePool 扩 `local:<path>` 键 +
  `cli_op_target` 双侧统一分发 + `run_serve_op_target` trace/log 对齐
  包装）；实测冷 534ms / 热 10ms（原 ~1.4s）。配套：spawn 补 KI-6
  docker PATH（本地 serve 的 docker exec 子进程依赖）；
  `drain_pool` 挂 RunEvent::Exit（statics 不 Drop——测试实证不排水
  会孤儿化 aisc.exe 子进程）；门控测试两连 op 共享一会话 + 显式排水。
  **step 2（全部命令迁移 + banner 版本配对驱逐 + --events 通道裁决）
  独立分支下轮**。
- **r8·build-cli 前置检测**（`1a91850`）：现场教训——CLI 源码改动
  （serve.py 闸门）只同步远程包未重建本地 sidecar，r7 新路由跑旧闸门
  复现远程同款报错；且运行中 Workbench 驻留 serve 锁
  target\debug\aisc.exe，构建 Copy-Item 半途失败留半同步态。前置检测：
  发现运行中 aisc.exe 即拒绝构建。
- **Shell 重设计 W1（浮窗化，分支并入 p2-ui-palette 收口 `e8372f7`）**：
  rail 底部 ⚙ 设置 + 📊 数据看板（VS Code activity bar 底部位）；
  FloatingPane 浮窗宿主（scrim+固定占地+内部滚动+Esc/背板/×，随
  ui.font_scale 缩放）；设置/网络用量从工作区条哨兵 tab 降为浮窗，
  工作区在其下持续渲染；工作区条哨兵 chips/×/▾ 菜单全套退役。
- **Shell 重设计 W2+W3（菜单栏 + 一窗一工作区，分支 shell-w2-menubar，
  `e6cab9f..4b2ebd4` 十二提交，手测 r1-r11 PASS）**：
  **W2**：内嵌菜单条 操作/编辑/帮助（裁决 a/b——「操作」四条目：新建
  窗口/从文件夹打开/最近/远程机器；下拉 teleport + useTeleportedZoom
  共享 composable，teleport 逃逸 zoom 三连坑根治）；全局状态标签随
  工作区条退役移入菜单栏右端。**W3（裁决 c）**：lib/workspaceWindow
  WebviewWindow 工厂（?workspace=/?machine= 带参启动、继承开窗者尺
  寸、capabilities 扩 ws-*）；boot 参数直达工作区（consumeBootParams，
  工作区层等 settle 才揭+fade，无 picker 闪帧）；退出分叉——子窗
  closeWindowScoped 作用域收尾（关本窗会话→stop→remove→自毁；hide
  走 Rust 直呼，G-07「close pending 期间 JS hide IPC 失效」坑复现后
  暴露 hide_window 命令），主窗原流；**WorkspaceBar 整文件退役**、
  Ctrl+PgDn/Alt+1..9 跨工作区快捷键随裁决退役。**按窗隔离驱动
  target（r3 架构刀）**：WindowTargets(label→机器)+resolve_target_for，
  target_get/set/clear 按调用窗注入；远程/本地窗口并开互不干扰——
  根治「点远程关本地」（全局 target 下本地轮询被改道远程注册表，
  reconcile 回收『消失』容器）。**最近列表**：VS Code 二级悬浮
  （本地/远程分类徽章、双行条目）；失效路径治理三入口同体验
  （InvalidPathDialog 浮层化——openLauncher 劫持曾让无条可回的
  已开工作区孤儿化，r11 根治）。门禁：cargo 净 / vitest 480。
- **环境性事故两起（C:→D: 搬迁余震）**：editable install 仍指 C 盘
  旧仓库（6 测 ModuleNotFoundError）→ 重装指向 D 盘；`target/debug`
  构建脚本产物全带 C: 绝对路径（tauri permissions 读取失败，cargo
  指纹不含路径不重跑）→ 清 target 重编，手工保住 aisc.exe/aisc-bundle
  两工件归位。

- **S2 传输统一（D-5 step 2，分支 unify-serve-step2，`b434083`+`b903036`）**：
  `run_control_target`/`run_control_input_target` Local 臂整体翻到池化驻留
  serve——一处覆盖 28 调用点零调用面改动，本地/远程同池同闸门同驱逐
  语义；r7 特例入口折叠删除。**版本配对驱逐**：池条目记 spawn 时 exe
  mtime，变化即驱逐重建（dev 重建/build-cli 自动换新）。`--events` argv
  兜底回落逐次 spawn（唯一生产用户 build 本走独立 runner）。手测两轮
  揪出三个跨层真凶：①serve `_frame` ensure_ascii=False 在 zh-CN Windows
  按 GBK 写 CJK 帧（doctor「Not Linux —」触发），Rust 严格 UTF-8 reader
  首字节撕裂会话——单发命令无害纯因 envelope 层 ensure_ascii=True，
  serve 是漏网；修 `_frame` 全 ASCII 逃义（新旧互通）+ cmd_serve stdio
  reconfigure utf-8 + spawn PYTHONUTF8 次级防线（app 级 #61 只靠继承，
  cargo test 无启动钩子正是取证入口）。②cli op 外层 envelope
  meta.command 写成 op 名，doctor.rs/cache.rs 校验内层名——「unexpected
  command: cli」本地远程同病（远程 D-10 时代即存在无人触发）；修
  `_run_op` 对 cli op 透传 argv[0]（传输不改写命令身份），pytest 钉
  version/doctor/ps 三例。③测试 panic 路径漏排水 → 进程被未排水 serve
  管道拖住假挂 678s；门控测试体进 tokio::spawn + drain_pool 必达。
  远程交付：NAS 包两次 rsync（闸门修复午后/透传+UTF-8 晚间——踩坑
  促成 todo「远程 CLI 版本配对/自动同步」）。手测 PASS：本地全命令/
  doctor/远程 provider+诊断/build 流/PTY。门禁：pytest 1220 / cargo
  lib 308 / 门控 3 测 8.5s 零孤儿 / vitest 471。

- **P2-1..P2-3 反馈语法与 Shell 骨架（`5f90c23..9eead71` 三批并入）**：
  全局 Toast 原语（底部居中 / progress 形态 / 随 UI 字号缩放）+ 空态
  全带 CTA；topbar 整行退役（status 右移工作区条、窗口标题承继身份）；
  rail 图标化常驻 activity bar + Ctrl+B。
- **P2-4 命令面板 + P2-5 设置页重构（`ec657ea..76b168f`）**：Ctrl+Shift+P
  注册表驱动命令面板（二级拆分子步骤、teleport 逃逸 zoom 与浮窗同源
  共治）；设置页 VS Code 式左导航右内容 + 搜索（手测揪出
  docker_available 蛇形序列化——调用返回序列化不吃参数 rename——/
  死设置项退役 / 焦点环负偏移防越界三案）。
- **P3 Provider 模型热切换（分支 p3-model-shim，`dbf8b55..07261c0` 十八
  提交，手测 r1-r10 PASS，merge `07c131b`）**：调研定论——两 CLI env
  均无原生热重载（claude 仅 hooks/权限/键位/主题热载），会话内实时变化
  **只能走传输层**；provider 间路由本已热（本地代理换上游）。实施：
  容器内 `aisc-model-shim`（占 1572x 历史端口——运行中会话内存 env 指向
  那里；按当前 provider 角色表重写请求体 model 字段，fail-open）+ worker
  挪 1570x（entrypoint 拓扑先于 daemon）+ 跨代 `shim-heal`。手测十轮连破
  五案：①fetch-models 401（行 auth 段被官方 live 同步成当前 provider key
  ——行自有 TOML key 优先 + PROXY_MANAGED 跳过；同治 reveal 错 key 与编辑
  烧错 key）；②default 幽灵卡片（官方 CLI 自动导入 mcp-only 引导存根，
  created_at=NULL 取证——op_list 前置只读预检清扫）；③codex 整代绕过
  shim（持久卷跨代 1570x 残留——entrypoint 启动自愈）；④「stream
  disconnected」（Rust 边界 CcSwitchProvider 剥掉 api_format 等八字段——
  编辑按 codex 默认值回存把 anthropic 行改成 responses 线规→上游 404 以
  HTTP 200+JSON 错误体返回——结构体补齐透传 + CcSwitchCatalogEntry）；
  ⑤三方互切 401（worker 仅在 enable 时刻从 live auth.json 捕获 token 而
  无头官方 switch 从不写它——disable/enable 之间同步行 key + 行 auth 段
  归一 + fast-path/edit 路径同治）。可见性：切换 toast 与当前卡片带
  「实际模型」；官方直连品牌 SVG；映射表四盒对齐（border-box 无全局
  重置三连坑收官 r7-r10）。手测文化沉淀：容器排障五诀入库记忆。
- **v2.1.11.dev0 封版（2026-09-12）**：四件套冻结（VERSION /
  tauri 2.1.11-dev / envelope fixture 三处 / notes
  `docs/releases/v2.1.11.dev0.md`——主题「传输统一收口 · Shell 对标
  VS Code · Provider 模型热切换」）+ plans 归档
  `docs/archive/2.1.11-dev-plans/`。周期总账：P1 八轮（key 显隐六层链/
  spool 空白/生命周期治理/recent 守门/serve 闸门/传输统一两步）+ Shell
  W1-W3 + P2-1..5 + P3 r1-r10。门禁：pytest **1235** / vitest **481**
  （假绿治理：jsdom scrollIntoView stub）/ cargo lib 309。遗留：Slurm/PBS
  调研阻塞用户工作流输入（顺延下周期）。
