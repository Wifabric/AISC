# T08 · 旧卸载器兼容

2026-12-25，Windows x64，分支 2.2.3-b1-t08，基点 0127c3df7b3c94bbf22f37650717a025e4d1228e。实现与本记录同提交。工作树检查、Python 源码位置与 Docker 服务端检查通过。

## 审核范围

- 对照 v2.1.19、v2.2.2 和本地 v2.2.2-preview.1、.2、.4、.5、.6、.7 的 NSIS 模板，均读取 /KEEPDOCKER 并以该标志跳过 Docker 清理。这些预览的 tauri.conf.json 均写 2.2.2。白名单仅按单文件入口的 2.1.19 与 2.2.2 匹配，传 /KEEPDOCKER，提醒取消数据及工具链清理。
- T04 双文件入口按 InteractiveUninstaller DWORD 1、版本及卸载 UI 文件识别。直接等待交互程序，让用户按 T05 默认保留或明确选择清理。两种形式均先检查注册、固定磁盘路径、目录祖先和文件重解析点、临时副本的产品名与文件版本。这是兼容性核验，不能证明二进制供应链真实性。
- 旧版本保留个人数据时可以留下产品设置键。核验卸载注册项必须不存在，并检查 Workbench、随包 CLI、卸载程序均无残留。用户取消、子进程失败、残留或无法核实均不写入新版，不提示继续安装。

## 验证

| 操作与预期 | 首测与干预 | 复测 |
|---|---|---|
| python -m pytest tests/test_installer_static.py -q，约束交互分派、残留核验和路径保护 | 旧模板无白名单及等待逻辑。分步新增的残留、路径和并发检查也先失败，再分别实现 | PASS，31 passed |
| 临时目录中编译无破坏性 NSIS 模拟程序。模拟注册输入及结果对话框，工作程序仅在临时目录记录参数 | 初测模拟程序等待交互超时。关闭该模拟进程，将模拟程序改为自行记录参数并退出。安装包的调用命令未加静默参数 | PASS，含中文和空格的路径可用。2.1.19、2.2.2 获得 /KEEPDOCKER，双文件 2.2.3 不强制清理选项。未知版本、产品名不符、文件版本不符均未启动。文件或注册残留阻止成功提示，两者均清除的模拟输入通过。共 8 例 |
| Tauri bundle --ci -b nsis --no-sign，验证模板渲染及 makensis 编译 | PASS，SHA256 3A74B924EBF059C0A08B9ACB05B319A3BAED2F32BF49EC84B0B9652698309DF3 | 增加并发保护、入口文件与注册标志检查后 PASS，SHA256 1289EAAD2534B1CC6557A18C26A070061BB1E35D1EA1E34E34FEAAFC42AB261A |

编译使用独立 target、现有 Workbench 二进制及旧 sidecar，仍为 2.2.2。产物仅作编译验证，未安装，不是候选，无 Actions 标识。

P08 真实 2.1.19、2.2.2、前序预览和未知卸载器的中英文桌面、取消与确认、故障及残留、保留项前后快照均 NOT RUN。未取得可供本次隔离验证的前序预览安装包，待批次统一候选与隔离桌面实测。未操作真实安装、个人数据或日常工作区。

范围门禁首测 FAIL（4719af2ef721，400.23 秒）。Python 2263 passed / 76 skipped，Rust 438 passed / 2 ignored，Vitest 1106 passed，vue-tsc 通过。计划检查发现 T08 证据目录为空。将草稿移入正式证据目录后重跑门禁。

范围门禁复测 PASS（9e9eead10646，299.49 秒，-Scoped -Base 2.2.3-wangyuncepu-integration）。Python 2263 passed / 76 skipped，Rust 438 passed / 2 ignored，Vitest 1106 passed，vue-tsc 和计划检查通过。
