# T04 · 安装入口与交互确认

2026-12-25，Windows x64，分支 2.2.3-b1-t04，基点 3f0e598102a22be9b620b399d403d7370a0bc5e4。实现和本记录同一提交。环境自检、工作树检查及 Python 源码位置通过。未触及个人安装和数据。

| 操作 | 预期 | 首测与干预 | 复测 |
|---|---|---|---|
| 临时目录编译独立入口，传 /S、/P、/UPDATE | 调用方收到 50，无 UI、无卸载 | 旧模板无法单独构建。增加入口，首次编译中文编码失败，显式使用 UTF8 | PASS，三种参数均为 50，目录内没有卸载执行程序 |
| NSIS 静态检查、事务与预检 | 安装前检查，禁止覆盖，保留 42 至 48，事务覆盖双文件 | 原模板允许重装，新增文件被旧清单拒绝。调整模板、受管清单及注册事务 | python -m pytest tests/test_installer_static.py tests/packaging/test_artifact.py tests/test_upgrade_preflight.py -q -rs，160 passed，1 skipped（平台不支持符号链接） |
| 设置页与语言文件 | 打开安装器前提示卸载和重新运行安装包 | 旧文案缺步骤，补充设置、确认及菜单更新提示 | Vitest SettingsForm.test.ts 和 src/i18n 共 37 passed |
| Tauri bundle --ci -b nsis --no-sign | 实际 Handlebars 渲染与 makensis 编译成功 | PASS，首次 SHA256 F0E7D886579D08EA4236203F97CF15F2B49EBD50F2AB07AEF4D29627C8F1C17A | 加入并发保护和注册表异常检查后 PASS，SHA256 0F4753447D70FF3776A7A47AEED7C534E79B6FEA04B17C2BFFEB0ACCC8574560 |

本地两次编译仅检查模板，使用独立 target 和已有 Workbench 二进制、旧 sidecar，版本仍为 2.2.2。不可安装或充当候选。无 Actions 运行标识。

## 交接

