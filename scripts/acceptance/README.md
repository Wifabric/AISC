# Windows 安装版验收

在仓库根目录用 PowerShell 7 运行。需要 Python 3.11+、项目测试依赖、Docker Desktop 的 Linux 容器模式和安装包旁的同名 .exe.sha256。桌面探针另需 Node 22 和 workbench 内的 npm ci。使用已安装版本构建的 super-claude:latest。每次使用新的输出目录。报告、截屏和原始日志仅留本地。

```powershell
$install = 'E:\AISC Workbench'
$version = Read-Host '已核准的候选版本，如 2.2.2-preview.N'
$exe = ".tools/previews/$version/AISC-Workbench-$version-setup.exe"
$out = ".tools/checks/$version-$(Get-Date -Format yyyyMMdd-HHmmss)"
New-Item -ItemType Directory $out -ErrorAction Stop
pwsh -File scripts/acceptance/preview.ps1 -InstallDir $install -Installer $exe -Full > "$out/first.json"
```

首次失败先保存报告和原因。仅在获授权后干预。复测引用上次报告，按实际操作选择 files、config、dependency 或 none。报告保留首次结果和上一份报告的摘要。独立安装另一版本时另起记录。

```powershell
pwsh -File scripts/acceptance/preview.ps1 -InstallDir $install -Installer $exe -Full -Previous "$out/first.json" -Intervention files > "$out/retest.json"
```

## 桌面和生命周期

退出 Workbench，在专用机器使用中文 UI、隔离测试账号和干净工作区，不带真实密钥。脚本核验安装目录与本地镜像，临时创建数据根、WebView2 配置和工作区，结束后删除。两次均保持原生窗口可见、无遮挡，确认 1580×960 WebView2 中实际显示完整画面。隐藏窗口仅供诊断。

```powershell
python -B scripts/acceptance/desktop/run.py $install $exe "$out/dom" --visible --renderer DOM
python -B scripts/acceptance/desktop/run.py $install $exe "$out/gl" --visible --renderer WebGL
```

逐次保存 desktop.json 与截图。顶层 renderer 为目标，格内 renderer 来自当前 xterm 的活动 WebGL2 画布或 DOM 行。WebGL 未启用或回退则该格失败。readyMs、launchMs、firstScreenMs、responseMs 均为当次 Node 探针起点后的单调毫秒数。就绪后分别从点击新建普通 Bash、点击官方登录、在 Bash 提交 CLI 命令计时。启动至明确的按键反馈需 ≤30000 ms。探针仅导航登录页，不提交登录或真实请求。CLI 按方向键前后比较当前缓冲区文本与样式，Bash 使用两次 printf。缓冲区更新不能证明像素显示，须逐格核对窗口和截图，排除空白、异步重绘与无关键盘变化。

