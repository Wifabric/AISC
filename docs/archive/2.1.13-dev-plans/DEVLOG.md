> 原日志 L839–1068 · [时间线](../../DEVLOG.md)

# 长对话恢复修复：spool 早期页乱码 + 顶部空白（2026-09-21，长对话 bug 首个实锤样本）

- **用户复现（截图+步骤）**：长会话恢复后点「加载早期输出」，靠最早的页出现乱码，
  顶部一大段空白。即 v2.1.13 target「长对话无法恢复」的 spool 分页面。
- **顶部空白根因**：linearizeSpoolPage 把 CUU/CUD/RI 降级为 LF——TUI 每轮重绘
  上移光标数十次，1MiB 分页注入数千幻影空行。修复：光标移动全部丢弃（真实重绘
  的 CR+覆写仍落在当前视觉行，轮次塌缩无膨胀）。
- **早期乱码根因**：分页按原始字节切块，边界随机落在 UTF-8 多字节/CSI 序列中间，
  孤儿头尾字节按文本渲染。修复：新增 alignSpoolPage——页首剥 UTF-8 连续字节 +
  吞掉孤儿 CSI 片段（参数字节直至 final byte）；页尾剥不完整 UTF-8 字符。
- 测试：14 用例（边界切割矩阵 + 30 轮 TUI 重绘零幻影行）；local-gates 全绿。
- 注：此修复针对 spool 回放层；若 provider 会话文件本身恢复失败（非显示层）
  仍属「长对话无法恢复」另一面，等下一个样本。

# 批 8 手测修复：serve 整体 deny session → close-tab terminate 被静默吞掉（2026-09-21）

- **用户手测现象（T1）**：6 会话关闭后账本 closed_at 全缺；codex resume 撞锁
  「This conversation is open in another app」。
- **取证链**：容器内 wrapper 记录 5 会话恒 running（terminate 从未到达）→
  Workbench 日志窗口期零条 command:session 的 cli_exit → run_control Local 走
  池化 serve cli op（无子进程无日志）→ serve.py `_SERVE_CLI_DENY` 含 `session` →
  拒绝错误被 close_session 的 `let _ =` best-effort 吞掉。CLI 直调 terminate 记账
  正常（复现 8cb8721d user_close + closed_at ✓）。
- **根因一拖三**：僵尸容器进程（资源泄漏）+ worklog 关闭钩子失效 + codex 会话锁
  残留（resume 撞锁）。
- **修复**：serve 门改为子命令白名单 `_SERVE_SESSION_OPS = {terminate, list}`
  （captured 一次性命令安全过串行环；open 仍拒绝——PTY 走专用 session.open op）。
  回归测试 14 过；sidecar 已重建（serve 池 mtime 驱逐自动换代，重启 dev 最稳）。
- **遗留观察**：历史强杀（关机/崩溃）后的 codex 锁残留是否需要清理手段——
  待 terminate 修复后重测 resume，仍撞锁再立项。

# 规约固化：手测方案书写规范（DEVELOP_WIKI §1.3，2026-09-21 用户裁定）

- 起因：批 8 手测方案「开两个会话→list 聚合正确」被用户指出太抽象，无法
  直接照做。已重写为 T1–T4 四组（操作命令级 + 理想结果字段级）。
- 新规约（§1.3）：每条手测项必须含 ①编号操作步骤（UI 位置/可复制命令，
  变量先定义）②理想结果到字段级（几条/哪个字段非空/顺序，不接受「正确」
  结论词）③前置准备段 ④异常判定口径。范本 = HANDTEST.md 批 8 节。

# v2.1.13 批 8：history-worklog 批 0 探针 + 批 1 数据层（2026-09-21）

- **T0 探针结论（决定性）**：一次性容器内 `codex exec` 建会话 → `codex exec
  resume <id>`（401 失败态）→ sessions 树前后一致：**resume 不 fork 新 rollout，
  续写原文件**。claude --resume 同文件追加（高置信）。→ 批 1 preflight「取最新
  mtime」微调留待批 2 顺带（当前 _find_conversation_file 未排序首命中在单文件
  语义下无害）。
