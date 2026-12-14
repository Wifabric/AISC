> 原日志 L1820–1990 · [时间线](../../DEVLOG.md)

# v2.1.9-dev (2026-08-20 ~) — 四挂账清偿 · nairong 根因链 · 构建韧性 · 优化批次（分支 develop）

> 规划入口：`docs/plans/2.1.9-dev-plans/`（README 阶段表 + decisions.md D-1..D-13 +
> opt-batch-spec.md + f1-f2-design.md + provider-parity-design.md + f1-f2-field-fixes.md +
> **perf-batch-spec.md**）。VERSION 冻结前保持 2.1.8.dev0。

- **T1-T6（四挂账统一清偿）**：#53 隔离测试钉第二 tempdir；#50 ble.sh 移除（vendor +
  门控 + D-1 修订）；#3 归因全量修复（R1 容器登记桥 / R2 env 兜底 / R3 呈现层按 D-6
  降级）；#28 VM 闪烁主攻（fit 遥测 + 振荡自诊断浮层 + sticky cell 冷却）；T5 全矩阵
  回归收口；T6 变更页朴素化（归因呈现降级，D-6）。
- **nairong #61 三轮根因链（hotfix）**：bash 零输出退出 → HOTFIX1（fit 方向，证伪回滚）
  → HOTFIX2（传输异常捕获 + stderr 可见性——本轮回溯发现了真凶）→ HOTFIX3 **根因**：
  zh-CN 下 docker-py `from_env()` 读 docker context `meta.json` 不带 encoding → GBK
  UnicodeDecodeError → sidecar 崩溃 exit 1 零输出。三层修复：`docker.from_env` 安全
  工厂（任意异常回退 npipe 默认端点，docker_.py + docker_gateway.py 双侧）、pty.rs
  stderr 改 piped 并作为 Output 事件入流（真实 TTY 交错语义）、session 生命周期落
  时间线（session_exit info/error）。`lib.rs` `ensure_sidecar_utf8()`（PYTHONUTF8=1）
  进程级兜底。用户 VM 中文用户名路径复现 PASS 确认（2026-09-01 前）。
- **T7（D-8）**：zsh 换默认 shell 后 help 教学引导缺失 → aisc-zshrc §7 help() 以
  `__AISC_TUTORIAL_EOF__` heredoc 逐字节复刻 tutorial.py `_TUTORIAL`（SSOT 防漂移测试
  三连：zshrc help 存在 / heredoc==_TUTORIAL / bash env 回退）。
- **T8（D-9）构建网络韧性硬化**：Dockerfile 全动作审查出 CN 网络五个无兜底点。修复：
  apt 重试×3 循环、pip 清华源兜底、npm 三坑落地（`npm i -g file.tgz` 同名平台包冲突 /
  `npm cache add`+`--offline`=ENOTCACHED 无 packument / 终局=file: manifest + alias key
  装进 /opt/aisc/npm + symlink——**离线重装实证通过**）、yazi 预设经 ghproxy 链、
  geodata 下载清理；宿主侧 `stage-npm.sh`（PY 探针绕 WindowsApps stub、多架构、
  `npm:` alias spec 解析、skip-if-current）+ `_ensure_base_image` 镜像链预拉
  （本地命中跳过 → 三镜像链 600s → tag 本地名，失败给 registry-mirrors 三段指引）。
  中毒链演练 + 离线全量重装验证。CI Windows Docker 冷启动竞态 → 就绪门（30×10s，
  `b4dd1e8` 后四 lane 稳定绿）。
- **F1/F2 设计定稿（D-10，未实施）**：F2 宿主工具 MCP（streamable-http + 白名单 +
  只读筛，streamable-http 是 Rust 侧第一个本地监听服务；P0 通道 PoC 待实测）先于
  F1 SSH 双向同步（mutagen，影子目录=真工作区→身份链 11 触点零改动）。裁决表 +
  安全模型 + 待决问题五项全档 `f1-f2-design.md`。用户裁定：**优化批次优先于新功能**。
- **优化批次规格冻结（D-11）**：三路只读探针（前端流/渲染/分屏 · provider 链/daemon ·
  性能旋钮/缓存/冷启动）+ 用户五条报障 + 五点裁决 → `opt-batch-spec.md` O1-O9 合并
  规格 + §G 八条实施红线。关键实证：分屏 × 与滚动条 z11 同 stacking context 6px 重叠带、
  渲染路径零遥测、外层 30s < 内层串行舞步可超 30s、daemon 无 watchdog 被 OOM 即静默躺平、
  build cache 6.7GB 无 UI 入口、冷启动 70s 中全量复制占 29s。
- **O1（`ee62b07`）分屏 × z 序修复**：`.pane-close` right 4→18px 让出 xterm 滚动条带 +
  z 2→--z-overlay(20) 恒可点；截断角标 right 10→48px 错位。几何契约钉进
  paneCloseHit.test.ts（源码契约扫描 + 真挂载点击双范式——jsdom 无布局，几何断言沿
  tokens.test.ts 源码扫描范式）。
- **O3（`e664208`）渲染路径三态遥测**：mountWebgl 成功/构造失败/context-loss 经 store
  choke point `logRendererEvent` 落共享时间线（组件不直接 import logUiEvent，沿
  logTerminalResizeError 层契约）；事件带 WEBGL_debug_renderer_info 摘要 + 软渲染判定
  （SwiftShader/llvmpipe 低配信号）；fit 遥测行补 renderer 字段。
- **O9（`7fd6111`）取消懒布局**：用户直接下令。重开工作区全量恢复——initTabs 删 lazy
  分支 + wakeDormantTab、activateTab 删唤醒路径、TabSessionState 删 "dormant" 枚举、
  TabBar/i18n 双语同步收缩；layoutLazyRestore.test.ts 改写 layoutRestore.test.ts
  （全量恢复语义：每 tab 立即开 session、重激活不双开）。
- **O2（`8ca2423`）输出截断 → 磁盘 spool**：用户裁决"难道就非截断不可吗"的终局答案。
  Rust：PtyEvent::Output 带全局 raw offset（stdout/stderr 双泵共享 SpoolWriter 互斥
  推进）；`<数据根>/sessions/<sid>.spool` 追加写（unix 0600），写失败降级内存-only +
  一次性时间线事件；offset/committed 分离防半写错位回放；新 ipc `session_read_spool`
  （≤2MiB/页）；spool 随 entry 生命周期删除（ack/close/TTL sweep）+ 启动清扫 24h 残留。
  TS：streamBuffer offsets 平行数组（headOffset 锚点）；常驻截断角标改"加载更早"按钮
  （活会话限定）——clear + spool 段 64KiB 分块 + 窗口全量重放，consumed 重置到 cursor
  活流无缝续接；eof/失败禁用。三不变式（streamCursor 单调/每帧单响应式替换/服务端阻塞
  背压）全保持。**顺手修存量 bug**：session.rs `snapshot_serializes_camel_case` 缺
  闭合 `}` 致其后 5 个测试被吞成嵌套函数从未运行（复活首跑即暴露
  shutdown_request 的 JSON 转义存量错，一并修复）。
- **本地门（每项独立 commit 前）**：vitest 422 / vue-tsc 干净 / cargo 262+25 集成 /
  pytest 全量绿。O5-O8 待实施；外部证据待收：8G 笔记本 doctor 导出（O5）、长对话
  恢复复现样本（独立 bug）。
- **手测反馈批次（`1775fe2`，2026-09-02 八条反馈）**：O1（×可点 + Ctrl+Shift+W）、
  O3（renderer_mount 33 次落时间线，Intel Arc D3D11 硬渲）手测 PASS；三项行为修正：
  **O9 r2**（用户裁决升级——重开工作区不恢复布局，恒全新默认单 bash tab，r1 全量
  恢复被否）；**#4** 新建 agent 分屏"加载动画"感 = B-05 首帧 resize veil（全新 term
  无 stale grid 可盖 → 删首帧 veil，re-show 保留）；**#5c** narrowTui 去 bash 豁免
  （bash 内嵌 claude/codex TUI 同样乱码，<60 列一律 overlay）。诊断定性三条：#5b
  "分屏后长间隔自动重绘"= claude 自身 TUI 空闲点重绘（上游行为）；#6"反复输出"
  图中为 Claude Code 后台 agent 正常进度块（各仅一次）；日志实证 O6 铁证——
  aisc.log 单文件 `cli_exit` 555 / `op` 540（轮询链海量 spawn）。待用户裁决：
  #5a bash 内唤起 agent 的 scrollback 混看（语义/产品题）、#8 变更页"⇄ 移动"
  类型标签去留。
- **两项用户裁决落地（`49dc539`）**：**#8 误报根治**（用户指认该文件实为 claude
  新生成）——agent 原子写 = 写临时文件 → rename 成正式名，notify 的 From(temp)
  半边被 is_temp_file 过滤吞掉、孤儿 To 被判 renamed → 新文件误标"⇄ 移动"；
  TempRenameTracker 让 1s 窗内配对的 To 判 created（真 mv 语义不变，watcher
  +3 单测）。**#5a 滚动回看指示器**（裁决：不唤起清屏）——视口位于活尾部之上
  时左上角 chip"已上滚 N 行（正在查看历史输出）"+ 一键回到底部，挂
  .xterm-viewport 原生 scroll 事件。本地门：vitest 421 / vue-tsc / cargo 265。
- **第二轮手测反馈（`fa66d6a` + `00c67ab`）**：**#1b codex 新文件误标"修改"**——
  codex 写新文件 = Create → Modify(Data) 事件对，ChangeBatcher 裸 last-write-wins
  让 modified 覆盖 created；改批次内类型格合并（出生粘性/删除终态/rename 高于写，
  watcher +2 单测）。**#5a 裁决反转**（指示器实测未生效——xterm 6 的滚动节点
  已不是 .xterm-viewport，且用户判定不必要）→ 撤 scrollback-chip，改为三
  wrapper（claude/codex/cc-switch）手动唤起即 clear（含 E3 回滚区）；判据
  AISC_AGENT——agent 页签直启（session wrapper 注入自身名）不清屏，bash 会话
  （继承 bash）与外部手动（未注入）清屏。vendor-refresh 重校验 1513 files。
  **镜像重建 + 手测 PASS（2026-09-02）**：cls 生效、codex 新文件正确显示
  ＋新建；期间揪出暂存失同步问题——target/debug/aisc-bundle 的 wrapper 三副本
  STALE（首次"没效果"的根因），同步后重建 `super-claude:latest` 并容器内验证。
  **13 commit 推送 + 四 lane CI 全绿**（Workbench/CLI sidecar/Bundle/NSIS）。
- **O5（`8027de7`）cc-switch daemon 60s 健康巡检自愈**：entrypoint 后台循环
  （探测 status → 失联则 stop 清 pidfile → start --detach → 就绪等待 → 重跑
  reconcile 幂等收敛），日志 /tmp/cc-switch-patrol.log，AISC_CC_SWITCH_PATROL=off
  可关。探针快照校对（§G.8）：spec 中"real 判定依赖 base_url 可解析"实证不
  成立（实际只查 env/TOML 键存在）——判定保持现状。**容器内注入验证 PASS**：
  kill -9 daemon → Connection refused → 巡检 60s 窗内恢复新 daemon 进程 +
  reconcile 执行（裸容器 current=official 正确 disable）。8G 笔记本实机复验
  待外部证据（doctor 导出）。
- **O4（`dd2ff9b`）provider 切换链重构**：改前基线（op 遥测）n=10 p50=1455ms
  p95=9700ms 双峰。容器侧四刀——① codex 在线 /models 抓取（每候选 6s×2 串联）
  移出切换主路径：静态 catalog 同步落盘（零网络）+ `_spawn_catalog_refresh`
  后台 spawn `catalog-sync --live` 异步合并；② 幂等快路径单次 TCP 探测；
  ③ `_recover_route` 盲睡 1.0s → daemon 就绪轮询；④ `_real_run_cli/_raw`
  per-hop duration trace（/tmp/aisc-provider-trace.log）。超时对齐：网络移出后
  内层最坏 ≈11s+恢复余量 < Rust 30s，外层不动。前端 busyOp 语义化（fetch
  只读解禁全面板）+ 切换中实时计时横幅（无流式事件下的诚实进度）。
  **A/B 实测（同容器同 db）**：挂起端点直调旧 `_live_fetch_catalog_ids` =
  **12074ms**（每候选 6s 超时串联，p95 9.7s 场景完美复现）；新主路径
  **稳态 110-115ms / 冷启 486-747ms，网络恒 0**（结构性移除）；同环境旧版
  稳态 128-463ms。本地门：adapter 69（+3 新测：主路径零网络/spawn 静默/
  单探）/ pytest 1084 / vitest 421 / vue-tsc 干净。镜像已重建（O5+O4 叠加），
  与 O5 合并交用户手测。
