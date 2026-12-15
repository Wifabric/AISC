> 原日志 L1217–1377 · [时间线](../../DEVLOG.md)

# v0.1.0 final 发布（2026-09-17）

- **AISC v0.1.0 正式发布**——三轨分发全部就位：
  - GitHub Release `v0.1.0`（11+2 资产：三平台 CLI 档案+sha256、Windows Inno
    setup、macOS PKG、SHA256SUMS、SBOM；Workbench NSIS 补附）
  - **PyPI `aisc-cli` 0.1.0**（wheel+sdist，PEP 740 attestation；pipx 真实
    index 安装验证 PASS）
- 发布期修复链（tag 未产生任何公开产物期间移动，逐次重 dispatch）：wheel/sdist
  守卫在无 build 模块环境干净跳过；Inno `LoadStringFromFile` out-param 是
  AnsiString（新版严格类型检查，SO 78185104——6.3.3 pin 是错误理论已撤）；
  choco --allow-downgrade；pypi verify spec 裸 PEP 440（v 前缀 bug）+ skip-
  existing 幂等 re-run。TestPyPI 演练（0.1.0.dev3）先行抓掉 5 雷（sdist 含
  tests/、pip-audit 语法、产物顺序、Wifabric 改名致 publisher claim 失配、
  pipx --pip-args = 形式）。GitHub 账号已改名 wangyuncepu→Wifabric。
- 发布后紧跟：四件套 bump 0.1.1.dev0；plans 归档 docs/archive/0.1.0-dev-plans/。
- **发布窗口修复链（2026-09-17）**：v0.1.0 tag 在四个真雷上逐个落马、逐个修
  （tag 在未产生任何公开产物期间移动三次，最终 1e433f2）：① wheel 守卫在
  artifact.yml 无 build 模块环境 → 干净跳过（全量守卫在 workbench-ci）；
  ② Inno `LoadStringFromFile` out-param 是 **AnsiString**——新版 Inno 严格
  类型检查拒绝 String var（6.3.3 pin 是错误理论已撤；真修 = AnsiString 缓冲
  + String() 消费转换）；③ choco 装旧版需 --allow-downgrade；④ pypi verify
  spec 带 v 前缀（cli_version 0.1.0 != v0.1.0）→ 裸 PEP 440 + skip-existing
  幂等 re-run；⑤ SBOM 脚本实参是 --out 不是 --output。GitHub 账号已改名
  wangyuncepu→Wifabric（publisher claim 失配曾致演练失败，用户重注册收口）。
  手工补附：SBOM（干净 PyPI 装机 venv 生成，integrity ok）与 Workbench NSIS
  setup.exe（tag 构建）+ sha256。

# v0.1.0-dev (2026-09-16 ~) — pip 首发与自更新链 · Docker 管理产品化 · 调研批（分支 2.1.12-p0-pool-open）

> 规划入口：`docs/plans/0.1.0-dev-plans/`（README 阶段表 + decisions.md
> D-1~D-27 + 四条分链计划；执行蓝本 `pypi-release-guide.md` 同目录）。
> 版本策略（D-1）：开池即四件套 bump `0.1.0.dev0`——打破「开发期保持
> 上一版 dev0」惯例，动因是 TestPyPI dev 迭代要求 dev 版元数据 + 每次
> 上传须推 dot tag（D-26）。2.1.11 final 显式跳过（v2.1.11-dev Preview
> 即其最终产物）；周期末出 0.1.0 final + PyPI 首发同 tag。

- **P0 开池前置批（分支 2.1.12-p0-pool-open，五批提交）**：①docs（wiki
  §2 裸机环境重写 + todo R1-R8 补注 + 指南迁入 plans + check-docs 排除
  archive/completed——既有红，归档史实文档引用旧路径属正常）②scripts
  （dev-env 双脚本 + local-gates 短 TEMP + 删游离 containers.json 并
  ignore）③workbench（远程机器表头 + 密钥认证提示；顺手移除 KI-1 临时
  复现测试 `diag_engine_reachable_true_with_running_docker`——自注释即
  「根因后移除」，断言本机 Docker 在跑，引擎未启动即红）④tests（Windows
  裸机修复）⑤四件套 bump 0.1.0.dev0 + plans 入库 + plans/README 指向
  修正 + 2.1.11 收口卫生回填（本条与下条）。
