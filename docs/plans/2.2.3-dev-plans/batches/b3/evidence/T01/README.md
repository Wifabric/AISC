# T01 · 代理 P01 Windows 开发侧核验

2027-01-02，Windows 10 x64 19045、Python 3.12.7、Rust 1.100.1。[工单 #195](../../owners/wangyuncepu/tickets/T01.md) 从 e89ef061 独立开工，快进至 68dc6b46 后按 [D-216](../../../../DECISION.md#d-216--隔离开发用核心来源) 验证。代码、资源清单与记录同提交，提交号可用本文件首次入库的 Git 提交定位。

**开发副本的离线校验通过。分发仍阻断。** Workbench「设置 → 关于」手动检查走 Tauri 命令 check_host_proxy_resources，installed() 只读取当前程序同目录的 aisc-bundle/host-proxy。启动方 T03 调用同一检查，隔离联验可对独立 aisc-bundle 调用 verify_bundle。返回值含程序路径、资源目录、读回核对过的版本。界面通过仅表示资源正常，不代表宿主代理已启用。没有搜索系统 PATH、替换核心、下载补件或启动 Docker 的分支。

## 来源与许可

[官方 v1.19.36](https://github.com/MetaCubeX/mihomo/releases/tag/v1.19.36) 的 GitHub API 首次查询限流，改从[同一 Release 的文件列表](https://github.com/MetaCubeX/mihomo/releases/expanded_assets/v1.19.36)取得 ZIP 摘要。只下载指定 Windows amd64-v1 ZIP，比对一致后提取唯一的 exe。构建输入见 packaging/windows/host-proxy.json 和 container/downloads/geodata-20261030.sha256。

| 实物 | 实测 SHA256 |
|---|---|
| mihomo-windows-amd64-v1-v1.19.36.zip | a8d1ed596cf647bcc6075a4b277c75b5a11335e4c8d894efc3d663c412f99da1 |
| mihomo-windows-amd64-v1.exe，暂存为 mihomo.exe | 2f36ba5c4168001334f949a3017a6baed7a31dafe106a0d5ac3f492eb1cebcad |
| country.mmdb | 9a485c40b6fda868f3d3b981f928b8ab3d1e400fac1bf9cc8d27ebc08ae9bb0b |
| geoip.metadb | d49315d3fce861e014d6fda9aaca6d83a5b20e6f682f0bcee71a41afad047673 |
| geosite.dat | b4d3807aa45b4f5532ae236672f244a562452622483c0b489c63dd2aadaa821f |
| 本次开发暂存 manifest.json | dd2e6c20a722d85efa140ed68b05ae5799d5bf423253ed8d1b1c45b521cc1a21 |

- 核心采用 [GPLv3](https://github.com/MetaCubeX/mihomo/blob/v1.19.36/LICENSE)，交付前须核实许可和声明随附、对应源码及取得方式等第 4 至 6 条要求。未确认实际发行安排。
- 离线数据复用 [20261030 快照](https://github.com/MetaCubeX/meta-rules-dat/commit/10f120b9f0cd1bcae8b8ff88b3f999237b919702)，与仓内三个文件的登记摘要逐项相符。[上游说明](https://github.com/MetaCubeX/meta-rules-dat) 列出多个数据源。固定快照的三项分发许可均为 UNKNOWN，与 vendor/manifest.json 一致，须逐源补证。
- 仅 AISC 阶段不启用 Windows TUN、不接管系统网络，未引入额外 Windows 驱动或恢复程序。实测版本和配置检查只需上表资源。全局 TUN 与系统恢复辅助程序的具体依赖、摘要及许可待 B4 确认。
- 脚本只处理本地实物与新目录，拒绝正式 NSIS 暂存位置。候选构建 prepare、seal、verify 均拒绝包含 host-proxy 开发目录文件的清单。放开前需主开发确认版本与许可并重新接线同提交候选，未更改 config/versions.env 或发布版本。

## 复验与初次失败

1. 从仓库根加载 scripts/agent-env.ps1。执行 python scripts/stage-host-proxy.py <获准的本地ZIP> <全新独立暂存目录>。ZIP 和专供 T03 复用的 staging/aisc-bundle 保留在不入库的 .tools/b3-core/windows 下。构建阶段核对 ZIP、exe、Geo 三项，运行时按编入程序的清单再次校验并执行 -v。
2. AISC_TEST_MIHOMO_ZIP 指向同一实物后，在 workbench/src-tauri 执行 cargo test --lib host_proxy_resources -- --include-ignored。首次缺少接口导致编译失败，补齐后实物读回 Mihomo Meta v1.19.36 windows amd64 with go1.26.12。初版错误接受额外伴随文件，加入目录检查后复测拒绝。临时副本覆盖缺件、清单损坏、核心及 Geo 摘要不符、意外额外文件，返回不带原始内容和路径的修复提示。2 项通过。普通门禁只跑合成用例。
3. 单独将三个 Geo 文件复制到空临时目录。合成配置禁用 TUN、DNS 服务和 Geo 自动更新，使用 GEOSITE private、GEOIP CN 和 MATCH 拒绝规则。对经核验的核心执行 -d <临时目录> -t 返回 0，读取 private 133 条，目录仍只有原配置与三个数据文件。临时目录复核已移除。未观察到额外下载文件，未进行断网抓包或系统变更。
4. 设置页初测缺少检查按钮。补齐命令与中英文修复提示后，SettingsForm、tokens、layerContract 共 37 项通过，错误不展示原始路径，重试读回版本，未调用更新检查。PowerShell 的 npx 入口不可用，改由本地 Vitest 和 Git Bash 的 npx 复验。候选初测接受开发文件，修正拦截逻辑及一次路径转义错误后，python -m pytest -q tests/test_nsis_candidate.py 共 19 项通过。
5. 未安装 rustfmt，未增装工具。完整无 Docker 来宾启动、实际托管进程与健康反馈归 T03，Windows 安装版与主开发手测归 Preview V07，均 NOT RUN。未向安装包写入二进制，未注入运行时故障。代理 P01 保留许可、真实离线启动及 [T02](../../owners/wangyuncepu/tickets/T02.md) 的独立结果。