- **第三轮手测（2026-09-02 晚）**：用户报切换/取消代理依旧 ~10s。日志取证
  `op cc-switch 8330/9275ms`（14:01Z）确凿；但容器内新代码 A/B 实测主路径
  110-180ms（exec 链 177ms + provider list 45ms），结论——**用户容器锁定旧
  镜像**（O4 镜像 21:0x 重建，runtime 容器是 19:4x cls 版启动的，未 remove+
  start 吃不到新 provider）→ 指引用户重建容器复测。**产品缺陷记 backlog**：
  镜像更新对已存在容器不可见（启动时比对 image id 提示重建，归 O8/后续）。
  fetch-models 成功反馈落地（`009b3f2`，绿色 hint.ok + i18n 双语）——此前
  仅失败有提示。O5 用户采纳注入验证免测。
- **O4 r2（`2294348`）舞步重排根治 8-9s 切换**：用户复测"重启 npm run dev
  依旧 ~8s"（重启前端不换容器，且——更关键——慢的根因根本不在镜像新旧）。
  全链自建 runtime 复现 8.5s → 二分法排除（key 网络验证/PID1 全 env/subprocess
  形态/provider 进程上下文/连打锁竞争逐一 320ms）→ **完整舞步复刻实锤**：
  上游 cc-switch 5.10.4 在 proxy disable 紧跟 provider switch 时，switch 的
  daemon 交互阻塞 ~6.5s（disable 触发 worker teardown，switch 等超时回退）。
  绕法 = 舞步重排 switch → disable → enable（§G.7 只绕不改；token 捕获
  不变量与全部失败恢复路径保持）。**端到端 4 轮：8.5s → 2.2s**，路由终态
  健康。O4 r1 的容器侧优化（catalog 移出/单探/轮询/trace）全部保留——trace
  正是这次根因定位的功臣。镜像重建中。
- **推送事故与修复（2026-09-02 深夜）**：13 commit 推送后三条 lane（Bundle/
  Workbench/NSIS）类型失败——dd2ff9b 提交 O4 时**漏 add ccSwitchUi.ts**，
  busyOp 定义留在本地而引用随 009b3f2 入库；本地 vue-tsc 因工作区文件齐全
  一直干净遮住了缺口。补提交（`35043e7`）+ 教训记入 commit message：commit
  前核对 staged 清单覆盖 message 声称的全部文件。
- **O6（`96a7ff0` + doctor 提交）轮询自适应退避 + WSL 内存引导**：纯函数
  pollBackoff 状态机（单次慢刷新 >1.5s 升档 5s→10s→20s，连续 3 次快 <1s
  降一档，快机恒 5s 零变化；失败也计时——超时是最强慢信号）+ useRuntimePolling
  接线 + 5 单测；doctor 新增 wsl-memory 检查（Windows ≤8GB 且 .wslconfig 无
  memory 上限 → WARN + 建议片段，advisory 永不阻断；ctypes GlobalMemoryStatusEx
  无新依赖；8 单测含大小写/节外行/平台注入）。**O6b 记 backlog**：lease 心跳
  每 15s spawn 完整 aisc.exe 只为文件 mtime 续期（lease.rs 文档实证）——Rust
  直写可根治（每工作区每小时省 240 次进程 spawn），跨 Python 域契约需单独
  实施与契约测试。
- **O7（`f67d9e0`）build cache 清理产品化**：application 层 cache_usage +
  docker_cache_cleanup（builder prune + dangling 镜像，均 --filter until=；
  不变量钉死：绝不 system prune、绝不 -a、<1h 拒绝）+ maintenance 新子命令；
  Rust cache.rs（doctor.rs 同模式 envelope 校验）；设置页新"磁盘与缓存"组
  （df 四行摘要 + 刷新 + 确认一键清理 24h + 清理日志），settings store 层
  契约。真机 df 冒烟 ✓（本机 Images 2.6GB/Build Cache 6.7GB 4.1GB 可回收）。
  sidecar 重建（PyInstaller）+ 三处同步（binaries/target debug/bundle）。
  单测：pytest 8 + cargo 5；vitest 426。O7b doctor 阈值检查项记 backlog
  （df 已在卡片可见，阈值提示收益小）。
- **O8（`f1d95be` + 两补丁）冷启动两刀 + 实证基线修正**：本机实测首启
  22.6s（含全量复制）/ 二次冷启动 **1.9s**——spec 的 70s 分解（复制 29s/
  daemon 10s/mihomo 12s）是慢速 bind mount + proxy 首启的极端场景，跳过门
  与 daemon 就绪轮询本已达标（快照漂移记录，daemon 等待无需改）。两刀：
  ① factory-version 变化从"仅提示"升级为出厂资产增量同步（cp -ru 只写
  新增/更新，范围限 skills/plugins/commands；用户自建不删不动；顶层用户态
  绝不触碰）+ FV 推进写后校验重试；② mihomo 探测 3x(4s+10s)→3x(3s+8s)。
  **容器内终验 PASS**：假 FV → restart → FV 前进至镜像版 + USER-OWNED 文件
  保留；二次冷启动 1.86s 无回归。验证插曲：诊断中发现前几轮"FV 写失败"
  实为验证 exec 早于 entrypoint 写入（grep 匹配旧日志提前放行）——时间线
  错觉非真故障；diag 铁证 cat 写 rc=0 且读回相等。**至此 opt-batch O1-O9
  全部完成。**

> 原日志 L3575–4434 · [时间线](../../DEVLOG.md)

# PP (2026-09-03) — Provider 页对标 cc-switch 桌面端（D-12，P1-P4）

opt-batch 收口后按用户指令开工。四段全部落地：

- **P1（`c523ae4`）数据契约**：provider_view 透出 api_format（优先级
  meta>preset>agent 默认；claude=anthropic、codex=openai_responses，双侧
  都露的裁决）/notes/website_url/icon/icon_color/codex model_catalog；
  read_snapshot 扩列；_db_merge_row_extra（meta+显示列舞步后一次性回写
  ——edit 的 delete→re-add 会重置全部）；patch 白名单扩展（api_format
  三枚举校验/model_catalog 清洗）；+6 契约测试，_install_dance_cli 使
  fake add 同步写 db、舞步可经 view 断言。adapter 75 全绿。
- **P2（`70cafc7`）ProviderEditPage**：整页编辑器（返回+保存头），
  简易/高级两档；add 态预设快速添加（服务端全联动=按 preset 预填裁决）
  /自定义双路；上游格式三选+非 anthropic 路由提示；ModelMappingEditor
  （claude 三档角色行+[1m] 切换——round-4 语义保留+折叠高级槽位；codex
  三列 catalog 编辑器= /model 列表源）；fetch-models 行内反馈；备注/
  网站/图标（内置图形集+色板）；未保存返回确认。旧弹层测试全量迁移
  （16/16）。
- **P3（`9a3cac1`）完全卡片化**：ProviderCard（图标 db 值或首字符圆标/
  名称/备注标记/端点/启用中徽章；悬浮操作组=编辑/删除，触屏常显）；
  卡体点击=启用（当前卡=取消代理，IDEA-4 r3 语义）；key 掩码不上卡；
  旧表格样式与悬空 --ccs-grid 清除；行闪烁动画迁卡并补 keyframes。
- **P4（后续 commit）死代码清除**：旧 add/edit 弹层模板、脚本岛
  （addForm/editForm/editRoles/submit*/ROLE_SLOTS 旧块/oneM 旧实现/
  modelOptions/fetchHint）与 popover-only 样式全部移除——
  CcSwitchUiTab 600+ 行 → ~350 行。
- 门禁：adapter 75 / pytest 相关 54 / vitest 426 / vue-tsc / vite build
  全过；镜像重建烧入 P1 adapter。手测矩阵：新增（预设/自定义）→ 编辑
  （上游格式/映射/图标/备注）→ 切换 → codex /model 列表生效。
- **r2 手测反馈（五项，2026-09-03）**：①agent 切换 text pills → cc-switch
  式品牌图标芯片（Claude 橙色十二芒 / Codex OpenAI 结标，内联 SVG
  icon-only + aria-label/title）；②编辑页档位与添加路两行胶囊（radius-full
  椭圆被否）→ 圆角矩形分段钮；③**激活交互反转**——卡体点击取消，改专用
  「启用」按钮（hover 动作组首位，cc-switch 桌面式 ▶ 蓝钮）；当前卡的
  取消代理语义保留为「停用」钮（同一 confirm 流，IDEA-4 r3 不丢）；
  ④激活卡 = accent 边框 + 底色微染（--accent-soft），「使用中」徽章改
  实心 accent；⑤悬浮边框高亮与激活态同色（accent 一族）。顺带清 P4 漏网
  死代码（openAdd 不可达块 + addForm/addOpen/addMode 孤儿 ref + 表格时代
  .row/.cur 样式）。测试迁移：激活 4 处 → button.start、编辑 4 处 →
  button.edit。i18n：+enableBtn/disableBtn，usageHint 随新交互改写（双语）。
  门禁：vitest 426 / vue-tsc / vite build 全过。纯前端改动——零容器/
  sidecar 涉及，无需镜像重建，npm run dev 即验。
- **r3 手测反馈（八项，2026-09-03）**：①图标集换统一单色系（几何/杂记号
  12 枚；旧 emoji+形状混排渲染不一致）；②**拉取模型带未保存 key 全链**——
  adapter `op_fetch_models` 接受 stdin request 文档的 api_key 覆盖（仅
  stdin 通道；失败消息 redact 覆盖 key）→ CLI `fetch_models` 可选 request
  透传 → Rust `cc_switch_fetch_models` 可选 api_key 走 run_control_input →
  ipc/store/编辑页带 form.apiKey；adapter +2 测试；镜像 + sidecar 双重建；
  ③[1m] 钮重设计（"1M" 实心 accent 切换芯片 + aria-pressed）；④「使用中」
  徽章矩形化；⑤**全局椭圆治理**——根因 = `--radius-full: 50%` 在非正方
  文本胶囊上产生椭圆角；六处改 radius-sm（switch-toast / ui-badge /
  settings chip / doctor c-status / explorer 徽章+路径 chip / Terminal
  截断钮），真圆点/头像/进度条保留；⑥官方直连卡**恒显示且置顶**（推翻
  S8g-2 隐藏裁决，cc-switch 对等）：官方卡「启用」= 取消代理伪目标
  （confirm 沿用，无 current 时免确认），官方卡无编辑/删除；**当前
  provider 无「停用」钮**（停用 = 启用别的/官方）；store first-seen
  稳定序——edit 舞步 delete→re-add 不再重排卡片（**比较器禁副作用**：
  先全量钉序再 sort，V8 首次比较顺序曾颠倒结果——HTML 转储定位）；
  ⑦agent 切换 out-in 交叉淡入 + stale 列表暗显（stale-while-revalidate
  本已存在，缺的只是视觉连续性）；⑧图标生效链实弹验证——新镜像容器内
  add 带 icon/color → list 回读 `◆`/`#4a9eff` 字节级一致（用户所见
  "无效果"定位为旧 runtime 容器跑 pre-P1 adapter 静默丢字段）。
  门禁：pytest 1108+120 subtests / adapter 77 / vitest 427 / vue-tsc /
  vite build / cargo 270（env docker 探针测试并行跑偶发，单跑即过）/
  vendor-refresh 1513 + bundle 双 staging PASS（pytest 曾把 __pycache__
  留进 container/_bundle 被 staging 拒绝——清理后过）。