- NSIS 原生卸载器启动临时副本后立即返回，见 [NSIS Main.c](https://github.com/kichik/nsis/blob/master/Source/exehead/Main.c#L305-L392)。安装事务写入 uninstall.exe 作为同步拒绝入口，另写 uninstall-ui.exe 承载交互卸载。二者均拒绝静默操作。HKCU Software\aisc\AISC Workbench 的 InteractiveUninstaller DWORD=1 标识新入口。
- T08 从 UninstallDetected 接入。已再次核验 DetectedDir 与 DetectedVersion，旧版当前保守提示手动卸载。旧版兼容、卸载完成核验及提示由 T08 完成。T05 负责清理开关。
- T09 保留双文件与注册项的事务回滚。T10 必须从同一提交重建 sidecar。T12 的程序枚举须排除 uninstall-ui.exe，快照须包括两个卸载文件。
- P04 隔离 Windows 中英文真实安装、启动、版本与目录矩阵、取消及关闭、拒绝码 49、已安装入口 50 和前后快照均 NOT RUN，待统一候选与隔离环境。未做故障注入。
范围门禁首测 FAIL（50057790a430），Python 2200 通过，Rust 437 通过。Vitest 1104 通过，MenuBar 一项仍硬编码旧提示。更新断言，要求版本、卸载和重新运行提示同时出现，重跑完整范围门禁。
针对菜单、设置和语言的 48 项测试通过。范围门禁复测 PASS（e6781fa012f3，310.59 秒），Python 2200 passed / 76 skipped，Rust 437 passed / 2 ignored，Vitest 1105 passed，vue-tsc 与计划一致性通过。

## 复核修正 · T04/T05

2026-12-25，Windows x64，2.2.3-b1-t04fix。起点 0928cc03，合入 T09 后基点 87e9b167。实现和证据同一提交。加载 agent-env.ps1 后，Git Bash 工作树核验和 Python 源码定位通过。所有文件操作回归使用临时测试目录。

- 原模板会执行安装目录下匹配 aisc*.exe 的文件，且 /UPDATE 或目录中发现 CLI 就会触发 Docker 清理与重建。新增静态检查首测失败。已删除这条覆盖升级链路，安装阶段仅使用安装包提取的 CLI 预检和写入，不创建重建标记。显式选择卸载清理的检查保留。
- 按 D-96、D-103 与 01c 的独立安装边界，替代 KI-5 安装器执行 PATH 命中程序、比较旧版并询问前置接管的行为。首测发现仍执行命中程序。修正后仅读取 PATH、提示冲突，不执行或接管。Workbench 显式外部 CLI 选择不变。
- 独立 aisc.exe 和 wg-transcode.ps1 首测误通过预检。修正后报告这两项，安装器沿用文件冲突码 42。新装事务显式传 --fresh，写入前复核所有受管目标。已确认归属的下载仍走原目录清单和摘要校验。晚到的独立文件与资源冲突返回准备失败 43，非冲突文件保持原样。保留原有事务回滚测试。
- 模拟创建新目标后、独占发布前并发写入同名 CLI。首测保留独立文件但目录非空、返回 46 且丢失诊断。改为先检查额外条目，再决定能否清理备份。复测保留 CLI 与脱敏 failure.json，记录 files / cleanup / 46。
- 独立 CARGO_TARGET_DIR 下运行 Tauri bundle --ci -b nsis --no-sign，模板渲染及 makensis 通过。SHA256 840C5DC02BBB75E8B074A3DBFBD0EA9B569D922E9DB3806022312142E33C21AB。复用现有 2.2.2 Workbench 和旧 sidecar，仅作模板检查，旧 sidecar 不支持 --fresh。未运行安装包，无 Actions 标识。P04、P05 真实 Windows 安装、卸载、注册与 Docker 快照 NOT RUN，待 T10 重建同提交候选。
- 定向运行 python -m pytest tests/test_installer_static.py tests/packaging/test_artifact.py tests/test_upgrade_preflight.py -q -rs，166 passed、11 subtests passed、1 skipped（平台不支持符号链接）。
- 范围门禁 pwsh -File scripts/agent-gates.ps1 -Scoped -Base 2.2.3-wangyuncepu-integration 首轮 1f3f3b5592b3 为 UNKNOWN（补并发回归时输入变更）。最终 fbaa35634628 为 PASS，Python 2308 passed / 76 skipped，Rust 437 passed / 3 ignored，Vitest 1107 passed，vue-tsc 和计划一致性通过。

### D-170 · 证据复用与待验范围

2026-12-28 · [中文首装与启动](../T12/lab.md#L482)和 [CI 迁移原报告核对](../../acceptance.md#L132)按各自范围采纳。只在候选、环境前提、操作和观察结果一致时复用，开发模板编译不能代替真实安装包。英文首装、四组版本验证及[剩余交互](../../acceptance-scope.md#p04-安装保护与双语矩阵)见下文。故障注入另行授权。低版及异目录的 Actions 缺口见 [U-108](../../acceptance-scope.md#u-108-整改归属)。

## D-187 · 双语安装保护材料

[场景及路径裁定](../../../../DECISION.md#L599)。原 .542 运行 52095072310 第 1 次，提交 66e02ff0。使用独立日志清单摘要调用 nsis-candidate.py verify，退出 0。[安装包与清单摘要](../../acceptance.md#L136)一致。历史基线按 [FIXED](../../../../../../../scripts/acceptance/release_baselines.py) 核对，2.2.2 取自本地历史发布归档，2.1.19 从官方发布页取得。保留首次 TLS 握手失败及 API 限流记录，重试仍用系统证书校验，最终下载摘要匹配。四个文件写入只读 AISC_P04，ISO SHA256 `8f846de046eaa912e9ed4c50056468f4681a50a297e0bd561f1ba3ec6f0532aa`。准备材料不计入安装实测。

### P04 独立克隆

2026-12-28 · fresh-005 已保存。使用仓库 clone-hyperv.ps1 从关机的 AISC-QA-Win11 / Clean 导出、复制并生成独立虚拟机 `d41dadf8-28cd-48a4-9884-a1dac831c4c2`，身份复核后仅为新克隆分配 BIOS `729b015f-05e5-4d6a-8754-a79138f957ae`。路径 `F:\AISC-QA\p04-001\guest`，动态独立磁盘无父盘，网卡未连接交换机，标准检查点，D 盘只读 AISC_P04。基线仍关机，历史五台克隆均 Saved。

来宾通过 PowerShell Direct 核对虚拟机和来宾身份、D 盘标签与清单摘要、运行及提交、安装路径、两处卸载注册项、Python 3.12 与 PowerShell 7。无安装，C 盘剩余约 124 GB。16:23 检查时重定向服务已停，尚无登录桌面。此为安装保护材料核对，不替代需要 Docker 的完整 Fresh 预检。专用临时材料位于宿主 `F:\AISC-QA\Setup\b1-d185`，不包含凭据。待基本会话登录 AiscQA 后再建干净桌面检查点。

16:25 在来宾直接从 D 盘复算 .542、2.2.2、2.1.19 三个安装器 SHA256，3/3 与预期匹配。桌面进程仍为 0，新克隆未执行安装。后续依次为 cnSame、enSame、cnOld、enOld。每次从同一干净桌面检查点的独立可写状态开始，保存每组证据后再恢复，仅操作本克隆。禁止确认实际卸载。

### D-187 实机结果

2026-12-28 · 主开发确认登录后复核 AiscQA、基本控制台、剪贴板隔离、无旧安装及无运行中的 Workbench。16:27:14 在上述独立克隆创建标准检查点 `D187-Desktop-clean`（`b6a43c35-af7e-438f-90b0-0c16fcd319f8`）。每组开始前核对目标、无共享、无网络、未安装和控制台状态。每次先把结果单独取回宿主，再恢复该检查点，只使用对应克隆的临时可写状态。未操作原 Clean 和以前五个克隆的安装，未执行卸载、构建镜像或故障注入。

临时检查通过 PowerShell Direct 派发 AiscQA 限权桌面任务。每轮在来宾验证三份安装包和候选清单的摘要，以进程 ID 限定真实安装器窗口。核对欢迎页实际语言、版本、目标目录、保留说明及唯一默认勾选的卸载单选项。选择下一步时检查二次确认的路径、版本、不自动安装说明和默认否，只点否。再次运行，在已安装页面直接关窗。比较每次操作前后产品注册项、卸载项、用户 PATH、程序目录、数据目录及外部样本项目六份摘要。目录原本不存在时仅证明未新增。退出码 1 的主动关窗依据既有取消判据和状态对比判断，单独保留退出码。

- 中文同版首轮已显示安装完成，未在等待窗口内检测到安装器退出，临时任务记 FAIL，未进入同版检查。恢复干净快照，使用实际完成页控件确认并等候退出，安装器返回 0，633 个资源文件与原包清单一致。重开 .542 时自动沿用简体中文，脚本仍期望语言选择框，经窗口只读核对后取消欢迎页，保留第二次脚本 FAIL。两次均不计为产品验证通过。
- 调整临时脚本兼容安装器记忆语言，仍要求实际欢迎页及卸载说明文字匹配目标语言。核对六项摘要与第二次记录一致后，在该安装上继续验证两条退出路径。此前已存在的独立 CLI 触发 PATH 保护提示，仅确认了这条提示。此提示不单独作为 P03 签收证据。
- 英文首装退出码 0，核对 633 个资源摘要后，直接启动本次安装的 workbench.exe，确认其进程创建了可见的 AISC Workbench 主窗口，随后结束本次启动的进程。仅覆盖原生窗口启动，不证明英文版全部功能。
- 中文对 2.2.2 的基线安装中，出现旧版系统 PATH 提示。辅助检查脚本提取窗口枚举函数时未匹配变更后的函数签名，误执行检查入口。它使用的参数不是介质路径，启动文件未找到，向同一日志写入 FAIL。原基线进程继续运行，确认提示后正常结束。该日志同时含辅助失败与主任务通过，不能直接作为通过证据。保留混合原件，核对六项原始摘要完全一致后在原基线重新执行 .542 两条退出路径，使用单独报告。
- 英文对 2.1.19 的历史安装基线注册版本和产品版本匹配，.542 显示原版本、原路径及保留说明，二次确认选否及关窗均保持原状。末轮证据已取回，仅清理末轮临时任务和测试目录。P04 克隆离线运行，保留已装 2.1.19 和干净检查点。fresh-005 仍为 Saved。

#### 结果与证据索引

原 .542 的四份有效报告均由宿主独立复算。每份都验证实际语言、版本、唯一默认选中的卸载、默认否、数据保留提示、两个退出路径的前后摘要及产品版本。四次确认选否退出码均为 0，四次直接关窗均为 1。两组同版均无原数据目录，两组历史版均有数据目录。不能据此推断卸载后的数据保留。无自动升级、直接覆盖或另装操作。

宿主证据目录为 `F:\AISC-QA\Evidence`。时间取报告文件的本地修改时间。

| 时间 | 观察结果 | 报告 | SHA256 |
|---|---|---|---|
| 16:31:53 | 中文同版 · 首装等待退出 FAIL | `cnSame-0c8d6d53b11f.txt` | `63ce8c434d4d424d56d8b8a77ec5bee18646479cde163d54e771f108a3c9f54b` |
| 16:38:09 | 中文同版 · 缓存语言导致检查 FAIL | `cnSame-b041a541bb37.txt` | `b7576c8a41f9b84451f8844e8990bf5820f951a3906e29c0d5fb097d2b01c259` |
| 16:39:09 | 中文同版 · 原安装续验 PASS | `cnSame-9369adf40df8.txt` | `b83d8f9710c03d7903a53bb1edf6244434ae2b7c75558f70b775cc398a968112` |
| 16:45:29 | 英文同版 · 首装、启动及两条退出路径 PASS | `enSame-4b6319c67d9d.txt` | `a3aee3211ddbaa2f70e25dd04599c1abe7169a87f04dfb5b93976e2d44dff056` |
| 16:53:59 | 中文 2.2.2 · 混合记录，含辅助脚本 FAIL，不计通过 | `cnOld-b4af595b5ae4.txt` | `294d529e754cee2b9f6d8af4e42f72754792356c0fc6a8e266d021316afa1b3d` |
| 16:54:29 | 中文 2.2.2 · 独立复验 PASS | `cnOld-f3ba4c42554d.txt` | `b106cc6b3cf83557059609ef0f73c309d702394b0d6b9d60d4da1f3e4fa497ff` |
| 17:00:39 | 英文 2.1.19 · PASS | `enOld-b819aadac5d0.txt` | `a9b7fe5ccce0b7b24d3d186ef775ed82ed21563f694fcb34da4fd896a854c84b` |

**D-187 范围通过，P04 未签收。** 本轮未点确认继续，未验证实际卸载、独立卸载入口、更新入口、指定异目录防绕过、矛盾状态或故障。本批异目录 Actions 仍为 NOT RUN，按 D-184 把真实降级交 Preview。保留原 CI 已覆盖的独立断言。
