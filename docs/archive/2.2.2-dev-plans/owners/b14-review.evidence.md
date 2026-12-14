# 第 14 批 · 评审修复与复测

2026-12-13，Windows x64、Python 3.12.7、Node 22.24.0。独立工作树 2.2.2-b14-review 以 a6b975c0 开工，setup-subagent-worktree.sh --check-only 通过。修复提交 3730da19、3b2a8f1f、cee0ae9f。依据 D-38 至 D-44 和 #144–#151，未改版本、推送或发布。

## U-23 · 升级和回滚

- 预检 CLI 初测将未知 user.pyc 判为可继续。预检与严格校验共用禁用路径枚举后，下载目录、嵌套凭据名、缓存目录及禁止的顶层目录均进入相对路径清单，NSIS 使用原有备份移出提示。历史摘要仍支持 SHA-256 与 SHA-512。
- 原件移走后插入同名文件，初测返回 44 且覆盖并发文件。修复后仅发布完整副本，回滚按文件身份和摘要判断，冲突返回 46，保留他人文件及带映射的原件。无法清理临时备份时重试两次，持续失败返回已安装和清理告警，CLI 48 由 NSIS 提示后继续。
- 当前用户安装仅传版本、PATH 操作枚举和预计大小。CLI 在替换前保存固定 HKCU 字段，在安装目录校验后写入并回读。拒写卸载信息恢复原文件和 PATH 原类型，解除故障后重试通过。并发 PATH 更新初测丢失、迁移到手动路径初测误记归属，复测均已保留用户更改。静默换目录时探测副本先剔除原安装拥有的精确项，保留相同前缀项和其他 CLI。另有冲突时仅撤销旧项。
- 运行 python -m pytest tests/test_upgrade_preflight.py tests/packaging/test_artifact.py tests/test_installer_static.py tests/packaging/test_windows_upgrade_cleanup.py。真实文件和 CLI，注册表使用内存替代，定向测试含替换后注入 .pyc 及 43–46 和 48 跨层映射。Windows CI 脚本改为首个原件进入备份后再注入校验失败。
- 并行隔离 QA 的集成工作树日志 .tools/b14qa/check14b.log 记录 PyInstaller CLI e350497a… 预存 .pyc 预检 1、直接安装 43，替换后注入 .pyc 加并发编辑返回 46，并发文件与原件均保留。另一次单独注入校验失败返回 45。 .tools/b14qa/reg14b.log 记录模拟 EstimatedSize 拒写返回 45，原注册值及 637 个文件 SHA-256 全部恢复。重试成功写入 18 值，安装后 638 个文件。
- .tools/nsis14/run-8b666b/build.log 记录 630 个资源路径及替身应用的 Tauri NSIS 编译，probe/results.txt 记录使用参数记录桩的 12 项分支测试通过，覆盖空格路径、四种 PATH 决定、暂存失败及退出码。补齐静默迁移后，.tools/nsis14/run-d7fa1a/probe/results.txt 含 remove 共 13 项通过。b51 的实际 Docker 隔离范围见 [原证据](b51.evidence.md)，本次未操作真实用户注册表和 Docker 镜像。

## U-24 · 终端及验收状态

- 组件首测在同批两次查询发出 0 条或 1 条应答后抛错均漏答。修复后按写入完成回调推进游标，保留未完成批与已经发出的应答数。0、1、2 三种断点均按序各应答一次。terminalScrollOwnership、tokens、layerContract 共 26 项通过。
- workbench 运行 npm run build 和 npm run test:protocol。Chromium 加载实际 dist 产物后双查询有序、回调完成、屏幕 AB、无页面异常。第二个用例经 Vite 挂载真实 Vue、Pinia、xterm 和样式，模拟 Tauri IPC，先验证两条模式查询超时恢复。扩展到设备状态、次设备属性和模式查询时初测发现前两条重复，补齐应答识别后再测三条已发送、末条待发送的中断，四条应答按序各一次。
- 160×220 CSS 像素面板实测，英文重载、复制、关闭分别约 122×30、125×45、85×30，中文为 109×34、109×34、82×34。允许纵向滚动，无横向溢出。真实点击覆盖持续失败、解除故障后重新加载、复制、主动关闭。
- python -m pytest tests/test_preview_acceptance.py 共 21 项通过。无人工干预但首测失败的复测报告初测误判 PASS，修复后 automation 保留 FAIL。

## 范围与缺项

pwsh -NoProfile -File scripts/agent-gates.ps1 -Scoped -Base 2.2.2-implementation-integration，记录 01c24089af5e。Python 2129 通过、76 跳过。该次范围门禁 FAIL，独立工作树缺少未入库侧车，cargo test --lib 编译中断。复用集成树的 binaries 与 nsis/bundle 作为编译资源后，单独复测 cargo test --lib，437 通过、2 忽略。Vitest 全量 117 文件、1094 项通过。补充静默换目录及设备应答回归后另做定向验证，安装、预检和验收状态五个 Python 测试模块 183 通过、1 跳过，终端、滚动归属、tokens、分层契约 38 项通过。npm run build 及 test:protocol 通过，check-plan-consistency 通过。全量合并门禁由集成分支运行。

安装版 #151 仍为 NOT RUN。必须另用同一发行候选产物验证安装矩阵、真实注册表、升级及镜像重试、十组 DOM/WebGL、原会话和任务、可见及隐藏窗口、系统剪贴板。以上不作为安装版签收。