- **r4 手测反馈（三项）+ cc-switch 静默降级事故根治（2026-09-03 下午）**：
  **事故链（根因在我）**——当天的手动 `docker build` 走了 Dockerfile 回退
  分支（ARG v5.9.0 + 旧资产名），把镜像里的 cc-switch 从 resolver 线的
  **5.10.4 静默降级**到 5.9.0；5.9.0（max db v11）对桌面版 cc-switch 已
  迁移的 **v18 共享 db**（data-root 挂载）连读都拒，daemon 起不来（O5
  巡检救不动：start 同样被版本门禁拒）→ 上游 add/switch 全灭。用户编辑
  deepseek：舞步 delete 成功、上游 re-add 秒拒（trace 铁证 rc=1×35ms）、
  旧 restore 走同一条断路 → **行被删**（二次保存报 "provider not found"）。
  ①抢救：8/31 备份（v17 可读）diff 确认仅丢 deepseek-claude，18 列原样
  回填（映射五槽+EFFORT 全在；token 备份本就无，非舞步丢失）；
  ②镜像：`aisc build` 产品路径（resolver 注入 URL/SHA256 强校验）重建 =
  **5.10.4**，活体 db 副本验证：列表打开 + edit 舞步端到端 OK；
  ③**堵回归类**：Dockerfile 回退分支 ARG 升 v5.10.4 + 资产名对齐
  `cc-switch-cli-<ver>-linux-<arch>-musl` 新命名（无版本旧名已 404；
  修正一次 `vv5.10.4` 双 v 手误后实证手动构建也出 5.10.4）；
  ④adapter 加固：edit 舞步 delete 前 `_db_capture_row` 全行捕获，
  re-add 失败 `_db_restore_row` 直连 SQL 原样回插（上游 CLI 从此不是
  恢复路径的单点；is_current 强制 0 防双 current）；测试改写为新契约
  （失败 → 恰 1 次上游 add + 行原样回来）；⑤前端：编辑页补 store 错误
  横幅（"保存无反应"的 UI 半边——失败此前只在列表页可见）；agent 切换
  过渡去 stale 变暗中间态（用户否）+ 放缓至 200ms。门禁：adapter 77 /
  vitest 427 / vue-tsc / vite build / vendor-refresh 1513 + 双 staging
  PASS。**用户待办：删除并重建 runtime 容器**（吃 5.10.4 + 加固
  adapter）；deepseek 需重填 key（该行历史上就没有）。
- **r5 手测反馈（三项，2026-09-03 晚）**：①**agent 切换徽章滞留**——
  switchAgent 异步窗口保留旧 agent 列表，「使用中」徽章在新 agent 视图
  停留到数据返回，交叉淡入被数据迟到抵消（用户"动画有什么意义"）；
  修复：store 切换即清 providers + 列表区新增 loading 分支（out-in 变成
  旧列表淡出→加载中→新列表淡入的完整换页语义；+1 回归测试钉死 pending
  窗口零滞留）；②「切换中 Ns」横幅改 Teleport body 底部居中悬浮卡
  （surface-2+边框+阴影，滑入过渡；原 in-flow 版本在卡片上方把卡片往下
  挤——用户裁决）；③claude `/model` 仍显示 Opus/Sonnet/Haiku——上游
  内置选择器显示**逻辑档位名**，ANTHROPIC_DEFAULT_*_MODEL 映射作用于
  请求层（选 Opus 实际发映射后的上游模型），cc-switch 桌面端行为一致、
  我们侧不可改显示名；验证途径=直接问 claude 当前模型（上游模型自报）
  或用量/请求日志看实际转发。门禁：vitest 428 / vue-tsc / vite build。
- **r5 追加（"问它是谁"被证伪 + 按模型用量表）**：用户实测问 claude
  "你是谁"答"Opus"——**该方法不可靠**（我此前建议有误）：claude code 每次
  请求注入身份 system prompt（"You are Claude…"），上游模型遵循 prompt
  自称；**逻辑反证**：无 Opus 订阅还能正常对话 = 请求绝不可能到官方
  （会 401）= 路由+映射必然在工作。落地补强：NetworkUsageTab 新增
  **「按模型用量」表**——adapter `op_usage` 的 model 维度
  （`proxy_request_logs.model` = 实际转发模型 ID）一直聚合着但前端从未
  渲染；纯前端合并各 workspace models（CLI totals 只聚 providers），
  scope 过滤同 provider 表。验证路径定型：切 Provider → 发一条消息 →
  用量面板刷新 → 按模型行出现 `glm-5.3[1m]`（而非 claude-opus-*）即
  铁证。门禁：vitest 429 / vue-tsc / vite build。追加：切换成功 toast
  与「切换中」进度卡统一到同一位置（底部居中）——完成时同位置渐变
  交接（进度卡渐隐、✓ 成功卡渐入），滑入方向随位翻转。
- **r6 热切换实测 + codex catalog stale 接管（2026-09-03 晚）**：用户在
  claude 实测热切换，请求日志铁证三条：current=zhipu、全程请求记 zhipu
  名下（路由热切换生效）、最终 glm-5.3-flash 200 对话成功；**修正 r5 结
  论**——claude 路由热但**模型映射不热**（env 进程态）：切换后旧会话仍发
  claude-opus-5 逻辑名 → zhipu 401 十余条，换真实模型名立即通。codex
  /model 列表刷新问题：ZZZ-TEST 假模型注入实验定案——**codex 列表启动
  时进内存，连重开 /model 面板都不重读**（外部无解，上游架构）。顺藤
  摸出真 bug：**切 provider 后 catalog 还是旧 provider 的模型**——
  `_apply_codex_model_catalog` 的 FULL DEFERENCE 守卫 + `_set_codex_
  catalog_key` 的所有权守卫把 TUI 映射页在**旧 provider** 下写的
  cc-switch-model-catalog.json 保护成了跨切换 stale（用户 zhipu 现场：
  列表全是 deepseek）。修复：两守卫加 `override_foreign/force` 让位参数，
  op_switch 尾部 + catalog-sync 接管（db 行 modelCatalog 即 TUI 映射数据，
  用户映射经行仍胜出），幂等快路径保持 deferre（同 provider 时外来文件
  是用户活跃意图）；顺手修 catalog-sync envelope 存量 TypeError
  （`provider=` kwarg 不在 _envelope 签名——文件写完才炸，后台 --live
  refresh 一直在静默非零退出）。+2 测试（接管双向 + main envelope）。
  活体容器热修验证：catalog-sync 干净 envelope、config 键改指
  aisc-model-catalog.json、内容=['glm-5.3']。**codex 切换后仍需重开会话
  才能看到新列表**（列表内存态不可外部刷新——重开即正确）。门禁：
  adapter 79 / vendor-refresh + 双 staging + aisc build 镜像重建（用户
  容器已 docker cp 热修）。
- **r7 codex 拉取模型失败（2026-09-03 晚）**：`op_fetch_models` 只有
  claude 语义（读 settings.env 的 ANTHROPIC_* 键）——codex 行是
  config-TOML + auth.OPENAI_API_KEY 形状，PRIMARY 取数恒空 → 直接掉进
  上游 CLI fallback → 用户看到莫名失败。修复：codex 分支用
  `_codex_provider_fields` 提取 TOML base + auth key（与 catalog live
  fetch 同源），preset 声明的 OpenAI 侧 base 作第二候选；+1 测试
  （TOML 形状行 → PRIMARY 命中 /models）。活体热修后实测：zhipu
  /models 端点不返回列表（上游不暴露/无权限——诚实报错）、deepseek
  **HTTP 401**（用户 codex 行 key 被拒——拉取链已通，失败在 key 层；
  r3 的未保存 key 链路恰好支持"粘贴新 key 直接重试拉取"验证）。
  门禁：adapter 80 / vendor-refresh + 双 staging + aisc build 镜像
  重建 + 活体 docker cp 热修。
- **PP 封存 + r8 两项新特性（2026-09-03 晚，用户裁决 cc-switch 优化
  封存）**：①**裸 Ctrl+C/V 接管复制/粘贴**（Windows Terminal 语义）——
  Ctrl+C 有选中→复制（不到 PTY）、无选中→仍发 ^C（SIGINT 是中断运行中
  进程的唯一手段，保留）；Ctrl+V 恒粘贴（原字面 ^V 回显无终端价值）；
  Ctrl+Shift+C/V 原样保留；+3 键位测试（选中复制/无选中透传/V 不双贴
  ——S8f keyup 类坑）；②**全局禁用 WebView2 默认右键菜单**——新
  lib/contextMenu.ts（document 级 contextmenu preventDefault，自建菜单
  渲染自己的 DOM 不受影响），App.vue onMounted 接线 + 模块测试。纯前端，
  无容器/sidecar 涉及。门禁：vitest 433 / vue-tsc / vite build。

# 发布 (2026-09-07) — v2.1.9-dev Preview

- **`f59cb98` 冻结 + `v2.1.9-dev` tag → GitHub Release「AISC v2.1.9-dev
  Preview」发布**（prerelease 已发布非草稿）。四件套：VERSION
  2.1.9.dev0 / tauri.conf 2.1.9-dev / envelope fixture / notes
  `docs/releases/v2.1.9.dev0.md`（F1 SSH 工作区 · F2 宿主 MCP · PERF
  低配机专项 · PP Provider 页 · O 批优化 · 已知限制）。plans 归档
  `docs/archive/2.1.9-dev-plans/`。资产：NSIS setup（125MB，
  `5698425984cd038b…c2e542`，点号命名沿 v2.1.8 惯例）+ sha256，取自
  f59cb98 的 NSIS lane 产物。发布前 CI 五 lane 全绿（cli-sidecar /
  Workbench ×2 / Bundle / NSIS），pytest 1146 / 版本一致性 6。
  **2.1.9 周期收官**：挂账清偿 T1-T8 + opt O1-O9 + PP + F1/F2 + PERF
  P1-P9 + 审查修复 7 项 + 手测三轮修复（设置页卡死根治 / P7 梯子
  语义 / P6a light not_found 覆写根治 + provider 门三重保障）。

# PERF (2026-09-05 ~) — 低配机器 Docker 性能优化（分支 develop）

> 规划入口：`docs/plans/2.1.9-dev-plans/perf-batch-spec.md`（D-13；探针事实
> 基线 + P1-P10）。用户画像：8GB+弱CPU/慢盘复合低配机，全场景卡顿。

- **P1 tick 合并 `runtime status` 单命令（2026-09-06）**：
  5s 轮询 tick 从 2 次 aisc.exe（inspect + 无条件跟随的 services）合并为
  **1 次**——每次 spawn 有 ~750ms 纯 sidecar 开销（onefile 解包+Python
  启动，实测 p50≈741-777ms），tick 内 spawn 直接减半。实现：CLI 新子命令
  `runtime status`（契约 §5.4b）返回 `{snapshot, services}`——snapshot 与
  inspect 同构（权威）；services 为 **best-effort 嵌套字段**（服务端内部
  3s deadline，超时/失败→null，不拖垮 snapshot 也不把 services 的慢污染
  退避梯子的慢信号）；`_MemoExecutor` 逐调用去重两半对同一 runtime 的
  重复只读 Docker 调用（ps/inspect 各只发一次）。Rust 新 `runtime_status`
  command（raw JSON 透传 + snapshot 字段存在性校验）；前端 refreshRuntime
  单次调用拆分应用（一次观测一个 seq 一个 observed_at——stale/fresh 语义
  反而更严格），applyWebServices 抽出共享（值门不动）；控制路径（stop 对
  账/ensureRuntime 发现）仍走完整 inspect 保真。11 个测试文件 ipc mock 批量
  补 `runtimeStatus` 键 + layerContract FORBIDDEN 集补键。sidecar 重建双同步。
  门禁：pytest 1119（+3：合并形状/去重实证（services 半零新增 ps/inspect）/
  慢 services deadline 归 null 且限时返回）/ cargo 293（+argv）/ vitest 433 /
  vue-tsc / vite。
- **P1 CI 修复（2026-09-06）**：Workbench lane 两失败——①rust job
  `artifact::tests::import_benchmark_ceiling`（存量时基测试，注释自称
  「宽上限防慢 CI flake」但 1s 不够）：上限 1s→3s（n=1000 真 O(n²) 回归在
  分钟级，3s 仍拦得住；紧 guard 是 gated<full 不等式不受影响）；②cli job
  我的 deadline 测试竞态——gateway 非 ready 时 services 半在 list 前短路，
  慢 exec 根本不触发：测试补真实 gateway listener + manifest 强制走 exec
  路径（沿用 _gateway_listener fixture 范式）。
