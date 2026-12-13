# Windows 安装版验收

在仓库根目录用 PowerShell 7 运行。需要 Python 3.11+、项目测试依赖、Docker Desktop 的 Linux 容器模式和安装包旁的同名 .exe.sha256。桌面探针另需 Node 22 和 workbench 内的 npm ci。使用已安装版本构建的 super-claude:latest。每次使用新的输出目录。报告、截屏和原始日志仅留本地。

```powershell
$install = 'E:\AISC Workbench'
$version = '2.2.2-preview.5'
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

先退出 Workbench。桌面探针启动专用配置和临时工作区，使用中文 UI、1580×960 的 WebView2 DOM 渲染。记录启动选项和退出前原生窗口可见性。检查官方直连面板、Claude 和 Codex 标签、Bash 启动两种 CLI 的首屏及方向键反馈。屏幕截图仅供本机复核，报告仅取匹配到的欢迎文字、字符数及异常类型和位置。不会提交登录选项或真实提示词。隐藏运行仅供对照。生产默认 GPU 渲染和实际登录仍需单独手测。

```powershell
python -B scripts/acceptance/desktop/run.py $install $exe "$out/visible" --visible
python -B scripts/acceptance/desktop/run.py $install $exe "$out/hidden"
```

仅在可信本机镜像上明确启用 socket 测试。用安装版 CLI 创建临时工作区，核对五轮挂载、ID、限制和持久标记。输出 checks 各列依次为策略、容器 ID 前缀、挂载、socket 检测退出码和 docker ps 退出码。故障注入仍由源码集成测试负责。

```powershell
python -B scripts/acceptance/lifecycle/run.py $install $exe --allow-test-socket > "$out/lifecycle.json"
```

## 升级和签收

NSIS 工作流在一次性 Windows runner 上验证首次安装、重复安装、历史 2.1.19、当前稳定版和同版本号最近一次已发布的较低编号预览。升级脚本会覆盖安装并卸载，仅限 CI。每次核验候选版实际安装目录。preview.1 没有上一版，后续编号找不到历史预览时中止。已验证的 2.1.19 无需重复安装。

在 previewN.md 的 acceptance 块登记首测、干预、自动化、桌面和手测结果。原始升级失败保留在 upgrade。全新安装指本机全流程。decision 取 PENDING、REJECTED 或 ACCEPTED，签收须有 decision_id 指向 decisions.md。计划首页只链接最新结果。下面的命令用本机报告复核汇总，未干预时用 first.json。

```powershell
python scripts/acceptance/status.py docs/plans/2.2.2-dev-plans --reports "$out/retest.json" "$out/visible/desktop.json"
bash scripts/check-plan-consistency.sh
```

命令成功代表记录一致。BLOCKED 仍表示验收受阻，PENDING 等待裁定，ACCEPTED 需要主开发明确签收。