在另一轮独立的手测中加入 `--recovery`。仅在临时窗口给当前 Bash 视图的 xterm.write 注入异常，无产品开关。按 [b55 手测步骤](../../docs/archive/2.2.2-dev-plans/HANDTEST-supplement.md#b55) 逐条操作，需专用剪贴板。手测流程完整也只记 PENDING。测试脚本本身可用 `node --test scripts/acceptance/desktop/screen.test.mjs` 复核，需已安装的 Playwright Chromium。

仅在可信本机镜像上明确启用 socket 测试。用安装版 CLI 创建临时工作区，核对五轮挂载、ID、限制和持久标记。输出 checks 各列依次为策略、容器 ID 前缀、挂载、socket 检测退出码和 docker ps 退出码。故障注入仍由源码集成测试负责。

```powershell
python -B scripts/acceptance/lifecycle/run.py $install $exe --allow-test-socket > "$out/lifecycle.json"
```

## 升级和签收

NSIS 工作流在一次性 Windows runner 上验证首次安装、重复安装、历史 2.1.19、当前稳定版和同版本号最近一次已发布的较低编号预览。升级脚本会覆盖安装并卸载，仅限 CI。每次核验候选版实际安装目录。preview.1 没有上一版，后续编号找不到历史预览时中止。已验证的 2.1.19 无需重复安装。

在 previewN.md 的 acceptance 块登记首测、干预、自动化、桌面和手测结果。原始升级失败保留在 upgrade。全新安装指本机全流程。decision 取 PENDING、REJECTED 或 ACCEPTED，签收须有 decision_id 指向 DECISION.md。计划首页只链接最新结果。下面的命令用本机报告复核汇总，未干预时用 first.json。

```powershell
python scripts/acceptance/status.py docs/plans/2.2.2-dev-plans --reports "$out/retest.json" "$out/dom/desktop.json" "$out/gl/desktop.json" "$out/recovery-dom/desktop.json" "$out/recovery-gl/desktop.json"
bash scripts/check-plan-consistency.sh
```

只有同一安装器与镜像的完整、可见双报告才可能汇总为桌面通过。单份可复核历史失败。命令成功代表记录一致。BLOCKED 仍表示验收受阻，PENDING 等待裁定，ACCEPTED 需要主开发明确签收。

## 首测证据和故障恢复

安装包、同名 .sha256 和 candidate.json 由发布脚本生成。版本记录的 acceptance 块写入 version、commit、sha256、image_id、release_decision，实际覆盖通过时还需 upgrade_decision 和 upgrade_target。参见 preview6.md。legacy_reports 仅用于本次改造之前的 preview.6 原始报告，不要复制到新版本。无干预首测使用 first.json。按完整用例名单、版本、提交、安装器摘要、镜像和实际渲染器校验。默认不打印原始终端和剪贴板内容。

在专用临时工作区执行下列命令。日常 Workbench 已运行时探针拒绝启动。两次使用不同的输出目录，保留先前结果。

~~~powershell
python -B scripts/acceptance/desktop/run.py $install $exe "$out/recovery-dom" --visible --renderer DOM --auto-recovery
python -B scripts/acceptance/desktop/run.py $install $exe "$out/recovery-gl" --visible --renderer WebGL --auto-recovery
~~~

核对 exercise.json 和截图。持续任务、首尾滚动、实际页面缩放、故障计数、按键与应答、手动重载和主动关闭均需符合预期。未测试剪贴板的两份报告只计 PENDING。单一渲染器不构成完整证据。手动操作仍使用 --recovery。原始报告为本地材料，主开发签收单独记录。

## 官方刷新回归

关闭 Workbench 后运行以下命令。使用前文定义的安装路径和已核验安装器，正式版安装器在 .tools/releases/v版本 下。每个输出目录须为新目录。

~~~powershell
foreach ($locale in 'zh-CN','en-US') {
    python -B scripts/acceptance/desktop/run.py $install $exe "$out/official-$locale" --visible --official-refresh $locale
    if ($LASTEXITCODE) { Write-Warning "Inspect $out/official-$locale/desktop.json" }
}
~~~

仅在临时数据根、临时工作区容器内设置合成标记和显式官方测试行。分别记录初始 default 和显式官方、两端、取消、列表刷新、确认及另一端标记。任一项失败则该语言进程返回非零。2.2.2 的 Claude 初始行已知失败须保留，不能以第二次确认为通过。此套件独立于普通桌面报告。

自动恢复依次检查默认跟随、上翻后阅读位置、持续输出时下滚推进、暂停后上翻并回到固定末行、恢复输出后无滚轮连续跟随 3 秒。每 120 ms 采样，单阶段最多 8 秒和 60 次滚动。exercise.json 的 scrollTrace 记录阶段、相对时间、滚轮增量、视口、底部、实时计数、行列数、实际渲染器和标记布尔值。核对 desktop.json 中 Bash 的 auto 选择与降级原因，事件缺失或回退 DOM 均不能证明 WebGL 通过。未测隔离剪贴板的报告仍为 PENDING。

<a id="preview-readiness"></a>
## 预览前隔离环境清单

~~~powershell
pwsh -File scripts/acceptance/vm/readiness.ps1 -Version $version > "$out/readiness.json"
~~~

无独立基线时直接运行，四项记 MISSING_ENV。若已有专用快照，在来宾控制台加 -GuestUUID 和实际 -InstallDir。确认禁用宿主共享剪贴板后才加 -IsolatedClipboard。READY 仅表示只读环境预检成功，AUTH_REQUIRED 表示该场景仍需授权和安装包核验。每个快照分别记录。将当前版本、快照类别、四项状态、CI 可替代范围和待裁项记入本轮计划。预检不会安装或注入故障，缺环境时不转用日常机器。恢复场景实际执行也需 -IsolatedClipboard。

## 一次性 Windows 来宾机

内部候选和 Preview 都需要专用 Windows x64 来宾、本地控制台、独立的 Docker Desktop Linux 引擎和独立测试账号。清洁基线内预装 WSL2、WebView2、Git、PowerShell 7、Node 22、Python 3.11+、测试依赖与 workbench 的 npm ci。禁用共享剪贴板、文件夹和驱动器重定向。禁止将开发机或已有个人虚拟机用作基线。

- Hyper-V 使用关闭状态的第 2 代专用基线。断开虚拟交换机、卸载 ISO 后建立离线检查点。用 [clone-hyperv.ps1](vm/clone-hyperv.ps1) 指定基线 ID、检查点及全新目录，先加 -WhatIf，复核后再创建。核对新 ID、磁盘位置和断网状态，只用基本会话。
- 创建时仍须预留导出和导入两份磁盘空间。脚本确认新虚拟机关机、配置和磁盘均位于本次 guest、磁盘数量匹配且每块盘独立可用后，自动清理本次 export。校验失败时保留现场。若清理中断，先复核剩余文件与磁盘引用，不要对父目录递归清理。日后退役 guest 需单独核对证据和授权。
- 内部构建保留原始 candidate.json 和安装包，清单摘要、提交、运行号和轮次从 Actions 独立取得。用 [guest.ps1](vm/guest.ps1) 传 -ManifestSha256、-Commit、-RunId、-RunAttempt 及来宾预检参数，先运行 -Scenario Preflight。实际安装还需 -Decision 指向本候选 guest 授权，范围为场景名、冒号和斜杠形式安装路径，不生成 Preview 标签。2.2.3 起 ImageRetry 使用已安装前版、保留合成工作区、无 super-claude:latest 的基线，确认卸载后另行安装，记录首次构建失败及重试结果。
- Preview 继续核验标签和摘要。2.2.3 起也要按卸载、重装分步核对。恢复探针仍需隔离剪贴板和同包安装。

### VMware 与早期 Preview 操作参考

以下覆盖升级与镜像重试操作仅适用于 2.2.2 及更早的 Preview。

1. 准备不含真实账号的 Windows 10/11 x64 VMware Workstation 快照，启用嵌套虚拟化与 3D。安装 Docker Desktop WSL2、WebView2、Git、PowerShell 7、Node 22 和 Python 3.11+。准备 AISC 测试依赖、workbench 内的 npm ci、已下载的标签和候选三件套。保存纯净快照和装有前版及合成工作区的快照。不得将日常安装或 XP 机器用作基线。
2. 关闭基线，从宿主执行 pwsh -File scripts/acceptance/vm/clone.ps1 -Vmrun 路径 -Baseline 基线.vmx -Snapshot 快照名 -Destination 未使用的目录 -WhatIf。复核后去掉 -WhatIf 并按需加 -Start。每个场景创建全新克隆，禁用共享文件夹、复制、粘贴、拖放和 USB 自动连接。检查控制台剪贴板与宿主隔离。
3. 在克隆的本地控制台核对 (Get-CimInstance Win32_ComputerSystemProduct).UUID。在项目根执行 pwsh -File scripts/acceptance/vm/guest.ps1 -Scenario Preflight -Installer 安装包 -GuestUUID 克隆UUID -OutputDir 新目录。默认只检查身份、引擎、版本、标签和摘要。预检失败时不执行。限制在本地 desktop-linux 引擎，禁止生产凭据、远程 Docker 和共享剪贴板。
4. 单独授权后指定场景并加 -Execute。Fresh 使用空安装目录。ImageRetry 使用前版快照，按屏幕提示在来宾机中断 Docker、恢复、取消后重开并确认重试。LowSpace 指定独立限额卷，卷标 AISC-QA，剩余空间不超过 256 MiB。三个安装场景均用 -Decision D-N 指向匹配当前来宾机安装路径的授权。Recovery 在已装同一候选版本的克隆中运行两种渲染器并使用专用剪贴板。每轮另存 guest.json、安装和界面报告，保存原始失败。只将脱敏结果回写计划。人工核对原工作区和弹窗后由主开发签收。

## 预览单项豁免

主开发须对具体验收差异明确裁定。每项在 DECISION.md 独立记录原话、依据及补验去向，结构行为 `decision|D-N|waive|完整预览版本|主开发|安装器小写SHA256:字段:原结果|原话`，正文用「」引用原话。脚本只验证记录一致性，执行人仍须核对真实授权。

在验收块增加 `"waivers":{"fresh":"D-N"}` 等引用。仅限 fresh、upgrade、automation、desktop、recovery 的 FAIL 或 NOT RUN。保留原字段、原报告和缺测子项。用 --reports 复核时，report_sha256 必须是本次全部输入文件的小写 SHA-256 升序列表。不同结果、不同证据或不同候选不能沿用。无报告的计划校验仅核对登记内容。

源码、发布、人工手测、干预、证据一致性和独立签收仍按原门禁执行。进入正式发布阶段（新版 4，旧版 5）时另填 close_decision，引用本版本及已签收预览的 close 裁定。正式发布仍须另行授权。

## 从 2.2.3 起回放迁移

以上覆盖安装示例仅适用于 2.2.2 及以前的目标。新目标在隔离环境分别保留 full、migration、manual、可见窗口 DOM 与 WebGL 各一份 desktop 和 recovery。首份必须是 full，其余顺序不限。发布前由 release-final.py 直接使用同一检查入口和原始报告。

~~~powershell
python scripts/acceptance/status.py docs/plans/2.2.3-dev-plans --manifest "$out/candidate.json" --manifest-sha256 $manifestDigest --reports "$out/first.json" "$out/migration.json" "$out/manual.json" "$out/dom/desktop.json" "$out/gl/desktop.json" "$out/recovery-dom/desktop.json" "$out/recovery-gl/desktop.json"
~~~

migration 与 manual 各用一个 JSON 对象。suite 为对应名称，commit 为完整提交，install.version 与 install.sha256 对应同一目标和安装器。checks 是含 case、status 的数组。每个 case 恰好一次，结果取 PASS、FAIL 或 NOT RUN。顶层 status 有失败取 FAIL，否则有未测取 NOT RUN，否则取 PASS。

- 复算原件和调用 release-final.py 时另传 --manifest 及 --manifest-sha256，分别使用原预览作业的 candidate.json 和从 Actions 日志独立取得的清单 SHA256。该清单是身份依据，不计入七份报告。从已核验的 candidate.json 复制 cli_version、run_id、run_attempt 和 releases 到 acceptance 块。前三项与 migration 一致。保留 first_status、intervened=false 和 intervention=none。通过时 completed_baselines 依次为目标 Workbench 版本、2.1.19、2.2.2，存在适用前序 Preview 时再追加该版本。
- migration 逐项填写 build、fresh、reject_overwrite、cancel_unchanged、confirm_uninstall、separate_install、data_restore、file_conflict、rollback、alternate_directory、reject_downgrade。存在适用前序时还须 previous_preview。
- manual 单独填写 maintainer，记录主开发手测结果。另行签收仍需 decision_id。
- 支持报告使用原始结果。保留干预复测作为附加记录，不能以其覆盖首测。full 复测沿用 -Previous 和 -Intervention。

acceptance 块删除 upgrade 及其覆盖授权字段，改为 migration 对象，键为上述适用项，值为各自结果。fresh 同步取 migration.fresh。automation 记录 full 当次结果，另抄 first_status、intervention、intervened，复测附 previous_sha256。缺项、失败、干预或首测未通过均阻止签收。缺整份支持报告时对应结果记 NOT RUN。旧版豁免不得沿用。记录一致不等于已获发布授权。

### Windows 迁移基线

- 工作流在构建前分页查询 Wifabric/AISC 的已发布版本，将版本到官方安装器 SHA256 的映射写入候选清单并随清单摘要核验。只读取非草稿正式版和 Preview。无唯一对应安装器或无可信摘要时记录空值。下载地址固定为该仓库 `v<版本>` 发布下的 `AISC-Workbench-<版本>-setup.exe`。查询失败阻断，不能用报告自行声明的基线替代。
- [D-184](../../docs/plans/2.2.3-dev-plans/DECISION.md#L579) 要求每包检查异目录。内部、Preview、正式版都将真实降级留给独立配对。保留可核验的最小较高版本为 higher_version，无可用高版时该字段为 null。延期项 reject_downgrade 和迁移报告 status、first_status 保留 NOT RUN，not_run.reject_downgrade 分别写 `deferred to Preview` 或 `deferred to Preview without a verified higher release`。汇总时原样保留 not_run 对象和迁移分项。其余必验项全部通过且仅此项按阶段延后，迁移命令和候选 CI 才可通过。原始高版实测结果继续按原判据复算，旧式缺项不能重新解释为延期。
- 适用的前序 Preview 取同系列最近已发布的较低编号，正式版取同系列最新预览。previous_preview 字段写实际前序版本。无适用前序时写 NOT RUN，previous_reason 写 `no applicable published preview`。后续预览缺前序、前序摘要不可信、迁移未完成或转入手动卸载均阻断。baseline_sha256 记录两条固定基线及所选动态基线的摘要。
- 原 internal.542 等历史记录用各自归档的提交和原始清单回放，保留原判。旧九项报告不能用于当前门禁。未完成的同包或桌面检查仍须独立补验。

### Preview V04、V12 独立降级验证

已有两份可核验的发布记录且主开发选定配对后，从 Wifabric/AISC 的 [NSIS installer build](../../.github/workflows/nsis-installer.yml) 指定 develop。仅获执行授权后分派。两个版本不带 v，均为空会运行常规构建，只填一项会阻断。非默认分支的工作流参数可用以下命令传给已登记的工作流。

~~~powershell
gh workflow run nsis-installer.yml --repo Wifabric/AISC --ref develop -f lower=2.2.3-preview.1 -f higher=2.2.3-preview.2
~~~

配对任务只读官方发布目录，在一次性 Windows 运行器安装 higher，使用 lower 检查 /S、/P、/UPDATE 拒绝码 49 与交互取消前后的文件、注册表、PATH、工作区数据和外部项目。它只证明 lower 安装器的行为。禁止临时构建或改注册版本替代。缺少已发布安装器或摘要时记录 NOT RUN 和原因，下载、校验、安装、准备、检查失败均保留 FAIL 及失败步骤。配对任务不构建、不发布。

核对工作流提交、运行编号和轮次，下载 preview-pair-轮次 中的 preview-pair.json。分别对照官方发布页核对两包版本、来源及 SHA256，确认 reject_downgrade、first_status、status 均为 PASS，且工作流实际执行成功。保留每次运行结果和中英文桌面实测，另附到 V04、V12。最新 Preview 可作为 lower 或 higher，若作为 higher，lower 的摘要还须与构建时的发布清单一致。 若最新包用作 higher，仅验证它作为已安装基线的场景，不能把它的降级保护记为 PASS。工作流只认 run_attempt 为 1 的首测，重跑将另存实际 status，first_status 留空且不能通过。已知存在可核验的较高版本或适用前序时禁止 no-pair 裁定。

Preview 延期后，candidate.py --reports 会保留 BLOCKED，收尾由 status.py 核对。保持原包清单、七份报告和 not_run 原样。在 acceptance 块写入 pair_sha256（独立配对报告的 SHA256）和 downgrade_decision（专项裁定编号），将配对原件追加到 status.py 和 release-final.py 的 --reports 末尾。专项记录格式为 `decision|D-N|downgrade|最新Preview版本|主开发|最新安装器摘要:配对报告摘要|原话`，同节另用「」保留原话。若确无可用配对，仅经主开发另裁方可改用 `最新安装器摘要:no-pair`，不填 pair_sha256，只传七份报告。实际失败不得改报无配对。普通 accept 仍须独立签收。

内部候选的 Recovery 必须传入 -FreshReport 指向同包 Fresh 输出的 guest.json。缺少身份字段的历史记录须重新首装验证。执行前重新比对安装器、提交、运行轮次、清单、自有资源和程序摘要，不能用同版本的另一轮构建代替。

## Hyper-V 已安装候选的 P01 自动复验

仅用于已经通过同包 Fresh 的 Windows 内部候选。宿主需要 Windows PowerShell Direct、PowerShell 7、Git 和项目开发环境。来宾保持原 AiscQA 本地控制台、独立 desktop-linux、禁共享、已经核对的受限联网配置。无须关闭在场 Workbench。此入口只做正常路径，不能安装、卸载、断开引擎、操作用户终端或签收。

1. 先核对主开发授权。在 DECISION.md 登记新的单次决定，按本版 D-162 的字段顺序绑定主开发原话、版本及作用范围。作用范围依次用冒号分隔 P01、VM ID、来宾 BIOS UUID、安装验收目录名、原 scenario/first.json 摘要、candidate/candidate.json 摘要、安装版 aisc.exe 摘要、已审查的网络 ACL 摘要、候选提交、安装包摘要和镜像 ID。GUID 用小写 D 格式，摘要为小写 SHA256，镜像去掉 sha256 前缀。ACL 先核对宿主地址、直连网段和放行例外，再按 [宿主入口](vm/p01-hyperv.ps1) 中 Assert-ApprovedAcl 的字段、权重排序、UTF-8 与 LF 算摘要。不可把当前未审查的策略直接当成批准策略。
2. 从仓库根运行下列命令。先只核对宿主，READY 不代表已连接或执行。执行前独立核查本次授权，记录校验不认证授权人。供自动化调用时，参数 Credential 也可以接收本机授权保管程序提供的 PSCredential 对象。禁止传明文密码、提交凭据或复用其他场景授权。

~~~powershell
. ./scripts/agent-env.ps1
$target = @{ VMId=$clone.Id; GuestUUID=$bios; Version=$version; Decision=$decision }
& ./scripts/acceptance/vm/p01-hyperv.ps1 @target
# 仅在明确允许本轮执行后，使用全新的本地输出目录
& ./scripts/acceptance/vm/p01-hyperv.ps1 @target -Execute -OutputDir $unusedPath -Credential (Get-Credential -UserName AiscQA -Message P01)
~~~

3. 宿主传送固定程序、绑定信息和 Git HEAD 的校验依赖。来宾以已登录用户的普通权限运行单次任务。测试进程使用原安装版 CLI 和原镜像，临时容器断网、无挂载，退出后清理。相同裁定映射到同一来宾目录，拒绝重复执行。首测及失败目录保留在来宾 C:\AISC-QA 下。宿主保存 request.json、payload.zip、按字段筛选的 result.json 和 audit.txt。调度失败检查 host-failure.txt，未取得原件或清理异常均不能通过。
4. 同时核对宿主退出 0、报告 PASS、候选与原件摘要、并发计时、九个唯一响应和两组 0/7/130。自动输入管道与括号粘贴只覆盖协议和进程。Workbench 手测及人工签收继续独立记录。

## Hyper-V 安装版 P02 兼容检查

复用上节的宿主入口和校验字段，另行登记 p02 类型、P02 作用范围以及本次新授权的原话，见 [D-164](../../docs/plans/2.2.3-dev-plans/DECISION.md)。脚本默认 P01。指定 P02 时必须使用对应的决定编号和新输出目录，不共享来宾任务或报告。先确认本机原件、受限联网和来宾基本会话，再核对预检输出。只在获准单次执行后提供本机 PSCredential。

~~~powershell
. ./scripts/agent-env.ps1
$target = @{ Scenario='P02'; VMId=$clone.Id; GuestUUID=$bios; Version=$version; Decision=$decision }
& ./scripts/acceptance/vm/p01-hyperv.ps1 @target
# READY 仅说明宿主检查通过
& ./scripts/acceptance/vm/p01-hyperv.ps1 @target -Execute -OutputDir $unusedPath -Credential $credential
~~~

固定检查已完成 Fresh 的 0.3.2 内部候选。使用安装目录下的 aisc.exe 和单独的临时数据根，按顺序验证 version、未知命令和再次 version。要求协议 4、旧字段、九项能力与请求 ID 相符，错误为 AISC_ERR_USAGE，响应退出码 0、2、0，EOF 无多余响应且进程正常退出。报告只保存批准的身份和脱敏断言。仅核对 Fresh 记录中的镜像摘要，全程不调用 Docker。未覆盖 SSH、图形窗口、后续兼容端和 0.4.0。