- **P2 会话税：EOF 驱动退出 + resize 降频（2026-09-06）**：每会话整个
  生命周期原为 watch_resize 每 0.1s 读 resize 文件 + 主线程每 0.2s
  exec_inspect HTTP 轮询 = **每会话每秒 5 Docker API + 10 文件读**（空闲
  CPU 持续唤醒，低配机多会话卡顿的直接来源）。修复：drain 线程在流结束
  时置 EOF Event，主循环改** EOF 驱动**——正常退出恰好 1 次 inspect 结算
  退出码；「EOF 但仍 Running」边角（后台进程占住 exec pty）1s 慢轮询；
  流永不 EOF（hang）5s 保底重查（严格优于旧的无条件 0.2s 轮询）；**退出
  判据仍是 exec_inspect.Running==false，语义零变化**。watch_resize 0.1→
  0.25s（200-300ms resize 感知阈值内，拖拽分屏不迟滞）。三档 env 可调
  （AISC_RESIZE_POLL/EXEC_FLOOR/EXEC_SETTLE，clamp 防呆）+
  `AISC_EXEC_POLL=legacy` 保留旧路径一版本。#61 瞬态容错抽为 inspect_info
  共用。+6 测试（EOF 单次结算恰 1 inspect/EOF-but-Running 慢轮询/socketpair
  挂死流保底/三档 clamp；`test_open_interactive_full_lifecycle` 存量断言
  兼容）。sidecar 重建双同步。门禁：pytest 1124 / cargo 293。
- **P5a 锁互操作实验（2026-09-06）——双向成立，P5b 走主方案**：新
  `src-tauri/tests/lock_interop.rs`（cargo 圈 spawn python）双向钉死——
  Rust fs4 持锁时 Python `msvcrt.locking(LK_NBLCK,1)`/`fcntl.flock` 必须
  阻塞，Python 持锁时 fs4 `try_lock_exclusive` 必须失败，释放后双向可得。
  事实链（源码核验）：fs4 Windows = LockFileEx **[0,u64::MAX)** 与 Python
  字节 [0,1) 重叠；fs4 POSIX = **BSD flock（与 fcntl.flock 同系统调用）**
  ——纸面上「flock/fcntl 互不相通」的经典陷阱在本组合不存在，实验证实。
  pytest 侧 `test_lock_interop.py` 负控制（Python 锁自排斥）。cargo 295
  （+2）/ pytest 1125（+1）。
- **P5b lease 心跳 Rust 直写（2026-09-06，O6b 清偿）**：心跳本是纯文件
  刷新（锁→读→验 id→更新 lease_last_seen_at），却每 15s 付一次完整
  aisc.exe spawn（~750ms）= **每工作区 240 spawn/h 纯开销**。P5a 已证
  fs4 与 Python 锁双向互斥 → Rust 直写主方案：`beat_direct` 对齐
  WorkspaceLeaseStore.heartbeat 全语义——fs4 同锁（3s 有界获取，拿不到
  **跳拍**由 45s TTL 吸收，不走 CLI 回退避免同锁双重阻塞）；记录缺/异
  schema fail-closed → Absent（**CLI 回退**重走 Python 重占链）；id 不匹
  配 → Conflict（发同一 workspace-lease-conflict 事件 + 停拍，收敛
  handle_lease_conflict 共享）；匹配 → 仅 lease_last_seen_at 前进
  （RFC3339+00:00 手搓 civil_from_days 时间戳，与 Python isoformat 对齐）
  经 storage::atomic_replace 落盘。claim/release 留 Python（低频控制
  操作）。`AISC_LEASE_HEARTBEAT=cli` 一键回退。锁/文件路径布局与
  Python lock_path_for(workspace) 逐段对齐（断言钉死）。测试：+3
  （决策矩阵含锁路径 parity / 日期算法锚点 / **Python 解析 parity**
  ——Rust 产物经 lease_from_dict + age_seconds 判 fresh）。**测试架构
  教训**：初版 lease 测试 set AISC_DATA_ROOT 与 data_root 套件各自的
  env 锁互不互斥 → 并行互踩（全量跑才现形）——重构为 synthetic_root
  显式注入（beat_direct_in），测试零 env 操作。cargo 296。
- **P7 退避覆盖扩展 + 背景降级（2026-09-06，纯前端）**：①provider 轮询
  接入 O6 自适应梯子——pollBackoff 参数化 ladder（新增
  PROVIDER_LADDER_MS 15→30→60s，runtime 梯子与默认行为零变化），
  provider op 耗时作慢信号（该链 = 一次 aisc.exe 内 docker info+inspect+
  exec）；②runtime 轮询失焦 15→30s、背景工作区 25→60s（P1 合并后每
  tick 已是一次 spawn，但低配机上多工作区叠加仍是负担；切回工作区
  立即 inspect 兜底）；③syncPoll 补 hidden gate（隐藏窗口不刷同步状态，
  mutagen CLI 白spawn）；④environment 5s 自轮核实「就绪即停」现状无需
  动；⑤lease cadence 不动（TTL 跨实例契约，成本已由 P5b 归零）。
  门禁：vue-tsc / vitest 433 / vite。
- **P4 SDK 执行器进命令层（2026-09-06）**：runtime/provider/services 命令层
  硬编码 RealDockerExecutor——aisc.exe 体内每次 Docker 调用都是 docker.exe
  子进程链（弱机每跳冷启 100-300ms × 每 tick 5-6 跳）。新
  `SdkBackedDockerExecutor`（adapters/docker_sdk_backed.py）：**热读面走
  SDK named pipe 进程内 HTTP**（preflight ping；inspect_container 直查 +
  NotFound 映射 CLI「No such object」stderr 语义；run_captured 三热形态映射
  ——ps（label 过滤 + mini 渲染器支持 ID/Names/Image/Status/Label 模板，
  **attrs-only 取值防每容器额外 API 往返**）、exec（create/start/inspect，
  防误伤只查 argv[1] 的 flag）、inspect 单名）；**其余一切原样委托内层
  RealDockerExecutor**（run/build/start/stop/streaming/interactive——低频
  控制面保持久经考验的 CLI 行为）；任何映射路径异常→CLI 回退（最坏=现状）。
  命令层 13 处 `executor or RealDockerExecutor()` → `default_executor()`
  工厂（AISC_DOCKER_EXECUTOR=cli 一键回退；测试注入 executor 不变）。
  +8 等价性测试（ps 按 runtime-id 解析/Up-Exited 映射/七列模板含 Label/
  inspect 形状与 not_found/exec 捕获与退出码/未知形状回退/委托与
  preflight/env 逃生舱）——**fake 泄漏实证**：渲染器初版用 c.image.tags，
  fake 无此属性→静默回退真 docker→断言撞上真实容器名（aisc-wb-35f66104），
  顺势改 attrs-only。真机冒烟：SDK 路径实跑 ps 渲染正确。sidecar 重建
  双同步。门禁：pytest 1136。
- **P6a 热轮询 Rust 直连 named pipe（2026-09-06，空闲卡根治项）**：稳态
  tick 从「1 次 aisc.exe（P1 后）+ 体内 docker.exe 链」→ **0 spawn**。新
  `docker_api.rs`：极简引擎 HTTP 客户端（复用 env.rs 管道传输先例，扩展
  `GET /containers/json?all=1&filters={label:...}`，Connection:close 靠
  EOF 终止体）；纯函数三件——URL 百分号编码/HTTP 状态-体分离/容器 JSON
  解析（**原始端点实证**：State=字符串 "exited"、Names=["/name"]、Id=
  完整 sha256，与 docker-py `containers.list` 的富化 inspect 形状不同——
  用 api._get 原始端点钉死）+ `light_snapshot` 组装（registry 文件直读 +
  一次 API 组 RuntimeSnapshot 兼容 payload；web_access 故意缺席——store
  合并上一份完整观测的 gateway/toolchain 字段，绝不抹白）。Rust command
  `runtime_poll_light`（引擎不可达是合法 unknown+stale 观测；传输错误才
  回退）。前端：`refreshRuntimeLight` 先试 light，失败回退 P1 CLI 路径；
  useRuntimePolling 每 6 次 light tick 跑一次完整观测（~30s 补齐 gateway）。
  **零副作用**：Python 侧零改动（无 sidecar 重建）。+5 纯函数测试（URL
  编码/HTTP 解析/容器 JSON/registry 查找/snapshot 形状矩阵）；原始端点
  形状已实证。门禁：cargo 301 / vue-tsc / vitest 433 / vite。
- **P8 低配模式·容器限额基础（2026-09-06，第四波起）**：settings 新
  `performance` 节（`lowSpec`/`containerMemory` 默认 3g/`containerCpus`
  默认 1.5——sanitize：memory 只收数字+单后缀 b/k/m/g ≤16 字符防 argv
  注入、cpus clamp 0.5..8.0；patch 深合并 + GUI reset 不清（机器事实非
  装饰）；SettingsDocument/Patch/default 全接线）。`lowSpec` 开时 Rust
  runtime_start 拼 `--max-memory/--max-cpus` → CLI flag → start_runtime
  → docker run `--memory/--cpus`（**只影响新容器**；argv 注入位置在
  -v 前、image 恒末位故 fake 的 argv[-1] 不破）。+1 注入测试（Recording
  executor 断言 --memory 3g/--cpus 1.5 入 run argv）。sidecar 重建双同步。
  门禁：cargo 301 / pytest 1162（+1）/ 生命周期 43。
- **P8 低配模式收口（2026-09-06）**：①**自动探测**——新 `low_spec.rs`
  `total_physical_ram()`（Windows GlobalMemoryStatusEx via windows-sys
  0.59——依赖树已有零新增编译；POSIX sysconf）；setup 后台线程
  `maybe_auto_enable`：RAM ≤8.5GB（doctor 同阈值）且未决策过 → 写
  performance.lowSpec=true + **决策标记落 config 目录 `low-spec-decided`
  而非 settings**（用户显式关闭后永不自动重开——一次性语义）+ emit
  `low-spec-enabled`；App.vue 系统通知（plugin-notification 降级语义，
  advisory 永不阻塞）。②**.wslconfig 保键合并**——`block_aware_merge`
  （[wsl2] 节解析；auto 只补缺失 memory/processors、force 才覆写；节在
  文件中部时键落节内；无节则追加）；`wslconfig_merge` command 只写文件，
  **确认框文案明示 wsl --shutdown 会停所有 WSL 实例与容器**（destructive
  保留人工环节的裁决落地）。③**SettingsForm 新 performance 组**——
  lowSpec 开关 + memory/cpus 输入（RAM 带宽 advisory 行：探测结果
  「{gb} GB 低配已自动开启/正常」）+ .wslconfig 按钮（confirm→merge→
  结果反馈行）；settings store dirty/save 补 performance 比较；TS 类型
  +ipc（lowSpecStatus/wslconfigMerge）+i18n 双语 14 键。+2 测试（RAM
  探测合理域/wslconfig 合并矩阵——用户键保活、缺键补、节中位、force
  覆写）。门禁：cargo 303 ×3 / vue-tsc / vitest 433 / vite。
- **P9 冷启动残余（2026-09-06，PERF 收官）**：①**daemon 就绪等待去
  spawn 化**——原 40 ×（cc-switch CLI spawn + 0.25s）最坏 10s 纯 spawn
  链；改 pgrep -x cc-switch-real 快检（零 spawn）+ 指数退避
  0.25/0.5/1/2s + 每 4 采样真询 status + **终判恒走真 status**（kill -0
  证不了就绪，hung-but-alive 不得过闸）——容器实测就绪 1775ms（原最坏
  10s、健康常态也要 4+ 次 spawn）。②**preset providers 双合一**——
  claude/codex 两次 python3 spawn → `--agent all` 单次（子调用 stdout
  捕获、聚合语义 added>refreshed>current、off 短路、任一失败 rc1）。
  **镜像链事故（自纠）**：首建镜像后容器验证仍报旧脚本——bundle 链
  （repo container/ → nsis/bundle → target/debug/aisc-bundle → image）
  的 build-cli.ps1 同步只随 sidecar 重建跑，本次只改 container/ 未动
  Python sidecar → nsis bundle 停在旧版 → `aisc build` 从 bundle 取到
  旧脚本。修复：手动同步两处 bundle + vendor-refresh + 重建镜像，容器
  实证 `first=added / second=current` 全通（教训与 2026-08-29 事故同源：
  **改 container/ 后必须同步 bundle**，与是否动 sidecar 无关）。vendor-
  refresh 1509；门禁：pytest 1138（+1 agent-all 三态）+ 容器内 P9a/P9b
  双验证。**PERF P1-P9 至此全部收官**（P6b /events 流式与 P10 onedir
  记 backlog）。