- **B0 主题切换残留修复（分支 2.1.12-b0-theme-residue，手测 PASS
  2026-09-16）**：v2.1.11 bug——切 dark→light 后切换前的终端输出留深色
  带（暗字+旧深底），新写入正常。根因：addon-webgl 0.19 的字形图集/
  行脏标记不随 `options.theme` 重绘既有 cell，`refresh()` 够不着（DOM
  渲染器无恙，Step 17 验收即此路径）。修法：`effectiveTheme` watch 在
  webgl 活动时 dispose+重建 addon（图集按新主题重建；session/PTY 不动；
  重建失败沿 context-loss 降级语义 A-G06-2），新增
  `renderer_theme_remount` 遥测；terminalThemeSwitch.test.ts 两例钉住
  往返回收+调色板+repaint。
- **B1/B2 重建按钮与超时修正（分支 2.1.12-b1-b2-rebuild，手测 PASS
  2026-09-16）**：BuildProgress failed/cancelled 终态加「重新构建」（同
  tag 复用 store.startBuild 链，返回摘要降为次按钮；v-else 窄化保证无
  building 态误入，vue-tsc 强制）；BUILD_TIMEOUT 600s→1800s（UI 文案自述
  初次构建 10-20 分钟，600s 会把真实首构建杀成「已取消」假象）。测试：
  buildProgressRebuild.test.ts 三例 + runtimeBuild.test.ts 双终态回建
  两例（vitest 488 全绿，cargo lib 308）。
- **B3 Docker 资源管理 UI（分支 2.1.12-b3-docker-ui，手测 PASS 2026-09-16）**：
  设置页磁盘与缓存卡扩展「Docker 资源」组——docker_admin.rs 三命令（scan
  预览 / cleanup uninstall 语境 / rebuild 本机 bundle 根，CLI maintenance
  契约零改动，Rust 仅传输+envelope 校验沿 cache.rs 模式）；扫描前置门
  （未扫描禁用清理/重建，预览即确认依据——用户裁决）+ 五按钮悬浮提示
  （清理 vs 重建语义上浮）；store 5 例 + Rust 6 例 + 组件门测 1 例
  （vitest 494 / cargo lib 314）。
- **版本策略切换 0.x + A1 元数据与改名（分支 a1-pypi-metadata，2026-09-16）**：
  D-4 裁决推翻指南 D-3——0.x 是比 2.x+契约页更强的 Alpha 信号；pip 渠道
  全新（aisc-cli 无存量）、NSIS/便携覆盖安装不比版本，四件套切
  0.1.0.dev0，周期目录更名 0.1.0-dev-plans，final tag v0.1.0。A1：pyproject
  name=aisc-cli（包名/命令名不动）+ SPDX license/license-files/setuptools
  >=77 + requests 显式 + docker<8 上界 + 删 3.14 classifier + DIST_NAME
  常量与 fallback 改查 aisc-cli（防休眠同名包污染）+ 双脚本字面量同步 +
  fallback 单测。验收：build 零 license 告警；CLI-A01 三腿 PASS；pytest
  1238。D-6 sdist 不含 tests 同场确认。
- **A2 VERSION 迁移为 package-data（分支 a2-version-migration，2026-09-16）**：
  `git mv VERSION src/aisc/VERSION` + package-data + 动态版本 file 化。落地中
  补了指南 14 触点表的三个盲点——版本 marker 双形（repo=src/aisc/VERSION、
  bundle/frozen=根 VERSION，三处根识别与 get_version/_read_version_file 全
  部双形）、staging 输入校验与 bundle 输出必清单拆分、version.py 的
  bundle_version 读者（envelope deep-equal 夹具当场抓获）。验收：pytest
  1238/packaging 207/sdist 含 src/aisc/VERSION/CLI-A01 三腿/sidecar 重建
  cli_version=bundle_version=0.1.0.dev0。期间 CI 监控代理另修 artifact.rs
  基准 flake（gated<full 共享 runner 单发反转，有界 pair-retry，fbae598）。
