# T12 · internal.536 卸载超时复核

分支 2.2.3-b1-ci1，从集成提交 55e8614e 开始。Windows 工作树、Python 来源和 Docker 服务端已核对。

## 首测

Actions 51799722184 的 internal.536 已通过 build、fresh、reject_overwrite、cancel_unchanged。在 confirm_uninstall 等待约 120 秒，报 NSIS did not complete at worker。这里的 worker 只表示已经向确认框发送 Yes，未证明子进程已创建。初次日志无法确定远端停留在哪个窗口，保留该失败结论。

## 本地复现与干预

- python -m pytest -q tests/test_nsis_dialogs.py 首测重现相同报错。父进程拒绝后，没有识别失败提示或输出窗口状态。
- 在独立临时目录以 Tauri 缓存的 makensis 编译无破坏性模拟程序。复用模板的已安装提示、HKLM 卸载键枚举、工作程序路径和版本检查、确认页三项选择。以系统现有 DWORD 模拟可读的注册标志，工作程序不执行删除，结果框模拟成功。未安装、卸载真实软件或修改用户注册。
- 仅取枚举结束项时，工作程序可运行。换成模板中的完整枚举，重现父进程停在无法核实卸载器，工作程序未启动。NSIS 的错误位会跨函数保留，读缺少 DisplayName 的条目可使后续成功读取标志也误入 legacy。只在读取 InteractiveUninstaller 前清除错误位后，相同枚举可进入工作程序。错误标志缺失、类型不符、路径或版本错误时的防护保留。
- 后续复现工作程序语言选择框、中文关闭(&L) 和成功消息框的唯一确定按钮 ID 2。仅允许已识别的选择和成功提示，异常窗口拒绝点击。模拟程序经中英文工作程序页面及双语言选择框复测。失败日志记录阶段、进程、返回码和最近窗口的白名单标题及按钮编号，不打印用户路径或任意控件文本。进程仍在运行时 returncode 为 None。

## 复测范围

python -m pytest -q tests/test_nsis_dialogs.py tests/test_installer_static.py tests/test_migration_acceptance.py tests/test_nsis_candidate.py tests/test_workflow_contract.py tests/test_preview_acceptance.py tests/packaging/test_release_notes.py 通过，150 passed，9 subtests passed。

真实候选及旧版本矩阵 NOT RUN。本次修改了安装器模板，不能复用 internal.536 替代同提交产物。需在新集成提交构建并在隔离运行器上重跑迁移，核对同版、2.1.19 和 2.2.2 的完整结果与 SHA256。未派发 Actions、推送或发布。

补充模拟采用两个历史标签的三项选择页，跳过静默模式逻辑，不执行删除，工作程序均到达结果框。完整枚举后的附加注册查询与路径检查仍可复现错误位残留，去掉 ClearErrors 报 manual_uninstall，恢复后通过。

范围门禁 e95468617fde 通过，283.77 秒。Python 2328 passed / 76 skipped / 292 subtests passed，Rust 441 passed / 5 ignored，Vitest 1107 passed，vue-tsc 与计划检查通过。门禁后仅补录本段及上一段。