- **批 1 数据层**：worklog.py（aisc.worklog/v1，<ws>/runtime/worklogs.json，
  原子写/损坏隔离/fail-open）；session.py 双钩子（build_session_exec 记开启
  含 resume_of、terminate_session 记关闭）；reconcile 把未归档 provider 会话
  收容进合成「未归档会话」；CLI `aisc worklog list/rename/archive/delete/
  reconcile`。钩子 fail-open：账本问题永不阻塞会话开/关。
- 测试 9 用例全过；local-gates 全绿；sidecar 已重建。
- 手测：开两个会话（其一 resume）→ terminate → `aisc worklog list --workspace
  <ws>` 聚合正确（resume_of 在、closed_at 在）。

# v2.1.13 批 7：docker 资源管理（D-12，2026-09-20，分支 2.1.13-docker-management）

- **CLI**：maintenance 组三个子命令——container-action（start/stop/rm）、
  image-rm、image-tag（retag 语义，旧 tag 保留）。每动作锁内重扫判权：
  owned/legacy_owned 才可操作，unverified/未知 → AISC_ERR_OWNERSHIP_REFUSED
  （exit 6）；镜像删除前重查 ancestor 容器（被引用即拒）；rm 组合 stop+rm-f。
  envelope aisc.docker-management/v1。
- **Rust**：container_action / image_rm / image_tag 三命令（resolve_target_for
  同构跟随驱动机器；120s 超时）+ argv pin 测试。
- **前端**：设置页 Docker 资源组 scan 后渲染 owned/legacy_owned 行内按钮
  （运行中=停止；停止=启动/删除；镜像=删除/重命名）；confirm 文案含资源名；
  动作完成自动重扫刷新。运行中容器不提供删除（先停再删）。
- 测试：python 11 用例（所有权拒绝/组合/no-op/argv 安全）+ Rust argv pin；
  local-gates 全绿；sidecar 已重建。

# v2.1.13 手测修复轮 2 + cli-v0.1.2 发布（2026-09-20）

- **发布**：cli-v0.1.2 tag 已打（run 防重入 + cache-inspect）；发布流水线
  首跑失败暴露 D-8.4 落地缺口——workflow_dispatch 执行 **main 分支**的工作流
  文件，而 cli-v final 判定修复只在 develop。已修三处（final 正则 /
  publish-pypi final-only gate / check-version-sync --tag）并合入 develop；
  main 快进合并按规约待用户执行后重发。
- **详细检测重设计（D-9b 手测 1-4）**：类别顺序钉死（镜像→容器→卷→构建
  缓存→网络，修复 HashMap 乱序漂移）；行改三列对齐（名称/大小/状态）；
  构建缓存按可回收降序、默认前 30 条 + 展开全部；docker 关闭点击 → 显式警告。
- **悬空标注**：改为「未被任何容器引用（dangling）」。
- **批 6 复测通过**：路径插入正确、toast 正常、20MiB 拦截 ✓。
- **待裁决**：同一 zip 恢复多个工作区——当前语义 = 按目标路径判重（同 zip
  恢复到不同路径合法，zip 是备份源）；若要「同一 zip 只恢复一次」需加
  manifest 身份登记，等用户裁定。

# v2.1.13 手测修复轮 1（2026-09-20）

- **批 6 路径重复 bug**：store 返回的已是 `.aisc/uploads/<file>`，前端
  containerUploadsPathFor 又叠一层 → 实际插入
  `/root/app/.aisc/uploads/.aisc/uploads/x.png`。改为 containerPathFor（两处）。
- **批 6 TUI 错乱**：成功/失败提示从 term.write 改为全局 toast（写进全屏
  agent TUI 会打花界面）。
- **批 5**：点击变更文件不再打开 diff 面板（用户裁定「点文件出 diff 不需要」）；
  点击仅选中，diff 面板与相关 computed 移除。
- **批 4 镜像类别缺失根因**：_images_rows 把 df -v 的 SharedSize **字符串**
  （如 "326.5MB"）塞进布尔字段 shared → Rust serde 整类反序列化失败被静默
  丢弃。改为 shared=None（SharedSize 语义由 unique_size/size 承载）。
  实测：Docker 29 的 `system df -v --format json` 输出为单行 39.5 万字符的
  多段拼接 JSON，json.loads 直接失败——当前 _df_verbose 行解析恰好兼容，
  但属脆弱依赖，记为待加固点。