- **A3 bundle fetch 底座（分支 a3-bundle-fetch，2026-09-16）**：safe-extract/
  verify 全套自 packaging/ 迁入 src/aisc（artifact.py 薄再导出，独立运行自举
  sys.path）；manifest 运行时门禁 bundle_compatible（ADR-001 声称却从未实现的
  校验，精确匹配 fail-closed）；解析链第 5 级 <data-root>/bundles/<ver>/
  aisc-bundle（cwd-repo 之后、包祖先之前，不兼容跳过不报错）；BundleFetcher
  流式下载 + API digest 校验 + 原子安装 + 幂等 + .tmp 清扫 + --from-file
  （强制 --sha256 同强度）+ --version/--allow-mismatch；`aisc bundle
  fetch/list/remove/path` 命令组（remove 拒删活动根）；pip 形态 build 降级
  文案点名 bundle fetch；doctor 追加 aisc-bundle 独立检查项 + root-file 双形
  （A2 尾巴）。验收：17 例 fake-transport 矩阵；off-checkout 真轮（wheel 装
  隔离 venv）：version exit0/bundle=null → build exit1 含 fetch 指引 →
  --from-file 装入 → bundle_version 翻转 0.1.0.dev0 → build --dry-run exit0；
  pytest 1255。A2 的 CI 尾巴（前端 repoVersion 旧路径）由监控代理修复
  （e4fecd8，ece3a60 全绿）。
- **A4 aisc update（分支 a4-cli-update，2026-09-16）**：冻结形态自更新——
  形态探测（frozen/pip/source）、check 计划（final-only 通道，pip/source 纯
  本地应答不碰网）、Windows rename dance（运行中 exe 可改名不可覆盖：旧件
  转为 .old-<ts> 回退副本；POSIX os.replace）、相邻 aisc-bundle 原子换、
  .old 陈旧清扫、up-to-date no-op、离线 --from-file（强制 --sha256）、
  --rebuild 经新 exe 链安装器式 docker-rebuild（顺带启动冒烟）。与 fetch
  共享经校验下载路径（download_archive 抽出）。Workbench 侧免重启：本地
  serve 池按 exe mtime 驱逐，下一条命令自动用新二进制（Rust 侧 drain_pool
  编排归 A5/A7）。`aisc update [--check|--version|--from-file|--sha256|
  --rebuild]` + README 表行；16 例矩阵，pytest 1271。
- **A5 工具更新合一入口（分支 a5-tool-pins，2026-09-16）**：D-27 裁决落 A——
  双层真值：出厂层（root config/versions.env，只读随 bundle 走）+ 用户层
  （<数据根>/config/versions.env，--pin-tool 唯一落点，更新/升级/fetch 结构性
  不碰；r4 静默降级不可再现）。CLAUDE_CODE/CODEX_VERSION 以 build args 进
  构建管线（D-9 消费化）；--check 附三工具对照（npmmirror，断网降级 null）。
  D-10 评估门触发：claude-code 2.1.273 要求 node>=22——基底升 node:22-slim
  （1ms.run 镜像预拉实证）；cc-switch 三处漂移以 resolver 缓存最新 stable
  v5.10.4 统一收口；vendor checksums 行刷（1515/1515 verified）。10 例新测 +
  pytest 1281；真轮：--pin-tool 落盘、--check 报 user 来源、dry-run argv 携
  node:22-slim+双 pin。