- **P3a 审查修复：TSV 解码单遍化（2026-09-06，审查清单编制期间自查
  发现）**：`_unescape` 原为顺序 replace（`\\t`→TAB … `\\\\`→`\`）——
  **真 bug**：原始命令里的字面 `\t` 序列（如 `printf 'x\ty'`、
  `grep 'a\tb'`、`C:\temp`）经 shell 转义后成 `x\\ty`，顺序替换先在尾
  部命中 `\\t` 把它错解成反斜杠+TAB——历史记录的字面转义序列被损坏。
  修复：单遍左→右扫描、成对消费转义对（未知转义保留字面反斜杠，绝不
  崩不腐）。+1 回归测试（raw-string 线字节逐对断言 + printf 字面 \t
  端到端）。bundle 同步 + vendor-refresh + 镜像重建。pytest 1139。
- **P3 容器内 spawn 削减三件套（2026-09-06）**：低配机上「每条 shell 命令
  一个 python3 + 一个 sed」「每次 agent 启动一个 node 解析同一个
  settings.json」「每 60s 一个完整 cc-switch CLI 只为查健康」的三重持续税。
  ①**3a shell 历史批量写**——bash/zsh 钩子改 shell 内 TSV spool（纯参数
  展开转义 \\→\t→\n→\r，零 spawn；bashrc 顺手杀掉隐藏的每命令一次
  `history 1 | sed`，read 内建取行），20 条/60s/EXIT 时一次 `flush`（stdin
  TSV → 单事务 executemany；started_at=批量粒度——历史 UX 不需要逐条时间
  毙的取舍；坏行跳过不炸批）；`append` 子命令保留兼容。spawn 率每命令
  2→每 ~20 命令 1。②**3b env-inject mtime 缓存**——缓存命中判据用 bash
  内建 `[ cache -nt settings ]`（**零外部进程**；cc-switch 切换必重写
  settings→mtime 前进→缓存失效，方向安全：同秒双写最坏多跑一次 node）；
  entrypoint node -e ×3 合一（单次输出三行 + read 内建拆行——初版用了
  3×sed 取行，自纠）。③**3c 巡检 pgrep 快检**——throwaway 容器实证：
  daemon 进程名=`cc-switch-real`（comm 列）、**无 pidfile**（四个常见位
  置全查无——pidfile 方案出局），4/5 轮 `pgrep -x cc-switch-real`（毫秒
  级）+ 每 5 轮真 `daemon status` 捕捉 alive-but-hung；O5 恢复语义不变，
  发现延迟 60s→最坏 ~5min。spawn 率 60/h→~12/h。vendor-refresh 1514；
  镜像重建 + **容器内三件套实证**（3a：`script -qec` 真 PTY 会话→spool→
  EXIT flush→sqlite 往返 + 字面转义存活——初版验证脚本两坑：`bash -ic`
  的 -c 串不进 history（钩子正确跳过）+ bash 双引号吃反斜杠层（断言
  误报，python 改 heredoc）；3b：首调 71ms→缓存命中即时、settings 重写
  即失效（var 跟随变化）；3c：pgrep 双向探测）。测试：history flush +3
  （转义往返/坏行/空批）；zshrc SSOT 钉子不受动（只动 §6 历史块）。
- **PERF 审查修复批（2026-09-06，D-13 审查清单 ①-⑦ 回流，计划 →
  perf-review-fixes.md）**：用户审查后修复 7 项（2 Blocker/2 High/
  2 Medium/1 Low）。**R1 P6a 降级语义（Blocker）**——`poll_light` 原
  把 transport/HTTP 失败折叠成 `Ok(unknown+stale)`，前端只在 reject
  时才回退 CLI → named pipe 不可用时永远不降级；改为统一 `Err`
  （WB_ERR_CLI_PROTOCOL），`refreshRuntimeLight` catch 回退 P1 CLI 完整
  路径（前端测试 pin 拒绝→fallback 调用一次 runtimeStatus）。**R2 P4
  exec demux（Blocker）**——SDK `exec_start` 未开 demux，stderr 混进
  stdout 且恒空；改 `demux=True` 分离双流 + mapped exec 仅在
  timeout/input 双 None 时走 SDK（任一参数回退 CLI，不静默丢语义）。
  **R3 P4 ps 模板（High）**——渲染前先验模板只含已知 token（剥掉已
  知 token 后残留 `{{` → 回退 CLI；覆盖 `{{.CreatedAt}}` 与带空格形
  态）；`Names` 按 CLI 语义 join 全部名并剥前导 `/`；`State` 兼容
  list（字符串）/inspect（dict）双形状；**`containers.list(sparse=True)`**
  ——默认 list 对每行容器追加一次 inspect（又一轮隐藏往返）；renderer
  读 list payload 顶层 Labels/Image 并防御 inspect 形状。**R4 零 CLI
  泄漏断言（High）**——ps/exec/inspect/preflight 四条 mapped 成功路径
  mock 内层 CLI 断言零调用（fake 缺属性静默穿透的防线）。**R5 P8
  memory 双端校验（Medium）**——Rust 原校验放过多后缀（`3gg`/`3bg`）；
  收紧为纯数字或数字+单 b/k/m/g 后缀（`next_back` 取尾字符后再切，
  避开多字节 panic 面）；Python `start_runtime` 数据层同格式校验非
  法值 USAGE_ERROR 拒绝。**R6 P9 `--agent all` 契约（Medium）**——
  明示 sequential best-effort 非原子：后败不回滚前成、聚合 rc1、下次
  启动幂等重试（注释三处 + partial-failure 测试 pin）。**R7 P3 丢失
  窗口文档化（Low）**——bash/zsh rc + helper 注释明示 SIGKILL/强停/
  宿主崩溃可能丢 shell 内 buffered 记录（accepted loss window）。
  container/ 五文件 bundle 三处 SHA256 亲验一致 + vendor-refresh
  1514 全过。门禁：pytest 1146（+7）/ cargo 305+integration 全绿 /
  vitest 434 / vue-tsc。
- **PERF 手测二轮反馈：provider 检测恢复慢（2026-09-06 深夜，v1+v2 两轮）**：
  启动工作区后开 claude 页先显示引导页，很长时间才「已配置」。**v1 根因
  = P7 梯子把传输失败也当慢信号**：启动窗口期首探必然 >1.5s（aisc
  spawn ~750ms + 容器内 cc-switch 冷启），失败后重试被推到 30s/60s 档。
  **v2 补洞（用户复测仍慢后实锤）**：冷启动后 ~2s 立刻开 claude 页时，
  首探撞上容器内 cc-switch daemon 启动期瞬态 `not_configured`——这是
  「成功的慢响应」，v1 只把传输错误当未就绪，业务级 not_configured 照
  样爬梯 → 30/60s 重试 → 38s+ 才恢复（用户日志实证：就绪 15:39:20、
  首个完成探测 15:40:00）。**取证方法升级**：cli_exit 只在进程退出时
  记录——挂起中的调用在日志里隐形，时间线重建必须留这个盲区；本次
  另有一个 418s 的悬挂 session（被后续 reconcile 杀容器连带终结）干
  扰判断。修复：①`loadProviderStatus` 回传 tri-state（ok/unsettled/
  error/skipped）——探测**答了但 auth 未就绪**也算 unsettled；②轮询
  器仅 configured 喂梯，其余一律归零 15s 基础档；③GuidePane 挂 watch：
  auth 翻转为 configured 且 pane 仍处 guide 时**自动开会话**（兑现引
  导文案「配置 Provider 后会自动打开会话」——v1 修复后用户还要手点
  「启动会话」，秒开体验没真正回来）。+3 回归测试更新（间隔断言）。
  **本地冷启动全程复现验证：unknown 1-2s → 3s 已配置**。门禁：vitest
  439 / vue-tsc 0。
- **P6a light 快照 not_found 覆写根治 + provider 门三重保障（2026-09-07
  凌晨，遥测实锤闭环）**：skip 原因遥测一行定案——启动完成后 **light tick
  对新容器双未命中（引擎标签索引竞态 + 注册表读取空）→ 自报 not_found
  → 覆写刚设好的 running**（`:46 launch ok → :49 skip:state=not_found
  → +27s 全量纠正+探测 ok`，全量来之前 provider 门全程关闭=用户的三轮
  30-43s 等待）。修复三层：①**light 路径"双未命中"不再自作主张**——返
  回 Err 走全量（"空+空"不是 light 能 own 的观测；+1 Rust 回归测试，含
  注册表命中时 stopped 仍合法的反例）；②**启动后 15s not_found 宽限**——
  applyRuntimeSnapshot 拒绝宽限期内的 not_found 覆写（对任何写入者的
  兜底）；③**ensureProviderSettled 专用短间隔重试**（3s×8）——claude 页
  的 configured 门与轮询器梯子彻底解耦，成功即经 GuidePane auto-open
  watch 自动开会话。**真机端到端验证：claude 点击 → 1s configured →
  会话自动打开（xterm×2）——「秒开」恢复**。skip 遥测转正保留
  （state/noid/inflight 三种 skip 原因）。门禁：vitest 439 / vue-tsc 0 /
  cargo docker_api 7。
- **v2 后用户复测仍慢→第三轮排查（2026-09-07 凌晨，未闭环，等带遥测
  复测）**：用户复测日志再现同一指纹——43s 内零 provider 记录、全量
  runtime 刷新后 1s 内探测即出。逐层实测排除：容器内 provider-inspect
  全年龄段 104ms 恒快且直接报 configured；宿主完整 CLI 679ms/configured；
  本地 E2E（冷容器+开 claude 页）3s 已配置。残余疑点：用户开 claude 页
  的精确时刻无法回溯（所有启动路径只开 bash，claude 必为手点），点击
  时刻与探测出现时刻的差无法归因。**行动**：probe 结果遥测落 aisc.log
  （`335cf9b`，每次探测一行 agent+tri-state+耗时），下一轮手测数据即
  可精确归因。**排查方法沉淀**：①cli_exit 只在退出时记录——挂起调用
  日志隐形，重建时间线必须留盲区意识；②CDP 远程调试 + 页内 click()
  驱动真窗口比 Win32 合成点击可靠（前台锁会吃掉点击）；③bash grep
  查 CR 不可靠、jsdom 默认 prerender、±10% 抖动下绝对窗口断言 flaky。
- **PERF 手测首轮四反馈（2026-09-06 深夜，#1/#2/#4 已修，#3 取证无回归）**：
  **#1 设置页卡死+视图不切换（P0，根因实锤）**——P8 给设置页加了
  `performance` 分节但漏了 `GROUP_KEY` 条目与 i18n 键：`t(undefined)`
  在渲染函数里抛 SyntaxError → **Vue patch 中途断裂**（设置 chip 已
  切换、WorkspaceView 未卸载、SettingsForm 未挂载）→ 后续每次更新
  重抛 `emitsOptions null` → **整个 UI 永久卡死**（用户看到的蓝色
  矩形 = 半卸载 xterm canvas）。**取证链**：本地起 dev + CDP 远程调试
  端口（`WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS=--remote-debugging-port`）
  + SendKeys/合成点击驱动真窗口 + `Runtime.exceptionThrown` 长连接监听
  抓到完整栈（`SettingsForm.vue renderList → t(undefined) →
  parseTranslateArgs`）。修复三层：①GROUP_KEY 补 performance 键（zh
  「性能」/en "Performance"）+ `GROUPS` 元组类型化（`Record<Group,string>`
  让漏条目变编译错）+ 标题兜底 `?? group`；②main.ts 挂
  `app.config.errorHandler` → logUiEvent 进 aisc.log（下次渲染错误
  日志可查，不用再开 CDP）；③+2 回归测试（真 i18n 挂载断言七组标题
  逐一对译 + lowSpec 开时 memory/cpus 输入渲染）。**修复已在真窗口
  CDP 验证**：设置面板完整渲染含性能组。**#2 Provider 高级模式删
  「其它信息」**（备注/网站/图标/图标颜色）：模板区块+ICONS/COLORS
  常量+死 CSS+双语 6 键全删；**保留 form state 与 save 透传**——编辑
  已有 provider 不丢已存 extras，仅新增走空默认。**#4 tauri-plugin-
  notification 版本不匹配警告**：npm `^2.3.3` 被 lock 浮到 2.4.0 vs
  Rust crate 2.3.3；cargo 缓存无 2.4.0（离线不可升），反向钉 npm
  `--save-exact 2.3.3` 对齐。**#3 打开工作区变慢（取证，无代码回归）**：
  冷启动 container_created→ready 5s（与 PERF 批次口径一致——P9 的
  1775ms 是容器内 daemon 就绪，非全链门槛）；runtime op p50 213→456ms
  在 dev 噪声内；用户体感大概率被 #1 的 UI 冻结放大 + 今晚首开三重
  一次性成本（vite "config changed" 重优化 + 新镜像新容器 + 新 sidecar
  AV 扫描）。修复后请复测计时，仍慢再专项插桩。门禁：vitest 436
  （+2）/ vue-tsc 0 /（纯前端批次，Python/Rust 无改动）。
- **审查修复批热修：vendor checksums 行尾事故（2026-09-06 晚，`fe28d75`）**：
  b49ed0f 的 container/ 四文件（bashrc/zshrc/history/preset）编辑时被
  写成 **CRLF**——vendor-refresh 对「有改动文件按工作区字节取哈希」
  → CRLF 哈希刷进 checksums；CI（eol=lf 检出）Bundle/NSIS 两 lane
  verify 炸 4 mismatch，本地 verify 对 CRLF 验 CRLF **假绿**；且 bundle
  三副本同步的也是 CRLF 版（镜像内 shell 带 `\r` 实伤 bash）。git blob
  侧因 .gitattributes 归一化本就正确。修复：四文件字节级归一 LF（哈希
  与 CI 期望逐一相符）+ 重刷 vendor（1514，仅 4 行）+ bundle 重同步三
  方一致。**两条教训**：①Windows 上跑 vendor-refresh 必须
  `PATH="/tmp/py3shim:$PATH" bash tools/vendor-refresh.sh`——
  WindowsApps 的 python3 stub（rc=49）会静默杀 step 3（无 `||` 兜底 +
  `set -e`）；②core.autocrlf=true 环境下编辑 container/ 文本文件后必
  查 CRLF（checkout-index -f 拉不回 LF，直接字节级归一最稳）。

# F1/F2 (2026-09-03 ~) — 宿主工具 MCP · SSH 工作区（分支 develop）

> PP 批次封存后用户发令开工。规划入口：`docs/plans/2.1.9-dev-plans/
> f1-f2-design.md`（D-10 设计冻结 + T-F2a PoC 报告已回填）。顺序：F2
> 先（体量小、风险隔离）→ F1。

- **T-F2a 通道 PoC（2026-09-03，Docker Desktop 29.7.2/WSL2）**：通道
  矩阵实测七轮。**direct 全通**（Desktop 自带 DNS 与 --add-host
  host-gateway 两形态 × 127.0.0.1/0.0.0.0 四组 200——Desktop backend
  代理宿主 loopback，host_mcp 绑 127.0.0.1 即可）；**proxy（TUN）默认
  双杀不通**：dns-hijack any:53 把 Docker embedded DNS 一起劫走
  （fake-ip 给 host.docker.internal 发 198.18.x.x 假地址）+ auto-route
  连直连桥网关 IP 都截进 TUN。对策逐一实测：fake-ip-filter ✗、
  nameserver-policy 指回 127.0.0.11 ✗、**dns-hijack 收窄到公共 DNS +
  DOMAIN-SUFFIX,docker.internal,DIRECT + 私网 CIDR DIRECT ✓（200）**。
  对策落点=AISC 注入的规范 tun/dns 块（我们所有权，不动用户订阅）。
  报告全文回填 f1-f2-design.md 头部；Linux 原生引擎（host-gateway=
  网桥 IP、loopback 不可达）记已知限制。
- **T-F2b host_mcp.rs 最小实现（2026-09-03）**：Rust 后端**第一个本地
  监听服务**落地——`127.0.0.1:0` 动态口 TcpListener + 每进程随机 token
  （Bearer 校验，防本机其它进程冒用；容器内可见性按"容器即最高权限
  主体"论证接受）。手写最小 HTTP/1.1（POST /mcp、头体分帧、上限 4MiB）
  + 无状态 JSON-RPC（initialize 回显 protocolVersion / ping / tools/
  list / tools/call；notification → 202）。工具面：`host_tools_list`
  （自描述）+ `host_exec`（白名单精确路径匹配 → git-ro 只读筛（首
  subcommand ∈ status/log/diff/show/branch）→ cwd 钉死当前工作区
  （相对子路径 containment：拒 `..`/绝对/UNC）→ CREATE_NO_WINDOW spawn
  → stdout/stderr 各 256KiB 截断标记 + 60s kill + Semaphore(4) 并发；
  exec 日志只记 program/exit/耗时，token 永不入日志）。settings 新节
  `host_tools`（raw JSON 数组 + typed 投影 + sanitize（空名/未知 preset
  整项丢弃）+ patch 整组替换 + **reset 不清白名单**（非 GUI 装饰））；
  load/save 命令与 setup 启动三处同步 live whitelist；start_runtime
  成功后 set_workspace。零新 crate（tokio net 已有）。cargo 277 全绿
  （+7：只读筛/containment/HTTP 头解析/dispatch/exec 拒绝与实跑双平台
  分支）。**设计要点**：绑定面恒 127.0.0.1（Desktop backend 代理容器
  流量到 loopback——PoC 结论），bind 失败降级"无端点"不阻塞启动。
- **T-F2c 容器接线 + MCP 注入链 + mihomo 对策（2026-09-03）**：全链
  闭合——Rust `start_runtime` 在白名单非空时追加 `--host-mcp-url`（URL
  带 token query；host_mcp 补 `?token=` 等价鉴权通道，claude/codex 统一
  纯 URL 注册，绕开两客户端 header 支持差异）→ CLI flag → application
  `start_runtime` → docker argv 追加 `--add-host=host.docker.internal:
  host-gateway`（Desktop 自带也通；Linux 原生引擎需要）+ `-e
  AISC_HOST_MCP_URL`（缺省=功能关闭不注入）。容器侧 entrypoint §3.7b：
  `register_host_mcp.py`（新，+4 测试）——claude `/root/app/.mcp.json`
  mcpServers.aisc-host 读-合并-写（用户其它 server 存活）+ codex
  config.toml `[mcp_servers.aisc-host]` 表级幂等 splice（其它表存活）；
  env 缺失=移除旧注册（上进程 token 已轮转，留着只 401）；绝不写
  settings.json；失败只告警。mihomo-build-config.js 落地 PoC 对策：
  dns-hijack `any:53`→公共 DNS（8.8.8.8/1.1.1.1）+ LOOPBACK_RULES 追加
  DOMAIN-SUFFIX,docker.internal,DIRECT + 私网双 CIDR DIRECT（no-resolve）
  ——TUN 下容器→宿主通道恢复 200 的实证组合。门禁：pytest 1115+120
  subtests / cargo 277 / vendor-refresh + 双 staging + aisc build 镜像。
- **T-F2d 设置 UI（2026-09-03）**：SettingsForm 新「宿主工具」组——白名单
  行编辑（显示名/程序完整路径/只读筛下拉：不受限 vs git-ro）+ 增删行；
  deep watch 双向同步（编辑→doc.hostTools 过滤空行；load/cancel/reset
  →重建工作副本）；store dirty/save 补 hostTools 比较；i18n 双语（含
  安全边界 note）。types +HostToolEntry。**+1 socket 级端到端测试**
  （cargo 278）：真 serve() 循环 + 真 TCP 连接裸 HTTP 字节——钉死
  401 鉴权门 / token query 通道 / tools/call host_tools_list 完整链
  （第一版断言 tools/list 响应含白名单路径是错的——schema 里不含
  运行时数据，改为真调 host_tools_list）。门禁：vitest 433 / vue-tsc /
  vite build / cargo 278。
- **T-F2e 首轮手测反馈（2026-09-04，两个精确 bug）**：**链路全通**——
  claude 发现 `aisc-host` 并成功调用（注册/通道/token/白名单防线全工作，
  拒绝消息正确返回宿主指引）。修复：①`host_tools_list` malformed =
  **双重序列化**（函数内先 to_string 成 Value::String，外层 tools/call
  包装又 to_string 一层 → 客户端收到转义串怪物）→ 改为返回纯数组
  Value 单层序列化；②agent 天然用裸名 `"git"` 调用而白名单存完整
  路径 → 精确匹配拒绝（语义正确但可用性差）→ 解析链改为
  **program 精确 → entry name（大小写不敏感）→ program basename（大小
  号不敏感）**，仍白名单绑定（裸名只能命中用户登记的条目，永不出界）；
  +1 测试（name/basename 命中 + 未匹配仍拒）。手测前插曲：用户首开
  工作区报 `unrecognized arguments: --host-mcp-url`——旧 sidecar 不识
  新 CLI flag，重建 PyInstaller + 双处同步后过（sidecar 同步规约再犯，
  本轮 Python CLI 改动未触发重建记忆点）。门禁：cargo 279。
- **T-F2e 二轮手测（2026-09-04）**：裸名解析生效（git 命中白名单执行）；
  `host_exec` **端到端确认通**（exit 128 + stderr 真实回传——工作区本就
  非 git repo，输出是正确事实）。`host_tools_list` 仍 malformed——claude
  诊断精准："server 返回裸 array，没按 schema 包 result 对象"：分支漏了
  MCP `tools/call` 的 `{content, isError}` 信封（host_exec 有、list 没有；
  一修改了序列化层数但没改形状）。补信封，cargo 279。
- **T-F2e 三轮（PASS，2026-09-04）**：`host_tools_list` 表格正常渲染
  白名单；`host_exec` 持续真跑（git status exit 128 = 工作区非 repo 的
  正确事实输出）。**F2 手测核心闭环**：MCP 发现 ✓ / 白名单列表 ✓ /
  裸名命中执行 ✓ / 非白名单拒绝（一轮验证）✓。可选余项：git-ro 只读
  筛实机验证（单测已覆盖）、codex 侧注入验证。
- **T-F1a mutagen 许可核查（2026-09-04）**：v0.17 起双许可（MIT 核心 +
  SSPL Pro 部分），官方二进制默认含 SSPL——随安装包分发有合规灰区。
  **裁决 vendor v0.16.x（全 MIT 最后系列）**：本方案用面（sync CRUD +
  ssh transport + rsync）v0.16 完整可用，v0.17+ 增量仅 Pro 特性。
  分发链：`downloads/host-bin/`（gitignored）+ CI 下载 sha256 Fail
  closed（mutagen 是宿主资产不进镜像，与 mihomo 的 git 内置模式不同）。
  结论回填 f1-f2-design.md §F1-1。F2 批次（7 commit）已推送、CI 监视中。
- **T-F1a vendor 落地（2026-09-04）**：`tools/stage-mutagen.sh`——
  v0.16.4 四平台（windows/linux amd64 + darwin amd64/arm64）下载 +
  **sha256 pin Fail closed**（四 pin 实测固化）+ GH_PROXY/多镜像链 +
  缓存命中仍重解包（首版缓存分支跳过提取的 bug）；产物
  `downloads/host-bin/<plat>/mutagen(.exe)`（gitignore 已加）。
  实测：`mutagen.exe version` → 0.16.4。**CI Linux containment 失败
  修复**（`7bdf3f0`）：`is_absolute()` 是宿主 OS 语义，`C:\other` 在
  Linux 被判"相对"逃过拒绝——resolve_cwd 显式拒双平台绝对形状
  （POSIX `/`、UNC `\`、Windows 盘符），跨平台一致可测。Workbench
  lane 重跑绿，**F2 批次四 lane 全绿收官**。余项：NSIS/deb/DMG 打包
  resources + CI 下载步骤接线（与 T-F1c Rust 侧发现耦合，下一段）。
- **T-F1b 前半（2026-09-04）**：SSH profiles settings 节落地——Rust
  `SshProfile{name,host,port,user,key_path}`（v1 裁决**仅密钥认证**：
  key_path 纯引用不复制不读内容；密码/DPAPI 留待后续）+ sanitize
  （空 name/host/user 丢弃、port=0 回 22）+ patch 整组替换 + **GUI reset
  不清**（连接配置非装饰）；前端 SettingsForm 新「SSH 连接配置」组
  （hostTools 同款工作副本双向 watch 模式）、store dirty/save 补
  sshProfiles、i18n 双语（含 rsync/known_hosts 提示）。门禁：cargo
  settings 20 / vitest 433 / vue-tsc / vite build。后半（picker「SSH
  工作区」表单 + 影子目录创建）下一段。
- **T-F1b 后半（2026-09-04）**：新 `sync.rs`（F1 同步层之家）——
  `ssh_workspace_create` command：名称清洗（首字符字母数字 + 仅
  alnum/-/_ ≤64——拒 `..`/分隔符/隐藏目录）+ 远端路径校验（绝对
  POSIX）+ 影子目录 `<数据根>/sync-workspaces/<name>/`（重名拒绝）+
  **`.aisc-ssh-workspace.json` 元数据**（profile 快照语义：同步层读
  此文件而非 live settings——profile 后续修改永不静默改接既有工作区；
  schema 校验读回，异 schema 视为普通本地工作区）；原子写复用
  storage::atomic_replace；error.rs 补 `usage()` 构造器。前端：
  WorkspacePicker 折叠「SSH 工作区」表单（profile 下拉/远端路径/名称 →
  创建 → 以**普通工作区**打开进 preflight——身份链零改动裁决的落地
  形态）；**层契约首抓**：组件直连 lib/ipc 被测试拦下（F-A01）→ 挪入
  workspaces store（createSshWorkspace + createSshError）。+3 Rust 测试
  （名称规则/远端路径/元数据往返+异 schema 拒绝）。门禁：cargo 282 /
  vitest 433 / vue-tsc / vite build。
- **T-F1c 同步引擎（2026-09-04，CLI 事实全实测）**：mutagen v0.16.4
  Windows 实测三事实——①命令**自动拉起 daemon**（无需显式生命周期
  管理）；②`ssh://` scheme URL 解析坏（"ssh" 成 hostname）→ 用 SCP
  风格 `user@host:port/path`；③**SSH transport 走外部 ssh 二进制**且
  URL query 参数（key/verifyHostKey）被忽略、host-key/passphrase
  prompt 会卡死非交互 spawn → **对策：ssh wrapper 注入**（数据根
  `sync-workspaces/bin/` 生成 config + wrapper，PATH 前置；config 载
  HostName/Port/User/IdentityFile + `StrictHostKeyChecking accept-new` +
  `BatchMode yes` + ConnectTimeout 15——非交互 + 首连自动记录 + 变更
  key 仍硬失败）。引擎五 command：start/status/pause/resume/terminate
  （`sync create --name <影子目录名> --ignore-vcs`；status 走
  `sync list --template '{{json .}}'` 防御性字段投影；**非 SSH 工作区
  返回 status:"none" 不报错**——前端每次 launch 都 fire）。mutagen
  发现链：AISC_MUTAGEN_PATH → exe 同目录 → PATH。前端：
  launchRuntime 开头 best-effort `attachSync()`（断网降级裁决：死远端
  永不阻塞打开；状态/错误落 store.sync 供 T-F1d 渲染）+ refreshSync。
  +3 测试（config body/wrapper endpoint 形状/**真机非交互验证**——
  AISC_MUTAGEN_PATH 指向本地 v0.16.4，对死端口 create 秒败且断言
  "Are you sure" prompt 零泄漏）。门禁：cargo sync 6 全量 285（复跑；
  diag_engine 探针偶发再现）/ vitest 433 / vue-tsc / vite build。
  余项：打包 resources 接线（NSIS/deb/DMG 装进 mutagen 二进制——
  下轮与 T-F1d 一起）。
- **T-F1d 同步状态 UI + 打包接线（2026-09-04）**：侧栏新「SSH 同步」节
  （仅 SSH 工作区显示——status none 隐藏）：状态徽章（mutagen 全状态
  集双语映射：watching/scanning/reconciling/staging/paused/halted…，
  健康态绿/暂停停机黄）+ message/lastError + 刷新/暂停/恢复/断开四钮。
  facade 五项转发（sync fwdRef + 四 action fwdFn——手写 facade 逐项
  契约）。**冲突列表未做**（mutagen 冲突保留双副本在 alpha 侧 `~0`
  前缀路径——T-F1e 手测后按真实形状补投影，记余项）。**打包接线**：
  tauri.conf externalBin + `binaries/mutagen`（装后落 exe 旁，命中
  发现链）；三 CI 补 stage 步骤（nsis windows_amd64 / bundle matrix
  按 triple 选 PLAT，sha256 pin Fail closed）；Workbench CI 测试 job
  补占位 touch。本地 binaries/ 已拷实测 tauri build 过。门禁：
  vue-tsc / vitest 433 / vite / cargo build。
- **T-F1e 补强：远端路径点击浏览（2026-09-04，用户手测反馈）**：
  picker 的远端路径旁加「…」浏览钮 → 弹层（面包屑可跳/上级/目录点击
  进入/「选择此目录」回填）。Rust `ssh_browse` command：经生成的
  ssh config 显式 `-F` 跑真 ssh `ls -1 -p -- '<path>'`（该 spawn 全由
  我们控制，无需 wrapper；BatchMode + ConnectTimeout 同防线），
  `parse_ls_entries` 目录优先稳定排序（跳过 ./.. / total 行 / CR）；
  ensure_transport 重构出 profile 版本（browse 发生在建工作区之前，
  无 meta 可用）。store 层 browseRemote/browseError/browseBusy（F-A01）。
  路径防注入：拒引号/反斜杠，单引号包裹远端执行。+1 解析测试
  （cargo sync 7）。门禁：vue-tsc / vitest 433 / vite / cargo sync 7。
  **CI 修复两笔**：`5517d87` stage-mutagen 兼容 macOS bash 3.2（关联
  数组→case，`set -u` 下 unbound variable 实锤）；`06e2afd` 两条
  bundle workflow 的 paths 补 `tools/stage-mutagen.sh`（脚本现为构建
  依赖）——重跑后 **Bundle 33856688963 / NSIS 33856689035 / Workbench
  rerun 全绿**（Workbench 首败为 pty 老测试时序 flake，本批未触 pty）。
- **T-F1e 手测反馈修复：影子目录撞 data-root 重叠校验（2026-09-04）**：
  打开 SSH 工作区报 `data root contains the workspace`——Stage 7 的
  双向不重叠 fail-closed（D7-04）把 D-10 裁决的影子目录位置
  （`<root>/sync-workspaces/<name>/`）拦下。**定向豁免**：Python
  `_check_overlap` 与 Rust mirror `check_overlap` 双侧放行
  `<root>/sync-workspaces/<name>`（至少一层名称；裸 `sync-workspaces/`
  本身与其它子目录仍拒——防用户把 config/ 等当工作区）。论证：该子树
  由 AISC 自建自管（ssh_workspace_create 是唯一写入方），校验防的是
  用户自选工作区吞掉数据根状态面。+2 测试（双端：豁免命中/裸层拒/
  其它子目录拒）。Rust 测试插曲：不存在的 workspace 路径 canonicalize
  失败回退原样形态，与 verbatim 化 root 失配绕过比较（既有 fail-open
  边界，测试改为先建目录表达准确语义）。**sidecar 重建 + 双处同步**
  （Python 侧改动）。门禁：pytest 1116+120 / cargo data_root 11。
- **watcher 补 mutagen 临时模式（2026-09-04）**：影子目录内 mutagen 的
  原子写过渡文件（`~mutagen~...` 前缀）与既有 temp 类同源——
  is_temp_file 补前缀匹配（真实文件 `real~file.rs` 不误伤，+断言）。
  远端同步落盘的**正式文件**照常进变更页（期望行为：远端变化可见）。
  cargo watcher 12。
- **T-F1e 手测反馈四修（2026-09-04 晚）**：①**重开即报已存在**——
  `ssh_workspace_create` 重名从报错改 `existed: true`（原 metadata 保留
  不覆盖），前端照常打开，多工作区层 materialize 的 same-path adopt
  天然完成「直接切换到运行中的实例」；②③**重开/新建内容与远端不同**
  ——根因：重开时 `sync create` 撞同名 session 失败（错误只落侧栏
  lastError，同步从未跑）；`sync_session_start` 改**幂等**：先 list 查
  同名 → 存在则 resume（若 paused）+ **flush 强制同步一轮**，不存在则
  create + flush（保证初始内容立即拉齐而非等扫描节拍）；④**家目录
  出现 .mutagen 系文件**——mutagen daemon 状态默认落 `~/.mutagen/` +
  `~/.mutagen.yml`；实测 `MUTAGEN_DATA_DIRECTORY` /
  `MUTAGEN_CONFIG_FILE_PATH` 双 env 生效（本地实证 daemon/sessions 落
  指定目录）→ `mutagen_env()` 注入 `<数据根>/mutagen/`（run_mutagen +
  ssh_browse 全覆盖）。**注意**：daemon 数据目录切换后，旧 `~/.mutagen`
  里的既有 session 不再可见（一次性——重开会话即重建；旧目录可手动
  删除）。门禁：cargo sync 7 / build / vue-tsc / vitest 433 / vite。
- **T-F1e 对齐根治（2026-09-04 深夜，真机 JSON 取证）**：用户复测
  「依旧不对齐」——`sync list --template '{{json .}}'` 实 dump 三病灶：
  ①**端口折进远端路径**（beta.path=`22/home/tv/scripts`）：SCP 风格
  `user@host:22/path` 冒号后全是路径，端口从未生效且污染 root →
  同步了 4 个"成功"周期的**不存在目录**；②解析字段两层全错（v0.16
  list 元素即 Session，`name`/`status` 是顶层字段——旧 `.Session/.Status`
  嵌套恒 miss → exists 恒 false → 每次撞 create 重名）；③诊断插曲：
  bash `read` 吃 Python print 的 `\r\n` 残留 `\r` 粘进 endpoint
  （beta.path 尾部 `\r`——诊断脚本锅非产品锅，但暴露自愈必要性）。
  修复：`scp_endpoint` 去 `:port`（端口由 ssh_config `Port` 承载）；
  解析改顶层字段；**自愈**——exists 会话的 beta.path 与 metadata
  remotePath 不匹配（含历史坏形状）→ terminate + 以正确 endpoint
  重建；create 追加 `--ignore .aisc-ssh-workspace.json --ignore
  .mcp.json`（AISC 管理文件永不上推远端）。**真机终验**：干净
  endpoint 重建 session 后远端内容（bili_jellyfin/…）实测流入影子
  目录。门禁：cargo sync 7 / build。
- **T-F1e 大目录反馈两修（2026-09-04 深夜）**：①几百 GB 工作区打开
  「树全空」无进度可看——SyncStatus 扩 `alphaFiles/betaFiles/
  totalFileSize`（session JSON alpha/beta 计数器；首次扫描完成前为
  null 形），侧栏显示「本地 N 项 / 远端 N 项 · 大小」+ **15s 定向轮询**
  （同步节挂载区间内 interval，卸载即清）；②两个管理 json 不再进
  文件树——`.aisc-ssh-workspace.json`（F1 元数据）与 `.mcp.json`（容器
  经 /root/app 挂载落入的项目级 MCP 注册）入 workspace.rs
  DEFAULT_IGNORE（与 .aisc/.claude 同列；watcher/文件树/产物投影三面
  一体生效）。门禁：vue-tsc / vitest 433 / vite / cargo sync 7 +
  workspace 48。
- **T-F1e 取消同步（2026-09-04 深夜，用户：本地放不下）**：应急先手——
  hugetest 会话 terminate 对 scanning 态无限阻塞（CLI 卡远端取消），
  根除路径 = Stop-Process daemon → 删持久化会话定义
  （`<数据根>/mutagen/sessions/sync_*` 二进制序列化但路径明文可 grep）
  → daemon 重启验证不复活；磁盘实测仅 6KB 无伤。产品化：
  `sync_session_cancel` command（terminate 尽力 30s + **删除已同步内容**
  （保 metadata）+ metadata 标记 `sync_disabled`）+ `sync_session_enable`
  （显式恢复：清标记 + start）；start/status 对 disabled 返回
  `status:"disabled"`——**launch 永不自动重连**；侧栏「取消同步」
  （danger + confirm 说明删内容与不恢复）与 disabled 态「恢复同步」钮。
  `run_mutagen` 补**真超时**（try_wait 轮询至 deadline 后 kill——
  terminate 卡 scanning 的教训，output() 无期限）。门禁：cargo sync 7 /
  build / vue-tsc / vitest 433 / vite。
- **T-F1e 三修：取消即时化 + 传输 2x + 测试隔离（2026-09-04 深夜）**：
  ①**取消同步长时间无反馈**——重排为「先标 disabled+清内容（UI 即时
  翻转）→ 后台线程清扫」（terminate 10s 尽力 → 仍存活则杀 daemon +
  删本工作区持久化定义，应急路径产品化；其它会话定义存活、daemon
  惰性重启自动重挂）；②**1GiB 3m40s 太慢**——基准实测定位两层：裸
  ssh 管道 8.4MB/s（WiFi 内网 ssh 加密物理层）vs **经 ssh.cmd wrapper
  4.3MB/s——cmd batch 转发把吞吐砍半**。根治：**退役 wrapper**，改
  「受管 ~/.ssh/config 别名段」（`# BEGIN/END AISC SYNC` 标记块内幂等
  重写、块外用户内容永不动；`Host aisc-sync-<hash(host|port|user)>`
  承载 HostName/Port/User/IdentityFile）+ `MUTAGEN_SSH_PATH` 直指真
  ssh + endpoint 用别名；ssh_browse 同走别名（免 -F）。实测别名直连
  1GiB = 2m09s（≈裸管道，wrapper 损耗归零，**对用户即 3m40s→约
  2m10s**；再往上受限于 WiFi+ssh 加密——网线可再提）；③测试曾把
  测试 profile 写进**真实 ~/.ssh/config**（ensure 系测试未隔离 home）
  ——补 USERPROFILE/HOME tempdir 隔离 + 手工清理污染块。+1 测试
  （别名稳定且 profile 作用域）。门禁：cargo sync 8 / build / vue-tsc /
  vitest 433 / vite。
- **T-F1e 超大内容策略（2026-09-04 深夜，用户：超大文件怎么办）**：
  VS Code 式按需虚拟 FS 与容器挂载根本冲突（确认不可行），产品正解
  =**排除规则**：metadata 新 `ignore_patterns`（Vec<String>，SSOT——
  create 与每次自愈重建都从 meta 取）；`ssh_workspace_create` 收可选
  patterns（清洗：trim/去空/拒内嵌空白），session create 动态 argv
  逐个 `--ignore`（与固定 .aisc/.mcp 排除并列）；picker 表单新
  「排除规则」输入（逗号分隔，placeholder 示例 `*.iso, downloads/,
  media/`）；侧栏**超量警示**——远端总量 >10GB 显示建议（取消后改
  子目录重建或带排除重建）。门禁：cargo sync 8 / build / vue-tsc /
  vitest 433 / vite。
- **T-F1e 按需拉取单个远端文件（2026-09-04 深夜，用户：被排除的
  超大文件要用怎么办）**：`ssh_pull_file` command——`ssh cat` 二进制
  安全流式落盘到影子目录根（basename 单段防穿越；300s 硬超时；
  CREATE_NO_WINDOW；失败清残file），落在 ignore 匹配范围外 =
  agent 立即可用且永不被同步删除。侧栏同步节「拉取文件」→ 内联
  输入远端绝对路径 → 拉取（busy/error 态；store 走 F-A01）。海量
  小文件场景的回答：同步类工具共同弱项，首次全量慢不可避免——
  排除生成物（容器内重装）、初始完成后 watch 增量快。门禁：
  cargo sync 8 / build / vue-tsc / vitest 433 / vite。
- **T-F1e 磁盘防护三层（2026-09-04 深夜，用户：小文件总量把磁盘
  爆掉怎么办）**：此前只有静态 >10GB 警示与事后手动取消——没有
  任何机制对比远端总量与本地可用空间、磁盘将满时也不自动刹车。
  补齐：①**状态透出容量**——SyncStatus 新 `freeBytes`（fs4
  `free_space` 探数据根卷，零新依赖——history.rs 已引），侧栏在
  远端总量 > 本地可用时红字「同步无法完成，建议取消重建」（10GB
  advisory 让位）；②**低磁盘自动暂停**——`LOW_DISK_FLOOR_BYTES`
  =2GiB，once-per-process 守护线程（首次 sync 命令时拉起）每 30s
  探一次，跌破即对所有 live 会话 pause + 元数据盖 `low_disk_paused`
  标记（list-first 只 pause 传输中的；已标记/已取消跳过——与用户
  显式恢复不打架，恢复改为空间门槛）；③**恢复/新建门槛**——
  `sync_session_resume` 对带标记录在 free<floor 时拒绝（UI 同步
  disable 恢复钮，2GiB 镜像常量）；launch 时带标记且仍低于 floor
  → 保持 parked（顺带强制 pause）+ 状态带 lowDisk；空间回升 →
  自动清标记正常重连；**新建会话**在低于 floor 时直接拒绝。已知
  边界（接受）：守护随 Workbench 进程存亡，app 全关后的后台同步
  无人守——下次启动 status 立即出容量警示 + floor 门。纯 Rust+前端
  改动（无 sidecar/镜像涉及）。门禁：cargo 289（+1 low_disk 决策
  矩阵 + meta 标记 roundtrip 断言）/ vue-tsc / vitest 433 / vite。
- **T-F1e 手测四反馈诊断修复（2026-09-05）**：①拉取文件改**浏览式**
  ——侧栏拉取行加「…」→ 远端浏览弹层（面包屑/上级/目录进入/文件
  点选回填）；新 `ssh_browse_workspace` command（profile 取自
  workspace 元数据——侧栏无 live profile 表单），browse impl 与
  picker 的 `ssh_browse` 共抽。②③④（本地 1GiB 不同步 / 取消→恢复
  长时间异常后自愈 / 排除规则工作区启动后异常后自愈）**同一根因**：
  真机取证链——daemon 四会话全部 `connecting-beta` 超 30s、唯一 ssh
  子进程是裸端点孤儿、远端干净空闲（uptime 揭示盒子 10:44 重启过但
  无僵死）→ 隔离实验直接复现：**`unable to locate agent bundle`**。
  mutagen 每次 beta 拨号要从二进制旁的 `mutagen-agents.tar.gz`（78MB）
  流式安装远端 agent——vendor 链（stage 脚本其实完整解包含它 → CI cp
  与本地 binaries/ 只拷裸二进制）把它丢了；昨天能用是 dev shell 残留
  `AISC_MUTAGEN_PATH` 指向完整解包目录，今天新 shell 走 exe 目录发现
  链即全军覆没。**修复**：`ensure_mutagen_ready()`——每次 mutagen 调用
  实际运行 `<数据根>/mutagen/bin/` 托管副本（二进制+agent 包共位安装，
  幂等；还根治两连生 bug：Windows 锁运行中镜像致 daemon 跑
  target/debug 时 **cargo build 必炸**（tauri-build remove_file
  PermissionDenied 实锤）；/usr/bin 只读安装位）。agent 包发现链：二进制
  旁 → workbench exe 目录 → bundle resources 目录（setup OnceLock 注入
  resource_dir）→ 仓库 binaries/（dev）。分发链补齐：tauri.conf
  resources 加 `binaries/mutagen-agents.tar.gz`（安装布局与 externalBin
  同目录）、NSIS/bundle 两 workflow staging 补 cp、Workbench CI 占位
  touch 跟进。**遗留清扫**：ensure_transport 顺带删除退役 wrapper 残留
  （bin/ssh.cmd+ssh_config——stale config 无别名条目，PATH 前置目录里的
  它是别名端点死锁地雷）。侧栏 `connecting-beta` 状态补映射（此前落
  「应用变更」误导——用户看到的过渡态之一）→「重连中」。**真机验证**：
  agent 包落位 10 秒内四会话全部 watching；用户本地 1GiB（testsync/
  test.test）确认推抵远端（#2 闭环）。门禁：cargo 290（+agent 共位
  安装/查找测试）/ vue-tsc / vitest 433 / vite。
- **T-F1e 追加三修（2026-09-05 下午，用户三问引出的取证）**：①**单测
  污染真实 ~/.ssh/config 根治**——wrapper 隔离测试用 USERPROFILE/HOME
  环境变量隔离 home，但 Windows 上 `dirs::home_dir()` 走
  SHGetKnownFolderPath **不认环境变量**，每次 cargo test 都把真实管理块
  重写成测试 profile（127.0.0.1:1/deploy）——现场抓到 config 里别名被
  换、session 端点悬空。修复：`ensure_managed_ssh_config_at(path,
  profile)` 路径注入式拆分（生产 wrapper 读真实 home，测试传 tempdir
  config；测试同时绕开 ensure_transport——它才是真实污染调用方）；
  md5 前后比对验证 config 零触碰。②**bash（msys）环境拉起的 daemon
  连不上 beta**：msys 转换环境下的 daemon 连 ssh 都不 spawn（0 子进程
  实锤）；Windows 环境拉起秒恢复。对产品无影响（app 恒从 Windows 环境
  spawn），诊断脚本教训记档。③**1GiB 推送实测 =123s**（≈8.7MB/s，
  与裸 ssh 管道基准一致，wrapper 退役后零额外损耗）；顺带确认 mutagen
  CLI 模板字段用导出名（`.Name/.Status`——JSON tag 是小写但模板走结构体）。
  测试产物 bench-1g.dat 双侧清理。门禁：cargo 290 ×3 连绿 / sync 10。
- **T-F1e 拉取浏览钉根（2026-09-05 晚，用户反馈：应直接定位工作区
  对应文件夹、拒绝访问其它路径）**：`ssh_browse_workspace` 加服务端
  containment——`resolve_workspace_browse_path` 纯函数（空/"/" 归一到
  工作区远端根；**段归一化防 `..` 穿越**——纯字符串前缀挡不住
  `/home/tv/test/../secret`；根外一律拒）；SyncStatus 新 `remotePath`
  （disabled/watching 各路径均透出）；侧栏浏览弹层开箱即在工作区根、
  ↑ 在根处禁用、面包屑改为 {label,path} 对且首屑=工作区文件夹名（根
  之外不渲染）。手测输入框仍可手输任意路径（浏览引导、输入兜底的分层
  裁决）。+1 containment 矩阵测试（含穿越/兄弟/父目录拒绝）。门禁：
  cargo 291 / sync 11 / vue-tsc / vitest 433 / vite。
- **T-F1e 多 profile 修复（2026-09-05 晚，收口后用户裁决即修）**：
  `~/.ssh/config` 受管块从「单 profile 整块重写」改为「**按别名分节、
  只 upsert 自己的节**」——旧实现对多 profile 用户是静默炸弹：打开
  第二个 profile 的工作区瞬间抹掉第一个 profile 的别名 → 其别名端点
  会话全部悬空（自愈只比对 beta 路径看不见端点形态，救不回）；当前
  用户四工作区共用单 profile 故被掩盖。实现：`parse_block_sections`
  （Host 分节解析 + 同别名去重）+ ensure 重构（提取块→upsert 本节→
  重建，块外用户内容照旧不动）；别名含 port——profile 改端口产生新
  别名旧节残留（无害：meta 快照语义下各工作区确保各自的别名，孤儿
  节不产生）。+1 多 profile 测试（共存/只更新己节/重复节折叠/块外
  内容保全）。门禁：cargo 292 / sync 12。
- **T-F1e 手测收口（2026-09-05 晚，用户确认「测试基本没问题」）**：
  F1/F2 两特性全链交付。覆盖矩阵：创建/重开/幂等、远端浏览选径、
  大目录进度、排除规则、取消/恢复、按需拉取（浏览钉根）、传输性能
  （1GiB=123s 基准）、磁盘防护三层（单元+门禁验证，真实触发场景未
  强测——需 C 盘 <2GB 环境）、F2 MCP 三轮闭环。遗留 backlog：冲突
  双副本列表投影（等真实冲突形状）、F2 host_exec 远端执行版、远端
  rsync 缺失引导实测、2.1.9 收尾（VERSION 冻结、plans 归档）。