- **批 4 免责文案**：前端不再渲染后端英文 disclaimer，改用 i18n 双语键；
  docker 不可用时无免责展示。
- **用户新需求入池**：workbench 内 docker 容器/镜像简单管理（删除/停止）——
  已入 todo target 运行质量组，破坏性操作边界待立计划裁决。

# v2.1.13 批 6：拖动/粘贴图片给 agent（2026-09-19，分支 2.1.13-b6-image-drag）

- **上传通道**：新命令 `workspace_upload_image(workspace, name, bytes_base64)`——
  落盘 `<workspace>/.aisc/uploads/<毫秒时间戳>-<name>`（DEFAULT_IGNORE 使其对
  Explorer/变更投影不可见）；本地腿 resolve_contained 包容校验 + 无覆盖后缀 +
  原子 tmp+rename；远程腿 fs.mkdir（容错）+ fs.write（与 create_file 同模式）；
  单文件 20MiB 上限（不走 writeSession 的 1MiB PTY 通道）；basename 消毒
  （分隔符/引号/控制字符）。
- **拖入**：Terminal.vue onDragOver 接受 Files 类型（dragDropEnabled=false 的
  HTML5 DnD 捕获 File 对象；Windows 上 File.type 可能为空 → MIME+扩展名双
  判定）；受控 MIME（explorer 路径引用）优先分派；图片读 bytes → 上传 →
  插入带引号容器路径 token（无 Enter，D11-09/10 契约全保）；≤10 张一次写入。
- **剪贴板粘贴（同批）**：doPaste 先 readImage——有图走同一上传+插路径（容器
  内 agent 自身剪贴板结构性失效，宿主剪贴板是唯一粘贴图片通路），无图/失败
  回退既有 readText；capabilities 增 clipboard-manager:allow-read-image。
- **层契约**：workspaceUploadImage 列入组件白名单（与 writeSession 同类终端
  数据面——上传结果直接喂 PTY token）。
- 测试：dropPath 上传映射 + Rust 编译面（上传命令单测随下批补：本地手测先行）；
  local-gates 全绿。手测清单：拖 png/jpg/gif/webp 进 claude/codex、截图 Ctrl+V、
  非图片拒绝、远程 target、git 仓 untracked 观察。

# v2.1.13 批 5：变更页（git 双源 + 投影树 + diff）+ 底部预览移除（2026-09-19，分支 2.1.13-b5-changes-page）

- **D-11 底部预览彻底移除**：「偶尔出现」根因 = 变更面板 D11-16 例外保留单击
  预览（文件树侧 D11-01 早已移除）。全链清除：触发点/预览面板/样式/store
  状态与动作/ipc 包装/Rust workspace_preview 命令/i18n 废键；
  preview_path/PREVIEW_BUDGET 保留为 pub 备 diff 复用（已改注释）。
- **git 双源（D-6 用户确认：仿 vscode git 页、纯显示零操作）**：新 Rust 三命令
  workspace_git_info/status/diff——本地工作区 + 宿主 git + repo 三条件满足时
  `git status`（porcelain v1 -z，--show-prefix 过滤子目录）为权威源，否则回退
  现有 watcher 源（远程恒回退、非 repo 无感降级）；git 严格只读（-c
  core.autocrlf=false 置于子命令前）；watcher 事件降级为 freshness 触发（2s
  节流），git 源激活时不再累积 unattributed 日志。
- **呈现**：源指示行（git 分支·N 项 / 会话变更·N）+ 变更投影树
  （changesTree.ts 纯函数：目录聚合、搜索过滤、vscode 序）+ 底部 diff 面板
  （变更页专属：unified ±着色/二进制占位/512KB 截断；watcher 源点击仅选中，
  无 previewFile 回退）；搜索时自动展开命中目录。
- 测试：changesTree/store/git 三层 vitest + 组件用例全部更新为树语义（72 过）；
  local-gates 全绿。

# v2.1.13 批 4：docker 资源检测精细化（2026-09-19，分支 2.1.13-b4-docker-inspect）

