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
