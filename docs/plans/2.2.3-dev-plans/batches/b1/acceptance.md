# b1 内部候选验收记录

2026-12-25 至 2026-12-27 · GitHub 托管的隔离 Windows 运行器，均为手动无标签构建，发布任务跳过。以下运行均为 attempt 1。不同包分别记账。

| 构建 | 提交 | 首测结果 | 处理 |
|---|---|---|---|
| [2.2.2 构建验证](https://github.com/Wifabric/AISC/actions/runs/51795152379) | 0928cc03 | 下载复算通过 | 只验证 T10 构建路径 |
| [internal.535](https://github.com/Wifabric/AISC/actions/runs/51797693841) | 413c6555 | build 失败，runner already in use，其余 8 项未运行 | 构建探测和安装维护会写默认日志，55e8614e 隔离探测并修正维护行为 |
| [internal.536](https://github.com/Wifabric/AISC/actions/runs/51799722184) | 55e8614e | 前四项通过，confirm_uninstall 在 worker 超时，后四项未运行 | [最小复现](evidence/T12/ci1.md)发现注册表枚举后的错误标记残留会误入旧版分支。原远端日志不足以确认唯一原因。d181f5b4 修正状态、语言识别和诊断 |
| [internal.537](https://github.com/Wifabric/AISC/actions/runs/51803536345) | 77c20a60 | 9/9 首测通过，无人工干预 | 仅确认同包 CI 迁移路径 |
| [internal.538](https://github.com/Wifabric/AISC/actions/runs/51815232964) | fcc1a8a1 | CI 迁移 9/9 通过，来宾完整构建失败 | [原始记录](evidence/T12/lab.md)保留，U-97 整改后换包 |
| [internal.539](https://github.com/Wifabric/AISC/actions/runs/51953925398) | 4420b8b4 | CI 迁移 9/9 首测通过，无人工干预 | 本地复算一致，D-127 来宾预检通过，D-128 中文首装与构建成功，D-129 Fresh 13/14，native/claude FAIL |
| [internal.540](https://github.com/Wifabric/AISC/actions/runs/51989777232) | 7e4b4a4c | CI 迁移 9/9 首测通过，无人工干预 | D-139 本地复算一致，U-98 两份路由文件清单已核对，[D-140 来宾预检](evidence/T12/lab.md)通过，D-141 首装及启动成功，无缓存构建 59/71 FAIL，U-99，完整检查未执行 |
| [internal.541](https://github.com/Wifabric/AISC/actions/runs/52006932601) | 5ed28c57 | CI 迁移 9/9 首测通过，无人工干预 | D-143 本地复算一致，U-99 构建材料已核对，[D-144 来宾预检](evidence/T12/lab.md)通过，D-145 中文首装、启动和首次无缓存构建通过，[D-146 Fresh](evidence/T12/lab.md) 14/14 首测通过，无人工干预。D-147 可见桌面 DOM 和 WebGL 各 6/6 |
| [internal.542](https://github.com/Wifabric/AISC/actions/runs/52095072310) | 66e02ff0 | CI 迁移 9/9 首测通过，无人工干预 | D-150 本地复算一致，16 份异常报告全部拦截。[D-152 预检](evidence/T12/lab.md)通过，D-153 简体中文首装、启动及首次无缓存构建成功。D-154 Fresh 首测 14/14，[U-101](evidence/T12/u101.md) 同包可见 DOM、WebGL 各 6/6，待 Recovery 与人工验收 |

## 安装包 SHA256

- 构建验证 `52310c144853e7a69328437b5e0e9f61548501d8d6b2856c855a2ff5477a3f20`
- .535 `467a0830704286640f38b820854546942f27b07123591631ba6e828532118e3d`
- .536 `64ab69ff10ada59ccde3fb706101863995ac315dde08346a3a80819ffa0e09a6`
- .537 `aba2593b085b86203f088a051b83fb2c1ffd902e4bc3667a6893e20319bf495d`

## 同包边界

提交 `77c20a608c90c4981d27793744df96c4cdfbbe1d`，Workbench 2.2.3-internal.537，CLI 0.3.2。完成同版、2.1.19、2.2.2 三组基线。previous_preview 为 NOT RUN。

通过项为 build、fresh、reject_overwrite、cancel_unchanged、confirm_uninstall、separate_install、data_restore、file_conflict、rollback。CI 为 PASS。整套 automation、desktop、recovery、manual 仍为 NOT RUN，decision 为 PENDING。不能据此放行发布。详见[手测计划](../../HANDTEST.md)与[剩余事项](../../BLOCKED.md)。

2026-12-26 · [Batch 1 验收整改、双线复核及未验边界](remediation.md)。原始结果保留。

2026-12-26 · [internal.538 的独立 Hyper-V 实测与后续入口](evidence/T12/lab.md)。保留上方 .537 历史结果，分包核验。Batch 1 验收仍未完成。

## internal.538 · 本地证据复核

2026-12-26 20:37（UTC+8），集成分支 `d675542e`。非文档文件与 .538 源提交 `fcc1a8a1b32571a4b7ae0a191579d2a4f0d9b3af` 一致。对 [Actions 51815232964 第 1 次](https://github.com/Wifabric/AISC/actions/runs/51815232964/attempts/1) 已下载的原包及迁移报告复验，未重新构建安装包。安装包 SHA256 为 `7aacd245b2a0a72013c61f0e784f08d8b06c30e4d523a719528d8d4b4ff914ff`。

- `scripts/nsis-candidate.py verify` 指定完整提交、运行号、轮次和[独立清单摘要](evidence/T12/lab.md)后退出 0。用 `scripts/acceptance/candidate.py` 复算结果逐字段等于原 ci.json，CLI 0.3.2，三组基线为同版、2.1.19 和 2.2.2。CI 迁移 9/9 PASS，previous_preview 为 NOT RUN。
- 仅修改临时目录中的报告副本。换入 .537 摘要、删除 rollback、将轮次改成 2，三次均退出 1，分别报告身份不匹配、迁移项缺失、运行身份不匹配。宿主记录 `F:\AISC-QA\Evidence\b1-538-ci-replay-20261226203718.log`。
- 原 CI 汇总中 automation、desktop、recovery、manual 均为 NOT RUN，decision 为 PENDING。[P11 开发侧回放](evidence/T11/README.md)另行核对了 34 个命令行样本。样本不计入 .538 实机结果。

## internal.539 · D-125 同包核验

2026-12-26 21:56（UTC+8）。集成分支 `2.2.3-wangyuncepu-integration` 的干净提交 `4420b8b443ad7b1cc351d8303a534dab58225849` 在宿主完整门禁 `b04a10f46a1f` 通过。Python 2387 通过、76 跳过，Rust 442 通过、5 忽略，Vitest 1115 通过，类型、vendor 和文档检查通过。随后正常推送该分支并手动触发 [Actions 51953925398 第 1 次](https://github.com/Wifabric/AISC/actions/runs/51953925398/attempts/1)。Windows 作业 160631840409 成功，发布作业跳过。未合入 develop、未创建标签或发布。

| 对象 | SHA256 |
|---|---|
| 安装器 2.2.3-internal.539 x64 | `1757a29b5cc80610a30bb2eb0c89359eaca51caa21a0fbd7b2a57bb2644f108b` |
| candidate.json，独立取自 Windows 作业日志 | `a9762523e99603008f2f855a9ff341cf6636a61176908b882fbec087a457de34` |
| 安装包压缩文件 17915175968 | `d3bf301bf6cf0fdd3561af3e062b71fab49f88ea67668f348765a16859856700` |
| 迁移报告压缩文件 17914609784 | `3a5c7305818078f6a621f40349cedf6e219433c253cac7c7e212807161fdcb09` |

下载后核对两个压缩文件的大小与摘要。`scripts/nsis-candidate.py verify` 核对提交、运行、轮次、清单及安装器通过。清单共 633 个资源条目，含 CLI 0.3.2。614 项 container 摘要与 vendor 清单全部匹配，[Dockerfile 和新增脚本](evidence/T12/u97.md)分别与提交原始内容匹配。此项只核对随包清单，已安装文件须在来宾独立检查。

`scripts/acceptance/candidate.py` 复算与 ci.json 逐字段相同。覆盖同版、2.1.19、2.2.2。构建、首装、拒绝覆盖、取消后保持、确认卸载、分开安装、恢复数据、文件冲突和回滚均为 PASS。previous_preview、automation、desktop、recovery、manual 均为 NOT RUN，decision 为 PENDING。

宿主介质 `F:\AISC-QA\Media\51953925398-1`，报告及复算 `F:\AISC-QA\Evidence\51953925398-1-reports`。按 [D-127 预检记录](evidence/T12/lab.md)保留 .538 的保存状态，.539 在 fresh-002 通过 readiness 和 guest Preflight，Fresh 返回 AUTH_REQUIRED。按 [D-128 首装记录](evidence/T12/lab.md)在同一来宾安装并自动启动，CLI 0.3.2 随包，Serve 4，资源匹配。无缓存构建 1389.2 秒成功，复检 5/5。按 D-129 执行完整检查，首测 13/14，唯一失败为 native/claude。两项 Codex 故障回退通过。首测与授权偏差见[来宾记录](evidence/T12/lab.md)。D-130 在原镜像单独回放一次 native/claude，退出 0，未复现。[D-131 同镜像原并发诊断](evidence/T12/u98.md) 13/14，native/claude 重排子进程等待超过 30 秒。[D-132 分步对照](evidence/T12/u98.md)单跑 1/1、三线程 14/14 通过，两次均实际命中模拟失败并验证旧路由恢复，未复现超时。[D-133 首轮](evidence/T12/u98.md) 13/14，原重排通过，Claude 菜单选择断言失败，未追加第二轮。[D-134 菜单单跑](evidence/T12/u98.md) 1/1 通过，未复现 D-133，重排超时单独跟踪。[D-135 三线程](evidence/T12/u98.md) 13/14，重排与菜单通过，Claude 流式请求阶段等待放行超时且请求记录断言失败。[D-136 三线程](evidence/T12/u98.md) 14/14，模拟上游等待约 18.071 秒，两轮请求各一次且匹配。[D-137 静态审查](evidence/T12/u98.md)已核对同序同步和放行超时的影响，无新增实测。[D-138 本地整改](evidence/T12/u98.md)已合入 `8bd422c3`，合成测试保留了重复和写出失败的证据。仍需新候选验证真实派发和耗时。保留 Fresh 首测 FAIL，恢复和人工验收未完成。

## internal.540 · D-139 · U-98 整改候选

2026-12-27（UTC+8）按 [D-139](../../DECISION.md) 在 `2.2.3-wangyuncepu-integration` 核对干净提交 [7e4b4a4c9d43cf851ca32cf71f3a628fbbca1699](https://github.com/Wifabric/AISC/commit/7e4b4a4c9d43cf851ca32cf71f3a628fbbca1699)。Windows 全量门禁 `bcd535a7b1d4` 通过。Python 2444 项通过、76 项跳过，Rust 442 项通过、5 项忽略，Vitest 1115 项通过。类型检查、614 项依赖摘要及计划一致性检查通过，i18n 孤立键提示仍在。

集成分支由 `263f5071` 快进至 `7e4b4a4c`。02:27 手动触发 [nsis-installer.yml 第 540 次运行，第 1 次尝试](https://github.com/Wifabric/AISC/actions/runs/51989777232/attempts/1)。02:46 [Windows 作业](https://github.com/Wifabric/AISC/actions/runs/51989777232/job/160745085072)成功，发布作业跳过。未合入 develop、未打标签、未发布。远端 develop 前后均为 `6dc9282f`。

| 对象 | SHA256 |
|---|---|
| 安装器 2.2.3-internal.540 x64 | `8325035f11575daf9b179a8ed671106b062c98e4c84fd4c37278ac63388da373` |
| candidate.json，独立取自 Windows 作业日志 | `7671e1a8e40930ac71e91c8d791e03631441c722c62be607dd039532264b1f8a` |
| 安装包压缩文件 17928713719 | `0f7eaefa904bd21e57aaa8ad418f0e7c65185b95c59a9c72cdce99d572384cc2` |
| 迁移报告压缩文件 17928504175 | `6ead1fbb475fab230b407138d9c809d266eddaf2d06dbf3490d4e605252656ed` |

宿主介质 `F:\AISC-QA\Media\51989777232-1`，报告及复算 `F:\AISC-QA\Evidence\51989777232-1-reports`。核对两份压缩包的大小、SHA256 和成员名后，`scripts/nsis-candidate.py verify` 校验提交、运行、轮次、清单和安装器通过。CLI 0.3.2，清单 633 项，其中 614 项容器资源与同提交的 vendor 摘要全部匹配。与 .539 对照，容器资源清单仅 `container/aisc-cc-provider` 和 `container/lib/model_routes.py` 两项变化，均与本次提交原始字节的摘要一致。来宾已安装文件仍需核验。

`scripts/acceptance/candidate.py` 复算结果与 ci.json 逐字段一致。覆盖同版、2.1.19、2.2.2，无人工干预。构建、首装、拒绝覆盖、取消后保持、确认卸载、分开安装、恢复数据、文件冲突和回滚均为 PASS。仅用于旧版标签推送的冒烟与覆盖升级步骤按条件跳过。previous_preview、automation、desktop、recovery、manual 均为 NOT RUN，decision 为 PENDING。

[U-98](evidence/T12/u98.md) 仍开放。CI 迁移中的首装通过，D-139 构建时尚未执行来宾预检。后续 [D-140](evidence/T12/lab.md) 已保存 fresh-002 并在 fresh-003 验证 .540，readiness 为 READY，Preflight OK，Fresh 为 AUTH_REQUIRED。[D-141 来宾首装](evidence/T12/lab.md)及启动成功。首次无缓存构建 504.6 秒在第 59/71 步下载 zsh 源码失败，U-99 按 D-142 改用 apt。没有重试，Fresh 完整检查、故障注入和恢复均未执行。.539 Fresh 首测 13/14 FAIL 原样保留。

### D-142 · U-99 本地整改

[U-99](evidence/T12/u99.md) 已在本地集成分支改用 Debian apt 安装 zsh 和两项插件。D-142 时新候选构建与实机复测为 NOT RUN，.540 首次构建仍为 FAIL。cc-switch 版本差异按 [U-100](../../BLOCKED.md) 单独跟踪。

## internal.541 · D-143 · U-99 整改候选

2026-12-27（UTC+8）按 [D-143](../../DECISION.md) 在 `2.2.3-wangyuncepu-integration` 由 `7e4b4a4c` 快进至 `5ed28c57ae08e3c6049e7b1d65b4a9896d01cdb3`。本机 Windows 全量门禁 `7d61874a6446` 对该提交通过，Python 2458 项通过、76 项跳过，Rust 442 项通过、5 项忽略，Vitest 1115 项通过，类型、614 项依赖摘要及计划检查通过。保留编译、测试警告及已有 i18n 孤立键。

04:51 手动触发 [nsis-installer.yml 第 541 次运行，第 1 次尝试](https://github.com/Wifabric/AISC/actions/runs/52006932601/attempts/1)，05:10 [Windows 作业](https://github.com/Wifabric/AISC/actions/runs/52006932601/job/160799984283)成功。事件为 `workflow_dispatch`，核对分支与提交一致。发布作业和旧版标签路径的冒烟、覆盖升级及对应证据上传按条件跳过。未打标签、未发布，远端 develop 前后均为 `6dc9282f`。

| 同一轮产物 | SHA256 |
|---|---|
| 安装器 2.2.3-internal.541 x64 | `3fe6664bacdabf945b07c724f5b79095ff8f9db552bb5220866b34f42aea2af4` |
| candidate.json，独立取自 Windows 作业日志 | `ef150720dfd6bbae2892c4055a2d25f711212aef4c793f9958d127ce0a47cd37` |
| 安装包压缩文件 17935029643 | `f46ef68baea49cbe08886de7cf3e4b76f73db2ad22015e79235d8a3a10af1897` |
| 迁移报告压缩文件 17936335177 | `ba0066fabf0197f225888a54e5ce402a45f3757ea9fb3a1f8f3ec102c5650421` |

宿主介质 `F:\AISC-QA\Media\52006932601-1`，报告与复算 `F:\AISC-QA\Evidence\52006932601-1-reports`。核验两个压缩包的字节数、摘要和成员名后，`scripts/nsis-candidate.py verify` 校验提交、运行、轮次、清单和安装器通过。CLI 0.3.2，资源清单 633 项，614 项 vendor 摘要全部匹配。与 .540 对照，仅 `aisc.exe`、`config/versions.env`、`container/Dockerfile`、`container/lib/build-apt.sh`、`vendor/checksums.txt` 五项摘要变化。前三份配置及构建文本与 Git 原始字节相符，校验表与 Windows 检出一致，归一化换行后与 Git 内容相符。cc-switch 清单未变，U-100 单独跟踪。

首次额外对照误将 `aisc-bundle/manifest.json` 列为应变化项，检查中止。`packaging/artifact.py` 仅向该文件写入格式和兼容 CLI 版本。按同提交的 `_write_manifest` 重建后，与 .540、.541 的记录均相符。改为核对实际五项变化后重新执行校验通过，候选和 CI 报告均未修改。

`scripts/acceptance/candidate.py` 本地复算与 ci.json 逐字段一致。基线为同版、2.1.19 和 2.2.2。构建、首装、拒绝覆盖、取消后保持、确认卸载、分开安装、数据恢复、文件冲突和回滚 9/9 首测通过，无人工干预。previous_preview、automation、desktop、recovery、manual 均为 NOT RUN，decision 为 PENDING。

[D-144](evidence/T12/lab.md) 在 fresh-004 取得 `Readiness=READY` 和 `Preflight OK 2.2.3-internal.541`，`Fresh=AUTH_REQUIRED`。[D-145](evidence/T12/lab.md) 简体中文首装至 `C:\AISC Workbench` 并成功启动，首次无缓存构建 794.6 秒完成，镜像短 ID `1b727986e3fa`。[D-146 Fresh](evidence/T12/lab.md) 原三线程全套首测 14/14 PASS，未干预，无缺测。来宾状态 PENDING，未签收。[U-98](evidence/T12/u98.md) 的 Claude、Codex 原生回放均通过，第 42、43 轮各唯一完成，原阈值未变。[U-99](evidence/T12/u99.md) 成品镜像确认 Debian zsh 5.9-4+b15 和两项插件加载。安装版终端显示 5.9，历史建议和语法高亮通过。T1 标签持续显示「启动中」另见 [U-101 组件对照](evidence/T12/u101.md)。.539 Fresh 首测 13/14 FAIL 和 .540 构建 FAIL 均保留。Batch 1 停在阶段 2 验收门。

### D-147 · 可见桌面、恢复与双语入口

[来宾记录](evidence/T12/lab.md)两种渲染器均为实测匹配。普通桌面各 6/6 PASS。两组 Recovery 原件各 6/6 PENDING，故障命中 1/2/2，剪贴板、滚动和关闭检查通过。同包汇总 CI、full、desktop、recovery 均 PASS，manual 为 NOT RUN，evidence 为 BLOCKED，未代签。独立的中文、英文官方刷新入口首测均为 FAIL，临时数据根被拒绝，刷新行为共八项未执行，见 [U-102](../../BLOCKED.md)。双语应用检查与中英文安装向导分开验收。剩余项目见[手测对账](../../HANDTEST.md)。

### D-148 · U-102 工具与 U-10 结果分列

[双线审查](remediation.md)后本地集成 `3b5dd3fa` 全量门禁 PASS。复核 D-147 两组普通桌面和两组恢复共 36 张截图，未见整屏空白。WebGL 两组均再现 [U-101](evidence/T12/u101.md) 标签未及时更新。

[.541 双语复测](evidence/T12/lab.md) 已解除 U-102 目录识别阻塞。中英文各 3/4，均 FAIL。两次失败均为 Claude 默认官方项确认后模拟标记未清除，复现 U-10，按 D-11 留给第二批 04。显式 Claude 官方项与 Codex 两种入口均通过。不覆盖 D-147 首测，不改变人工缺测、未签收和本批阻塞状态。

### D-149 · U-101 本地整改

[原探针对照](evidence/T12/u101.md)从 2/3 到 3/3，五项新增组件测试通过，[审查](remediation.md)后本地集成 `366191c1`。保留 .541 的标签异常和双语 FAIL。D-150 仅授权门禁通过后构建无标签内部候选。新包须从同包迁移核验开始，另验真实终端交互和标签，人工报告仍缺。

## D-150 · internal.542 构建与补验

2026-12-27（UTC+8）· 本地集成 `366191c1` 后，仅补录审查、测试入口和裁定。[待推提交](https://github.com/Wifabric/AISC/commit/66e02ff0a243dd76bd2087adae189ffb73f33bac) `66e02ff0a243dd76bd2087adae189ffb73f33bac` 的全量门禁 `b90edddccbf8` 在 18:29 通过。Python 2460 项通过、76 项跳过，Rust 442 项通过、5 项忽略，Vitest 117 个文件 1120 项通过。类型、依赖及计划一致性通过。保留编译和测试警告、i18n 孤立键。按 [D-150](../../DECISION.md) 快进推送集成分支 `5ed28c57..66e02ff0`。推送前后 develop 保持 `6dc9282f`。[手动构建第 542 次、第 1 次尝试](https://github.com/Wifabric/AISC/actions/runs/52095072310/attempts/1) 已核对提交和分支。没有创建标签或发布。

### 开发侧补验

以下均基于本次源码，日志存放在本机 `.tools/gates/b90edddccbf8/`。不计入新安装版的人工验收。

- P01 · 使用既有 T01 临时镜像 `ef2baa4dbfbf`，每个探针独立容器，断网、无挂载、移除全部 capabilities，临时数据根与空工作区。中文加 1 至 40000 和 END=42 的两轮输出各 229736 字节，独立 CLI 退出 0、7，stderr 为空。向 sleep 发送 Ctrl+C 字节，返回 130。通过 serve 协议打开 PTY 两次均捕获 130，随后输出到 2000 和 END=42，退出码分别为 0、7。无新增容器残留。见 cli150-p01、ctrlProbe150-p01、ptySmoke150-p01 的 log。未做引擎断连和物理按键。
- P02 · [OpenSSH 回环](../../../../../scripts/acceptance/peer_probe.py) 1/1，临时 Paramiko 5.1.0 对端只移除 session 能力，版本可查，会话命令在派发前拦截。保留断开时的 10054 提示，见 peer150.log。未使用外部 SSH 主机。
- P02、P03、P07 · [既有 Rust 对照](evidence/review/README.md) 首跑 11/13。调用时 PowerShell 将 PATH 中三个同名程序的路径拼为一项，显式和已保存 CLI 两例均返回 WB_ERR_CLI_NOT_FOUND。限定本树单一开发启动器，在独立 HOME、APPDATA 和数据根复测 13/13，覆盖实际 serve、资源匹配、选择持久化、协议能力及数据恢复。见 cli150.log 和 cli150b.log。CLI 仍为 0.3.2。
- 输入与退出、构建身份、迁移与报告、来宾预检、克隆隔离和双语临时设置八个 pytest 文件共 176/176，见 matrix150.log。未执行卸载、安装或来宾故障。

### .542 · Actions 首测

[Windows 作业](https://github.com/Wifabric/AISC/actions/runs/52095072310/job/161082683056) 于 18:52 成功。事件为 `workflow_dispatch`，发布作业跳过，旧版标签路径的冒烟、覆盖升级及证据上传未执行。核对迁移基线为 2.2.3-internal.542、2.1.19、2.2.2。构建、首装、拒绝覆盖、取消不变、确认卸载、另行安装、数据恢复、文件冲突、回滚均首次 PASS，无干预。前序预览 NOT RUN。CLI 0.3.2。full、desktop、recovery、manual 均未执行，decision 为 PENDING。

| 同一轮记录 | SHA256 |
|---|---|
| 安装器，来自 ci.json | `3a748638976766b60dd56c7d71167b02f2c49e8de947e5a7ee3c176b7c8a5a94` |
| candidate.json，来自独立作业日志 | `a9f76074fc492bbfa49d00cfff281812830bc262c4695945040deba0835058de` |
| 安装器压缩包 17971151871 | `9d773033360282e7787e1fb63119178e7f47b6a02b1bf2940689411738fdede7` |
| 迁移报告压缩包 17970928076 | `f16577a933b31947c1f368cd2fd7e6477e6e751b2dd61347e0952d51361de483` |
| migration.json | `e49c7d07e9f0c24587e077513f2b9ca25d8de72926dbb05c817ffe043b60037c` |

按 [D-151](../../DECISION.md) 保留运行中的 fresh-004 与原 .541。未准备新克隆或操作旧来宾。

### .542 · 同包复算与拒绝对照

19:01 核验。介质 `F:\AISC-QA\Media\52095072310-1`，报告 `F:\AISC-QA\Evidence\52095072310-1-reports`。本地 gh 不支持 api --output，改用二进制重定向。两份压缩包均核对长度、SHA256 和成员名。安装器及清单摘要与上表一致。[候选验证](../../../../../scripts/nsis-candidate.py) 核实提交、运行及轮次，清单 633 项，与 .541 相比仅 aisc.exe 摘要变化，614 项依赖均匹配。该清单不覆盖已编译的界面行为。用 [candidate.py](../../../../../scripts/acceptance/candidate.py) 复算迁移与 ci.json 一致。

P10、P11、P12 的开发侧对照使用隔离临时目录的报告副本。原始迁移报告 1/1 PASS。换入 .541、逐一去掉九项中的一项、将回滚改为 FAIL 或 NOT RUN、标为干预复测、改轮次、改提交、改安装包摘要共 16/16 均拒绝。失败与未测返回 BLOCKED，其余报身份、步骤或首测记录不符。前后复算 .541 和 .542 的原始迁移文件、.542 安装包及清单，摘要不变。另存 `F:\AISC-QA\Evidence\52095072310-1-p11-contrast.json`，不用于人工签收。19:01:40 核实 fresh-004 仍 Running、Default Switch 已连接、55 条限制和一条 IPv4，尚无 fresh-005。

### D-152 · .542 预检

[独立 fresh-005 来宾](evidence/T12/lab.md) 已通过只读预检。基本会话，受限联网，独立引擎空闲，无镜像。Fresh=AUTH_REQUIRED。D-152 到此结束。尚缺首装、首次镜像构建、完整 Fresh、可见桌面及恢复、U-101 双渲染核对、P01 至 P12 剩余实机与人工结果，继续阻塞签收。

### D-153 · .542 简体中文首装和首次镜像构建

[来宾界面及交叉核验](evidence/T12/lab.md) · fresh-005 按简体中文首装到 `C:\AISC Workbench` 并成功启动，随包 CLI 0.3.2、Serve 4、资源匹配。首次无缓存构建 863.7 秒完成，Docker Desktop 核对 `super-claude:latest` 短 ID `e79902e02dfe`，3.82 GB。保留 Debian 403、pip 解析重试和 U-100 回退提示。维持受限联网，未重建。未做 `-Full`、故障注入或 U-101 双渲染实机复验，首装脚本保留。验收门仍阻塞。

### D-154 · .542 Fresh 和 U-101

[原始记录](evidence/T12/lab.md) · fresh-005，保持受限联网，关闭 Workbench 并通过空闲复核。full 首测 14/14 PASS，无干预。锁占用、复制超时及两条原生回放均通过，故障仅限断网、只读挂载材料的一次性容器。首份桌面介质在报告导入时缺 plan-phase.py，补齐候选依赖后另存结果，未重跑 full。

[U-101 实机复验](evidence/T12/u101.md) · 依次执行可见 DOM、WebGL，各 6/6 PASS，实际渲染器匹配，WebView 错误均为 0。两组 T1 在创建 T2 前已清除启动文字并接受输入。未运行隐藏窗口。候选汇总的 CI、Fresh、自动化及桌面均通过，Recovery、人工报告 NOT RUN，整体 BLOCKED。保留 .538 至 .541 历史失败。待同包补齐剩余矩阵并签收，未推进阶段。

### D-155 · .542 证据复核与人工入口

2026-12-27 20:35–20:40（UTC+8）· Windows，Python 3.12.7。集成分支 `df654013541f8ef266fc1edb0f46e35c07d9a829`，测试前工作树干净。加载 `. ./scripts/agent-env.ps1` 后 `python -B -c "import aisc; print(aisc.__file__)"` 指向本仓 `src/aisc/__init__.py`。与候选 `66e02ff0a243dd76bd2087adae189ffb73f33bac` 比较，文档外无差异。本轮只读核对宿主制品和临时样本，来宾结果引用 D-153、D-154，未操作来宾。

- P10 · 运行 `52095072310-1`，宿主候选目录 `F:\AISC-QA\Setup\fresh005-install542\candidate`。用 [nsis-candidate.py](../../../../../scripts/nsis-candidate.py) 的 verify 指定提交、run-id、run-attempt 和清单摘要 `a9f76074fc492bbfa49d00cfff281812830bc262c4695945040deba0835058de`，退出 0。安装包 SHA256 `3a748638976766b60dd56c7d71167b02f2c49e8de947e5a7ee3c176b7c8a5a94`。与既有构建记录相符，未触发新构建。
- P11 · [candidate.py](../../../../../scripts/acceptance/candidate.py) 读取同目录安装包及宿主 `F:\AISC-QA\Evidence\52095072310-1-reports\migration.json`，迁移 9/9 PASS，退出 0。迁移原件 SHA256 `e49c7d07e9f0c24587e077513f2b9ca25d8de72926dbb05c817ffe043b60037c`。本次仅给 CI 报告，缺省的 automation 和 desktop 不覆盖来宾合并结果。
- 回归 · `python -B -m pytest -q tests/test_nsis_candidate.py tests/test_workflow_contract.py tests/test_migration_acceptance.py tests/test_preview_acceptance.py tests/packaging/test_release_notes.py` 142 passed，退出 0。单独复跑其中两组报告测试 112 passed，退出 0，数量不累加。
- [P11 主开发入口](../../HANDTEST.md) · 宿主本地 `F:\AISC-QA\Evidence\P11-542.ps1`，SHA256 `e23520cee4af0cf5806baa400797660baf02fe69a1cd6335480141f3e43296b7`。开发侧另加 `-DevVerify` 实跑，退出 0。同目录 `P11-542-dev-20261227-203918-140.log` 留证。脚本依赖同机原回放脚本、两个迁移原件、候选和拒绝对照，核对源码与摘要后执行。未写入产品或正式报告。
- 旧版归档索引保持原判，合成旧版五份报告 PENDING，新版仅有旧覆盖证据 BLOCKED。[34 组临时报告](evidence/T11/entry-replay.txt) 经实际 status.py 入口逐行匹配。另经 candidate.py 验证原报告通过、异常副本 16/16 拒绝，退出码和结果与 `52095072310-1-p11-contrast.json` 一致。前后四份输入摘要相同。
- P12 · [同包原件位置](evidence/T12/lab.md)为来宾 `C:\AISC-QA\install542-20261227194946\scenario\first.json` 及 `C:\AISC-QA\d154b-542` 下的可见双桌面报告和 merged.json。Recovery、manual 仍 NOT RUN，evidence BLOCKED。主开发确认 P11 尚未手测，未代填 maintainer 或签收。按[逐项缺口](../../HANDTEST.md)补验后再复算。

### D-156 · P11 PASS

2026-12-27 · [P11 回放记录](evidence/T11/README.md)与[逐行输出](evidence/T11/review-542.txt)。Codex 代启动，主开发 wangyuncepu 核对后[明确确认](../../DECISION.md)。归档索引及新旧样本符合预期，34 组汇总回放和 17 组候选对照均匹配。仅更新 P11。P01–P09 尚未完成，P12 的 Recovery、manual 仍 NOT RUN，evidence BLOCKED。

### D-157 · .542 Recovery PASS

[来宾实测及两份报告摘要](evidence/T12/lab.md) · fresh-005 原安装版，沿用 D-154 的 Fresh 首测和 D-154B 两份可见桌面结果，未重建、未重跑原用例。20:59:36 生成 `C:\AISC-QA\d157-542\summary.txt`。DOM、WebGL 各 6/6，实际渲染器匹配，错误均为 0，写入故障命中均为 1/2/2，五个采样点和专用剪贴板均通过。单份报告按原判据保留 PENDING，合并 recovery=PASS。另一个启动窗口在解压阶段因已有目录停止，未执行第二轮。原窗口末尾红字被遮挡。对照脚本和 D-153 记录，收尾步骤会重复创建已有交互目录，保留原目录及现场。

同包 CI、Fresh、自动化、桌面与恢复均通过，manual=NOT RUN，evidence=BLOCKED。P11 人工确认只覆盖汇总规则。P01–P09、ImageRetry、LowSpace 等剩余矩阵和独立签收仍依[手测表](../../HANDTEST.md)跟踪。

### D-157 · U-99 终端交互 PASS

fresh-005 原 .542 的[安装版 T1 复验](evidence/T12/u99.md)通过。主开发输入，基本控制台核对 zsh 5.9、命令着色及灰色历史建议。未执行第二行，未重跑 Recovery。P12 的整包人工报告仍为 NOT RUN，批次待验。

### D-158 · P01 安装版正常路径

[原 .542 首轮及复验记录](evidence/T01/README.md) · fresh-005 使用原安装包、镜像和基本控制台。首轮观察到四个请求的时序与退出码，临时容器遗漏用量查询要求的作用域变量，未完成断言和 EOF 核对。保留原件。分别核验独立 CLI、serve PTY 与 Workbench，主开发手测及引擎断开仍单列。未签收 P01。

[D-159](../../DECISION.md) 自动核验完成。首轮 A 退出 1，复验 B 临时任务首次启动因 SESSIONNAME 为空退出 91，改用实际控制台身份核对后退出 0。[原 .542 的 B 轮日志](evidence/T01/p01-542-b.txt)核实并发时序、唯一响应、中文、键入和括号粘贴均通过，独立 CLI 和 serve 各三组实际退出 0、7、130。原 Fresh 和容器集合未变，已清理临时任务。未断开引擎。

[D-160 手测记录](evidence/T01/README.md)主开发确认两次输出均为 542，原工作台日志确认 process_exit 7，T1 保留。U-103 记录 Ctrl+V 曾输入字母 v，原因待核。按主开发决定暂停其余手测，P01 整项待验，批次仍停在 acceptance。

[D-161 / D-162](evidence/T12/u104.md) 完成 Hyper-V 自动调度与原 .542 P01 单次实测。9 个请求各响应一次，6 组 PTY 与收尾通过。保留 D-160 手测暂停及 U-103，未断开引擎。P01 和 Batch 1 均未签收。

[D-163 / D-164](evidence/T02/README.md) · 2026-12-27 在 fresh-005 对原 .542 执行一次 P02。安装版 CLI 0.3.2、协议 4、九项能力、旧字段与三帧响应通过。8 组离线异常均拦截。原件及网络保留，未启动其他验收。P02 尚缺 0.4.0、终端组合、跨机与人工记录，P03 前置未满足。手测保持暂停，断开引擎另裁。

### 2026-12-28 · D-166 · P01 正常路径 PASS

主开发采纳 [T01](owners/wangyuncepu/tickets/T01.md) 的 [.542 开发侧证据](evidence/T12/u104.md)，按[裁定](../../DECISION.md)将双引擎与 Linux 对照转第 2 批，主开发交互复验转 Preview。保留历史失败和 U-103。未执行新测试，未代填人工报告。[U-107](acceptance-scope.md#引擎异常断开的归属) 活动会话异常断连仍为 NOT RUN，未裁前 P01 整项阻塞，Batch 1 尚未签收。

### 2026-12-28 · D-167 · U-107 留在 Batch 1

[主开发裁定](../../DECISION.md)选 A。[P01 异常断连](acceptance-scope.md#引擎异常断开的归属)仅补一次隔离环境开发侧安装版实测，故障注入另行授权。NOT RUN，P01 整项仍阻塞。D-166 正常路径结论不变。未操作来宾，未重跑测试。[P02 边界](acceptance-scope.md#p02-能力协商与版本配对)仍在讨论，P03 前置未满足。

### 2026-12-28 · D-168 · P02 分项证据采纳

[已裁边界](acceptance-scope.md#p02-能力协商与版本配对) · 按实际覆盖采纳 [T02](evidence/T02/README.md) 的源码、合成协议、OpenSSH 回环及 D-164 安装版 CLI 实测。安装版 Workbench 连接旧端、后续兼容测试端、协议不符端、独立外部 SSH 均 NOT RUN。P02 仍阻塞 P03 实测。两组 0.4.0 配对转第 5 批任务 12，主开发手测转 Preview V05。未执行新测试，未签收整项。

### 2026-12-28 · D-169 · P03 分项证据采纳

[主开发已裁](acceptance-scope.md#p03-cli-来源与资源校验)。源码及 .542 默认随包、资源基线按实际范围采纳。四组安装版验证待 P02 通过，同条件复用 P02 和 P05 原始记录，分别判定。P03 故障注入未授权，未执行实测或签收。[P04 边界](acceptance-scope.md#p04-安装保护与双语矩阵)待裁。

### 2026-12-28 · D-170 · P04 六组双语核心验证

[已裁矩阵](acceptance-scope.md#p04-安装保护与双语矩阵)保留六组核心验证，其他交互按语言分别覆盖，同条件复用。D-153 原 .542 中文首装及 D-150 的 9/9 仅计已覆盖场景。英文首装、六组双语核心验证均 NOT RUN，P04 未签收。[U-108](acceptance-scope.md#u-108-整改归属) 自动化整改归属待裁。故障注入未授权，未执行新的产品测试。

### 2026-12-28 · D-171 · U-108 归 Batch 1，暂不实施

[两项 Windows Actions 自动化](acceptance-scope.md#u-108-整改归属)均为本批必验。低版禁止直接降级 NOT RUN，已有安装时指定异目录不得绕过检测 NOT RUN。未修改 CI、工具或产品，未启动验收。保留 .542 迁移原判及 P11 已确认的历史回放。缺项阻塞结批。[P05 边界](acceptance-scope.md#p05-卸载保留与四种组合)待裁。

### 2026-12-28 · D-172 · P05 采用四组交叉语言实测

[已裁范围](acceptance-scope.md#p05-卸载保留与四种组合)固定关闭 Docker 清理，四组各验一次，中英文分别确认和取消，按相同条件共用证据。P04 未通过，四组均 NOT RUN。未操作来宾或执行卸载。[P06](acceptance-scope.md#p06-docker-资源清理与故障)仍在讨论，U-108 暂不实施。

### 2026-12-28 · D-173 · P06 八组及两项实机故障

[已裁范围](acceptance-scope.md#p06-docker-资源清理与故障)复用 P05 符合条件的四组，新增四组，双语分别确认和取消。P05 前置未完成，八组完整安装版结果 NOT RUN。引擎不可用和部分清理失败各一次，未授权、未执行。[P07](acceptance-scope.md#p07-重装与数据恢复)仍在讨论。

### 2026-12-28 · D-174 · P07 重装与恢复

[已裁范围](acceptance-scope.md#p07-重装与数据恢复)包含两条完整重装、首次启动前独立快照分支及一次迁移失败回滚。T07 负责迁移，同一结果可按条件供 P09 引用。P04 前置未完成，安装版 NOT RUN，故障注入未授权。[P08 与 U-109](acceptance-scope.md#p08-历史基线与旧卸载器)仍在讨论。

### 2026-12-28 · D-175 · P08 历史基线和前序适用条件

[已裁范围](acceptance-scope.md#p08-历史基线与旧卸载器)保留 2.1.19、2.2.2 两条交叉语言路径、未知入口、旧卸载失败、文件残留和注册残留。P04 前置未满足，实机 NOT RUN，故障未授权。当前 internal 无适用前序 Preview，记 NOT RUN，不单独阻塞。后续存在适用基线时缺证阻塞。[U-109](acceptance-scope.md#u-109-整改归属) 后续见 D-176。

### 2026-12-28 · D-176 · U-109 归 Batch 1，暂不实施

[兼容性核验及自动化门禁](acceptance-scope.md#u-109-整改归属)均须本批完成，当前 NOT RUN。T08 核对跨预览及转正式版的兼容性，T11、T12 协同 T10 补齐适用性判定与自动阻断。已有 .542 迁移 9/9 与 P11 原判保留，不抵新增检查。真实前序包按 D-175 验收。[P09 边界](acceptance-scope.md#p09-安装失败与回滚)后续见 D-177，未授权故障注入。

### 2026-12-28 · D-177 至 D-180 · P09–P12 边界已定

- [P09](acceptance-scope.md#p09-安装失败与回滚) 选 A。保留 .542 的冲突与占用结果。补验九组，其中 ImageRetry、LowSpace 与 P12 共证。待 P04 和隔离授权，新增场景 NOT RUN。
- [P10](acceptance-scope.md#p10-至-p12-构建报告与同包验收) 采纳已有异常模拟、构建下载及跳过发布记录。开发侧本次只读核对上文[原候选与摘要](#L130)。本地 nsis-candidate.py verify 通过，绑定运行 52095072310 第 1 次和提交 66e02ff0，清单含 633 项，安装包、清单、迁移报告 SHA256 均匹配。candidate.py 重算九项均 PASS，与原 ci.json 一致。九项是检查名，未重新执行构建、逐文件安装验收或主开发核对。
- P11 沿用 D-156，U-108、U-109 当时未实施，新增门禁另验。P12 [同包检查](acceptance-scope.md#本批剩余清单)仍缺前置、两项隔离场景及真实人工报告。CI 原件的 PENDING 与后续分项结果分开保存。本批 BLOCKED，未签收。

### 2026-12-28 · D-181、D-182 · U-108、U-109 本地整改

[源码、双线审查及门禁](remediation.md#u-108-与-u-109-迁移验收整改) · 5480cdee。U-108 两项保护和 U-109 条件迁移门禁已接入，验证了本地回放和异常阻断。真实 Windows Actions 仍 NOT RUN，不使用旧 .542 代替。高版仅取已有、摘要可核验的官方发布包，缺少时阻塞。U-110 两项隔离分派 FAIL 按裁定保留，不改产品。整批仍 BLOCKED，未授权远端或实机操作。

### 2026-12-28 · U-108 与 U-109 构建前基线核查

15:04（UTC+8）· 按主开发「1+2」读取 GitHub 发布、工作流和产物元数据。集成分支本地 820a5751，远端 66e02ff0，分别领先和落后 35、0 个提交。产品目录、安装模板和版本事实源无变化。新门禁尚未推送，直接派发现有远端分支无法验证新代码。

- 本机 gh 未登录，首次大页读取失败。改用 GitHub 连接器读取[发布列表第 1 页](https://api.github.com/repos/Wifabric/AISC/releases?per_page=10&page=1)和[第 2 页](https://api.github.com/repos/Wifabric/AISC/releases?per_page=10&page=2)，分别 10、7 条。保留 tag_name、draft、安装包名称和摘要，传给工作树的 [catalog 和 select](../../../../../scripts/acceptance/release_baselines.py)。全 17 条可见发布记录均为正式版，10 条匹配标准安装包名称且有摘要，3 条名称不同，4 条无对应安装器。按脚本排序序列化的目录 SHA256 为 `1c70dfe1f0b28b710a5f142334ca2da4e140f36ca7229f574338eb86f82b48df`。未在本机验证 gh 登录路径。
- [2.1.19](https://github.com/Wifabric/AISC/releases/tag/v2.1.19) 和 [2.2.2](https://github.com/Wifabric/AISC/releases/tag/v2.2.2) 的官方安装器资产 SHA256 均与脚本固定值相符，未重新下载或执行。最高发布版为 2.2.2，[v2.2.3 标签前缀](https://api.github.com/repos/Wifabric/AISC/git/matching-refs/tags/v2.2.3)无匹配。
- [最新 NSIS 运行](https://github.com/Wifabric/AISC/actions/runs/52095072310) 为手动 internal.542 第 1 次。安装器及迁移归档 17971151871、17970928076 均未过期，远端归档摘要与[首次记录](#L134)一致。使用本机原件再次执行 nsis-candidate.py verify，核对同一提交、运行、轮次、清单及安装器通过，迁移报告摘要未变。未将归档摘要当作 EXE 摘要。
- 真实发布目录回放结果为 internal.542、假设的 internal.543、preview.1 和正式 2.2.3 均无适用前序及更高版本。按目前目录模拟 preview.2 则明确报缺前序。实际以构建时重新获取的目录为准。前序不适用遵循 D-175，高版本缺失按 D-181 使 reject_downgrade 保持 NOT RUN，CI 阻断。即便生成归档也不能作为通过候选。发布任务依赖 NSIS 成功，发布目标本身也不能作为自己的更高版本。上述为本地判定，无实际新构建、发布或虚拟机操作。

[D-183](../../DECISION.md#L571) 暂缓构建，仅安排[原 .542 的 P02 与 P04](acceptance-scope.md#d-183-原-542-验收顺序)。P02 四个真实连接、P04 英文首装、四个可准备的版本场景均未启动。P04 两个低版场景及 U-108 的高版本基线另议。

[D-184](../../DECISION.md#L579) 将需较高已装版本的两格及真实降级自动化交 [Preview V04、V12](../../HANDTEST.md#p04-安装与卸载体验)。本批保留四格、英文首装、分语言交互和异目录自动化。CI 仍按 D-181 判断，暂缓构建。本次仅调整归属，无新增实测或签收。

[D-185](../../DECISION.md#L587) · [U-108 阶段判定](remediation.md#d-185--u-108-按阶段核验)已合入本地集成分支，`0a5af0b0` 范围和全量 PASS。真实 Actions 未启动。工作树预检命中未归类的 .containers.lock，依仓规保留现场，不强行清理。

[D-186](../../DECISION.md#L593) · 原 .542 [P02 三组本地连接](evidence/T02/README.md#三组安装版连接结果)首轮路径校验失败，修正临时核对方法后 3/3 PASS，独立外部 SSH 暂无测试机。P03 仍待前置。按 [D-187](../../DECISION.md#L599) 保存 fresh-005，保留原安装、会话、网络配置和历史报告，从 Clean 准备独立 P04 克隆。

[D-187 原 .542 实机结果](evidence/T04/README.md#结果与证据索引) · 英文首装与可见窗口启动 PASS。中文和英文分别完成 .542 对同版，再以中文对 2.2.2、英文对 2.1.19。四组均 PASS，含两组中文复验。保留首轮向导等待、语言缓存及辅助脚本混合记录。每组复核只提供默认卸载、二次确认默认否、选否与关窗后六项摘要一致。未执行卸载、镜像构建、故障注入或远端操作。P04 其余交互与异目录 CI 继续按[剩余清单](acceptance-scope.md#本批剩余清单)验收。P02 外部 SSH 仍为 NOT RUN，整批未签收。

[D-188 原 .542 双语交互](evidence/T04/README.md#L81) · 离线更新提示及异目录 /D= 通过，非交互异目录 3/3 返回 49。独立卸载确认窗口取消安全，启动器两种语言均返回 2，英文确认取消前已返回。[U-111](../../DECISION.md#L615) 待裁，保留原始 FAIL。8 份报告共 14 组七项摘要均一致。矛盾状态仅完成静态核对。实际卸载、故障注入和真实 Actions 未执行，P04 及整批均未签收。

[D-189、U-112](../../DECISION.md#L619) · 主开发决定跳过 Batch 1 剩余验收。状态 incomplete，停止本批追加验证，保留历次结果。未签收，未合入 develop，未进入 Preview。