- **只读深扫 `aisc maintenance cache-inspect`**（D-2，规格 docker-scan-fidelity.md）：
  新 envelope `aisc.docker-cache-inspect/v1`，五类逐项（镜像/容器/卷/构建缓存/网络），
  每行大小+will_be_cleaned 徽标+每类合计；采集矩阵以 `system df -v --format json`
  为主源（Docker 29.x 实测可用、官方未记载，能力探测兜底），buildx du 回退，
  卷大小默认 unknown（逐卷 du 分钟级）；可回收口径=未用镜像 ΣUniqueSize（去重，
  非 docker 的高估 RECLAIMABLE）+停容器可写层+可回收 cache；「现有一键清理会命中」
  徽标近似（不含 24h 龄过滤，disclaimer 明示）。
- **只读铁律**：采集仅 ls/df/du/ps，argv 契约测试钉死永不 prune/rmi/rm、prune
  永不带 -a/--all；cleanup/rebuild 链路零改动；无任何自动触发。
- **前端**：设置页磁盘组「详细检测」按钮 → 分组手风琴（行级+徽标+合计+免责）；
  首屏 df 摘要与全部手动按钮原样不动。
- 测试：python 17 断言（argv 只读钉死/尺寸解析/五类降级/回退）+ Rust 3 用例；
  真机冒烟：Docker daemon 未运行时优雅降级（docker_available=false）——主路径
  真机验证归入手测清单。local-gates 全绿。

# v2.1.13 批 3：远程 CLI 版本配对提示（2026-09-19，分支 2.1.13-b3-remote-pairing）

- **比较器**：serve.rs `compare_cli_versions`——strip `.devN` 后取前 3 段数字
  （对齐 update.py `_version_key` 语义）；任一侧不可解析返回 None（UI 静默，
  宁缺勿误报）。Workbench 2.1.x 轨永不参与比较。
- **探针命令**：`remote_cli_info(machine)`——按名查 settings.remoteMachines →
  to_ssh_target → 池化 serve 会话读 ready banner 的 cli_version（2.1.10 起一直
  在传、首次被消费）vs 本机 pin 的 `aisc version`（negotiate）；返回
  {remote, local, verdict: behind/equal/ahead/unknown, serve_protocol}。
  建池即探测：verdict 与实际服务的驻留会话一致。
- **UI 三落点**：设置页 machines 组「远程机器 CLI 版本」块（每台检测按钮 +
  判定 + behind 时展示/一键复制 `pip install -U aisc-cli`）；WorkspacePicker
  target 行「CLI 需更新」角标；switchTarget 到远程机器自动探测一次，behind
  弹 toast（每 machine+版本去重，action 跳设置页）。
- **硬门不动**：serve_protocol≠3 仍是硬错（四层兼容模型的 L4 软提示层）。
- 测试：Rust 比较器 8 断言 + vitest settings 3 用例（缓存/去重/降级/自动探测）。
  local-gates 全绿。

# v2.1.13 批 2：工作区 zip 恢复（2026-09-19，分支 2.1.13-b2-zip-restore）