- **A6 pypi-publish 流水线（2026-09-16/17，92ef953）**：dispatch-only OIDC 双
  environment（pypi 带 Required reviewers 人工门）+ final-only 正则门 + 制品
  薄形负向守卫 + gitleaks 制品终扫 + pip-audit + SBOM 附 Release；artifact.yml
  release 段第二道 tag==VERSION guard；check-version-sync.py 四件套机械校验；
  verify-pypi-install.py（真实 index 装机验证+传播重试）；verify-cli-install 增
  off-checkout 腿（临时目录+AISC_ROOT 剥离：version null-bundle/doctor 降级/
  build 报 bundle fetch 指引）与 twine 内建。D-26 接受（devN 逐次 bump+dot tag
  链）、D-25=B（不发中段预览，A7 用本地假素材）。教训：main 合并权限误触——
  用户裁定 Claude 仅可自主「阶段分支→develop」，main 一律显式批准（已入记忆）。
- **A7 Workbench 自更新（分支 a7-workbench-selfupdate，2026-09-17）**：D-8 裁
  「自研」——check（Releases API，final-only，dash 归一比较）/流式下载（sha256
  sidecar 先验后落，失配即弃）/update://progress 事件/silent NSIS（installer.nsi
  原生 ${Silent} 分支）detached 启动后 app.exit，安装器自带 PATH 接管与 Docker
  升级链（不引 tauri-plugin-updater 的全部理由落地）。UI：帮助菜单「检查更新」
  + 设置页「关于与更新」组（下载进度/就绪态/确认后安装）；sidecar 更新指引指
  aisc update（免重启）。cargo 318 / vitest 500 / vue-tsc 净。
- **C 链调研批 + 镜像全量构建手测（2026-09-17，2a14af0）**：r1 provider 模板化
  （上游 v5.10.4 源码逐文件核实：`--template` 存在 15 枚举、seed 薄、`--api-key`
  走 argv 与 D8-09 冲突、`--config-file` 是合规委托路）+ r2 codex computer use
  （正主在桌面应用，CLI 侧靠捆绑 MCP；三路线对比 + §12.1 安全章节；路线三永久
  否决）。镜像手测连环抓雷：buildkit 对全部 GitHub 镜像 TLS 被掐（宿主正常）——
  补 cc-switch downloads/ 预置口（对齐 mihomo/npm/yazi 模式，pinned 分支仍过
  sha256 强校验）+ stage-cc-switch.sh + vendor manifest 组件；vendor-verify 对
  CRLF 工作树免疫（checkout 舞蹈后 1515 全 MISS 的 \r 病）。全量构建实证：
  super-claude:latest 2.29GB 全 69 层绿（预置路径 + npmmirror）。r1 两项容器
  实测收口：claude app 无 deepseek 模板（v5.10.5 又漂出新枚举 pewayai）；
  template+config-file 组合可用且 config 覆盖 seed。

- **A8 文档与渠道治理（分支 a8-docs-channels，2026-09-17）**：README pip/pipx
  安装节（pipx 首选政策+三须知+陷阱 FAQ+卸载 SOP 顺序+升级/卸载表行+数据根链
  补 bundles/<ver> 级+doctor 代装披露+多渠道混淆排障行）；ADR 目录复活——001
  自 git 历史取回并标注部分被取代，002 三轨分发新写（路线 B 否决含 exec-bit
  非论据标记、六级解析链、依赖立场修订、fetch 信任模型、发布纪律、0.x 立场）；
  DEVELOP_WIKI §1 分支表自动化实况（7 workflow）、§4.5 run argv 修正至 svc-5
  形态、§11.2 pre-tag 门现代化 + 新 5b PyPI 步骤、文档地图补双 ADR；release
  notes 模板加「安装与获取」节。渠道共存代码：`aisc version` 文本输出加
  Install channel 行（JSON 契约不动）；doctor 加 channel-confusion（多 PATH
  命中 WARN，只列路径不执行）与 platform-support（py3-none-any 装非支持组合
  WARN）检查；install.sh/uninstall.sh pipx shim 归属判定守卫（外链解析不在
  安装目录内即警告不删）。pytest 1295 / check-docs 39。
