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

在另一轮独立的手测中加入 `--recovery`。仅在临时窗口给当前 Bash 视图的 xterm.write 注入异常，无产品开关。按 [b55 手测步骤](../../docs/plans/2.2.2-dev-plans/HANDTEST-supplement.md#b55) 逐条操作，需专用剪贴板。手测流程完整也只记 PENDING。测试脚本本身可用 `node --test scripts/acceptance/desktop/screen.test.mjs` 复核，需已安装的 Playwright Chromium。

仅在可信本机镜像上明确启用 socket 测试。用安装版 CLI 创建临时工作区，核对五轮挂载、ID、限制和持久标记。输出 checks 各列依次为策略、容器 ID 前缀、挂载、socket 检测退出码和 docker ps 退出码。故障注入仍由源码集成测试负责。

```powershell
python -B scripts/acceptance/lifecycle/run.py $install $exe --allow-test-socket > "$out/lifecycle.json"
```

## 升级和签收

NSIS 工作流在一次性 Windows runner 上验证首次安装、重复安装、历史 2.1.19、当前稳定版和同版本号最近一次已发布的较低编号预览。升级脚本会覆盖安装并卸载，仅限 CI。每次核验候选版实际安装目录。preview.1 没有上一版，后续编号找不到历史预览时中止。已验证的 2.1.19 无需重复安装。

在 previewN.md 的 acceptance 块登记首测、干预、自动化、桌面和手测结果。原始升级失败保留在 upgrade。全新安装指本机全流程。decision 取 PENDING、REJECTED 或 ACCEPTED，签收须有 decision_id 指向 decisions.md。计划首页只链接最新结果。下面的命令用本机报告复核汇总，未干预时用 first.json。

```powershell
python scripts/acceptance/status.py docs/plans/2.2.2-dev-plans --reports "$out/retest.json" "$out/dom/desktop.json" "$out/gl/desktop.json"
bash scripts/check-plan-consistency.sh
```

只有同一安装器与镜像的完整、可见双报告才可能汇总为桌面通过。单份可复核历史失败。命令成功代表记录一致。BLOCKED 仍表示验收受阻，PENDING 等待裁定，ACCEPTED 需要主开发明确签收。