- **导入半边落地（规格 workspace-zip-restore.md，方案 A+C）**：新 Tauri 命令
  `workspace_import_lifecycle(zip_path, target_path)`——按**新路径**重算 hash 落新
  目录（`workspaces/<hash(target)>/`，hash 契约不破）；剥离 zip 单一根（旧 hash
  不可逆）；zip-slip/多根/symlink 拒绝或跳过；机器本地易腐产物（lease/containers
  注册表/workspace-locks/daemon.pid/sock/*.lock）不入新家；目标工作区目录不存在
  则创建（runtime start 硬要求）；冲突（该路径已有生命周期数据）拒绝不合并。
- **导出补 manifest（方案 C）**：`workspace_export_lifecycle` 在 zip 根写
  `aisc.lifecycle-export/v1`（source_path/workspace_key/exported_at/版本/文件数）；
  导入端容错读取展示来源，v0 无 manifest 旧 zip 照常导入（R4：恢复不写 history，
  首次成功启动才入 recent）。
- **前端**：ipc `workspaceImportLifecycle` + store `importLifecycle`/
  `pickZipFile`/`pickDirectory`（F-A01 路由）+ WorkspacePicker「从 zip 恢复…」
  折叠面板（远程 target 隐藏；成功后预填路径不自动 preflight）+ zh/en 全键。
- 测试：Rust 7 用例（happy/多根/zip-slip/冲突/文件 target/v0/导出导入往返）+
  vitest store 2 用例 + picker 3 用例；local-gates 全绿。

# v2.1.13 批 1：发布链准备 + run 防重入（2026-09-19，分支 2.1.13-b1-release-chain）

- **CI 版本戳（D-4，selfupdate-e2e.md 选项 B）**：nsis-installer.yml 构建步在
  v* tag 触发时以 tag 版本覆盖 conf.version（--config 临时 JSON merge；分支构建
  不受影响）——修复「tag 版本 ≠ 嵌入版本」导致同 base preview/final 永不可自
  更新达的语义坑（preview.1 实嵌 2.1.12）。首刷观测点：DisplayVersion 对
  semver prerelease 的处理（装机后看注册表）。
- **自更新文案三处修正**：update.rs note「no final release published yet」→
  「no newer published version available」；zh/en hint 去「仅正式版通道」（preview
  与正式版均在检测范围）+「最新正式版/Latest final」→「最新版本/Latest version」；
  「安装并重启 / Install & restart」→「退出并安装 / Exit and install」（实际
  不自动重启，与 ready 文案对齐）。
- **cli run 防重入（批内小项，规格 cli-run-guard.md）**：label-less 的 `aisc run`
  在该工作区存在任意**运行中**容器（CLI 或 workbench 属主、任意系列）时硬拒绝——
  `AISC_ERR_CONTAINER_EXISTS`、exit 6、消息含进入/生命周期/多实例指引；移除旧
  静默复用路径（RunResult.reused 退役，main.py 摘要分支删除）；dead CLI 容器
  清扫与改名重建（r2#C）保留且仅限 dead；dead workbench 单例不动；
  `--label`/`--dry-run` 语义不变。测试：ReactivationReplaceTests 重写（6 用例）。
- 门禁：local-gates 全绿（pytest / cargo --lib / vitest 500 / vue-tsc）。

# v2.1.13 开工纪律事件记录（2026-09-19）

- **事件**：批 1 开工时 Claude 两处违规——①未切分支直接在 develop 工作树动码；
  ②把 todo「# 待处理」里的未排期项（cli run 防重入）自行拔高进本版本范围。
  用户纠正并裁定：项目确随批 1 实施，但三条规约固化（DEVELOP_WIKI §1.2）。
- **规约固化（DEVELOP_WIKI §1.2 开工纪律）**：①实施类开工前必须从 develop 切出
  工作分支；②计划外项不得自行入版——先经用户排期落入 todo target 再立文档；
  ③小项实施前同样先汇报处理方案与文档依据。
- 本条对应实施：`aisc run` 防重入守卫（规格
  `docs/plans/2.1.13-dev-plans/cli-run-guard.md`），分支 `2.1.13-b1-release-chain`。

> 原日志 L4435–4507 · [时间线](../../DEVLOG.md)

## 2026-09-21 批 10：provider 切换后 codex resume 修复

**问题**：切换 provider（cc-switch）后恢复旧 codex 会话报
`thread/resume failed: failed to load configuration: Model provider 'zhipu'
not found (code -32600)`。根因：rollout 的 session_meta 记录创建时的
provider，交互式 `codex resume` 在 TUI 引导时按当前 config 校验该
provider——切换后定义已不存在，直接失败。

**取证**（容器 3611198fe8bd，codex 0.154.0）：config.toml 仅剩 deepseek；
rollout 头部 `model_provider: "zhipu"`；CODEX_HOME 副本 + pty 复现真实
home 必现、副本不复现（副本之谜未深究）；`codex exec resume` 用当前
config 不受影响；`codex resume -c model_provider=<当前> -c model=<当前>`
错误消失、TUI 完整启动。

**修复**：`container/aisc-session-wrapper` 新增 `_codex_resume_overrides()`
——resume 时读 `~/.codex/config.toml`（tomllib，异常回退顶层正则；键缺失
不猜）把当前 provider/model 以 `-c` 追加到 `codex resume`。对话切换到
当前 provider 继续。claude/bash 路径不动。单测 5 例
（tests/test_session_wrapper.py）；vendor checksums 已刷新
（vendor-refresh.sh 在 Windows Git Bash 因 python3 缺失死在 Step 3——
Step 4 手动执行，后续可修脚本兼容）；运行中容器已 docker cp 直铺，
镜像重建后自然带上。

## 2026-09-21 批 11：聊天式只读对话查看器（history-worklog 批 2）

**范围**：`aisc conversation read`（schema aisc.conversation-read/v1：
user/assistant 消息、reasoning、tool_use+结果配对、注入上下文剔除、
单条字数硬上限、tail/before 反向分页）→ Rust conversation_read 桥 →
explorer store readConversationPage（F-A01 分层：组件不直连 ipc）→
ConversationViewer.vue 只读覆盖层（气泡+折叠 details+锚定分页）→
历史行悬停「查看对话」chip + 右键菜单项。provider transcript 严格
只读（模块头铁律不动）；resume 两调用契约零触碰。工作记录（批 3）
等用户需求捋清后再立项。

**顺手闭环**：详细检测缺镜像类（用户确认已可见，关闭）；点文件出
diff（确认已移除，代码有用户裁决注释）；远程 CLI 需更新提示（用户
确认 UI 正确）。

## 2026-09-21 v2.1.13-preview.1 发布

本日交付全量入版：批 8 终端链闭环（serve session 门、早期页乱码/满窗
截断、provider 切换 resume 修复）、批 9 历史页 agent 分组、批 10
provider 切换 resume（wrapper -c 覆盖）、批 11 聊天式只读对话查看器、
批 12 资源管理器滚动修复。手测全部通过（HANDTEST 批 8-12）。工作记录
（批 3）用户裁决移入待解决池。tag v2.1.13-preview.1 → NSIS prerelease。

## 2026-09-21 自更新 E2E 实测通过（2.1.12-preview.1 → v2.1.13-preview.1）——2.1.12 遗留账清

用户实机（Windows + Docker）按 selfupdate-e2e.md §7 全链实测：
装 2.1.12-preview.1 基线 → 「检查更新」正确检出 → 下载（sha 校验）→
确认退出 → 静默安装器卸旧装新 → Docker 升级链重建镜像。机器取证：
注册表 DisplayVersion=2.1.13-preview.1；安装文件 21:43 落盘；
super-claude:latest 21:44:54 自动重建且内含修复版 wrapper
（sha256 前缀 9bfb741c2b651399 逐字一致）；装机 sidecar 0.1.2 带
conversation read；PATH 恰一条 INSTDIR；旧运行容器按 upgrade 分支清理。
D-4 版本戳生效（嵌入全形 tag 版本）→ 阶段内 preview 迭代链可达。

**记入下批的三个观察项**：①静默升级完成后不自动拉起新版——用户视角
「什么都没发生」（本次误报来源），候选：NSIS 静默尾 Exec 拉起（注意
提权边界）；②staging 文件名用旧版本号（update.rs 已知瑕疵）；
③PATH 写为 REG_SZ，协议期望 REG_EXPAND_SZ（仅含 %vars% 时才有实害）。

## 2026-09-22 v2.1.13 收口（用户宣布，DEVELOP_WIKI §1.1 清单执行）

十二批次全部交付手测 PASS；v2.1.13-preview.1 在架；自更新 E2E 实测通过。
收尾清单逐项：①develop 已推送 + CI 全绿 ✓；②preview 已发布 ✓；③todo
版本条目全部 [x]（变更页经用户 2026-09-22 确认勾选；自更新体验三项经
用户裁决**显式转期 v2.1.14**——静默装后自动拉起 / staging 文件名 /
PATH REG_EXPAND_SZ）✓；④devlog 到位 ✓；⑤plans 归档
docs/archive/2.1.13-dev-plans/ ✓（README 状态表刷新为终态，WIKI 两处
路径引用同步）。「工作记录」维持待解决池。final 发布不在收尾清单内，
时机待用户裁决；下一阶段 2.1.14 待开题（版本 bump 随开题走）。
