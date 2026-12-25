# T12 · Hyper-V 离线克隆

2026-12-26，Windows 10 专业版 19045，分支 2.2.3-b1-hvhost，起点 31cb602f，工作树 a223-hvhost/AISC。此次只验证克隆入口。未运行安装包，未启停虚拟机。

## 操作边界

在专用第 2 代 AISC-QA-* 基线上安装 Windows 11、WSL2、Docker Desktop 和测试依赖。不要使用真实密钥。各场景分别准备关机检查点，保存前断开虚拟交换机，弹出安装介质，禁用磁盘共享。保证足够的固定启动内存和磁盘容量，目标父目录下同时容纳导出件及独立副本。基线保持关机。

在有 Hyper-V 管理权限和原生 Hyper-V 模块的 Windows PowerShell 7 中，用实际基线 ID 和检查点精确名称执行[宿主脚本](../../../../../../../scripts/acceptance/vm/clone-hyperv.ps1)。

```powershell
$id = (Get-VM -Name 'AISC-QA-Win11').Id
pwsh -File scripts/acceptance/vm/clone-hyperv.ps1 -BaselineId $id -Checkpoint Clean -Destination F:\AISC-QA\fresh-001 -WhatIf
```

确认目标是新目录、来源正确后才去掉 -WhatIf。按微软的[检查点导出](https://learn.microsoft.com/en-us/powershell/module/hyper-v/export-vmsnapshot)和[复制导入](https://learn.microsoft.com/en-us/powershell/module/hyper-v/import-vm)接口生成新 ID。克隆默认关机，禁用自动启动，读回嵌套虚拟化、静态内存、未联网和独立磁盘路径。失败时保留现场，不启动、不恢复、不删除任何虚拟机。

手动核对新 ID 和磁盘后，只通过 VMConnect 基本会话使用克隆，禁止增强会话、剪贴板共享、驱动器重定向和宿主粘贴。脚本不修改全局增强会话策略。先在来宾本机控制台独立核对 UUID、隔离剪贴板及本地 desktop-linux 引擎，再按本批流程预检及授权。不得用宿主 Docker 替代。每个用例使用新克隆。

## 复验

已加载本工作树 scripts/agent-env.ps1，源码来自本工作树 src/aisc。执行 `python -m pytest -q tests/test_clone_hyperv.py`。首测缺脚本，随后模拟的八类不合格输入未拦截、复制未实现、磁盘落在克隆外未拒绝，逐次修正。最终退出 0，14 项通过。测试调用真实 PowerShell 脚本，在临时目录模拟 Hyper-V 命令，禁止模块自动加载。覆盖预演不写入、关机和身份检查、重名快照、网络、介质、磁盘、目录占用、复制导入与设置读回。真实 Hyper-V 导入、来宾启动、Docker、显示和剪贴板验证均为 NOT RUN。
