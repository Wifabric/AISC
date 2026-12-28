# T05 · Windows 卸载保留边界

2026-12-25，Windows x64，2.2.3-b1-t05，基点 fca7ccd2039ef8c1540ea821c0d1f5b817a8bd10。实现与记录同一提交。工作树、环境与 Python 源码位置核对通过。

| 操作 | 预期 | 首测与干预 | 复测 |
|---|---|---|---|
| NSIS 静态检查 | 三项默认保留。确认前不卸载，不递归清空安装目录或数据根 | 原模板预选 Docker、递归移除整个 AISC 目录。改为显式取消勾选、按安装包资源逐文件删除，保留空 PATH 项，清除产品注册值 | PASS |
| 临时数据根，Docker 关闭，四种组合，关闭确认框 | 仅删选中类别，取消保留所有内容 | 初始无命令，新增随包 CLI 入口。确认框显示解析路径和不可恢复提示，默认否。用替代的 Windows 对话框验证关闭退出码 2 | PASS |
| 临时目录里的未知数据、个人目录、联接点、含项目的目录、工具链内嵌数据根 | 拒绝危险计划，保留项目、独立 CLI、非自有配置和未选类别 | 首测用户目录及工具链重叠未拒绝，未知配置会被移除。增加归属及重叠检查，配置按文件名枚举。测试夹具改用绝对路径创建临时联接点 | PASS |
| python -m pytest tests/test_uninstall_data.py tests/test_installer_static.py -q | 覆盖以上自动化 | 修正静态检查的 Section 匹配 | 45 passed |
| Tauri bundle --ci -b nsis --no-sign | 模板可渲染并由 makensis 编译 | PASS，SHA256 4A06224F30F930A9F1A40000537E7748FCC2875FCF1CCBD6FCA3D02995B0BD52 | 收紧 PATH 和随包 CLI 定位后 PASS，SHA256 023693C1247A615AB63806130EFA5634B3EABA14915C3FBD0076E3B4CC36F66A |

本地模板检查使用现有 2.2.2 二进制、旧 sidecar 和本地资源，只验证编译。无 Actions 运行标识，不能安装或作为候选。P05 隔离桌面真实卸载和 PATH、快捷方式、程序注册、独立 CLI 的前后快照均 NOT RUN，待同提交候选。未触及宿主安装和个人数据，未做宿主故障注入。

T06 沿用 DeleteDockerCheckboxState 与 KeepDockerMode 控制的 un.CleanDockerResources。T07 通过 DataRootResolver.resolve_shared_root() 选择目录，自定义根须另验 history.json。T10 需重新构建随包 CLI。清理中若遇到文件占用，停止卸载并提示重试，已确认并已删除的文件不能恢复。

## 范围门禁

- 另用 makensis 编译一次性内存测试，PATH 读写换成内存变量，实测首尾、中间、唯一、重复和相似项共六例，均通过。未访问注册表。
- pwsh -File scripts/agent-gates.ps1 -Scoped -Base 2.2.3-wangyuncepu-integration 首次 48a1c7d4208d FAIL，Python 2233 和 Rust 437 通过。Vitest 工作区历史保存两项调用次数异常。未改代码，单独复测 workspaces.test.ts 的 15 项均通过。
- 同命令复测 06cb23c3a392 PASS，332.31 秒。Python 2233 通过、76 跳过，Rust 437 通过、2 忽略，Vitest 1105 通过，vue-tsc 与计划一致性通过。

## 2026-12-25 · T05 / T07 复审修复

Windows x64，分支 2.2.3-b1-t05fix 开工基点 0928cc03，Git for Windows Bash --check-only 核对 0 / 0。范围门禁前同步至 87e9b167。Python 源码路径指向本工作树，Docker Server 29.10.1 可达。实现与记录同一提交。

| 临时样本与入口 | 首测 | 复测 |
|---|---|---|
| clean_user_data，工具链内未登记项目 | 基点已能拒绝既有 .git、.aisc、aisc.exe。确认时新增标记则先删项目文件，后报目录非空，3 例失败 | 将豁免限定在有标记的工具链根。删除文件前再次检查归属和清单，6 例通过 |
| Workbench 启动和另选目录、CLI 已保存指针 | 只有 cache、logs 或 config 也可被选中，Rust 1 例及 Python 3 例失败 | 既有根检查兼容工作区历史、AISC 设置或入门状态。全新开始在新建目录写入空历史。cargo test --lib recovery:: 6 例通过 |
| 默认位置只有 cache，没有历史 | 首测误删模拟项目 | 非空目录清理个人数据须有可核验的工作区历史，否则停止 |
| 迁移备份、恢复前原件及终端输出 | 已确认后仍残留三类文件 | 限定 config 下 history-v1、history-original 和 sessions 下 spool 的实际 UUID v4 命名。取消全部保留，确认后保留并列出两目录内未识别项，提示不含文件内容 |

python -m pytest tests/test_root_recovery.py tests/test_uninstall_data.py tests/test_installer_static.py -q 共 84 例通过。CLI 普通显式覆盖和默认路径仍可用于独立初始化，已保存的恢复指针须通过归属检查。仅使用临时目录和 Docker 替身。未运行真实卸载、安装包及 P05 / P07 人工验收。

pwsh -File scripts/agent-gates.ps1 -Scoped -Base 2.2.3-wangyuncepu-integration 运行 ce3a3f74241b PASS，417.81 秒。Python 2320 通过、76 跳过，Rust 438 通过、3 忽略，Vitest 1107 通过，vue-tsc 和计划一致性通过。

### D-172 · 已有证据的使用范围

2026-12-28 · [P05 四组](../../acceptance-scope.md#p05-卸载保留与四种组合)按候选、环境前提、操作、样本与实测结果核对复用条件。临时目录、替身和 [.542 CI](../../acceptance.md#L132)各保留原范围。独立工具链及完整保护对象的安装版前后快照待验，四组均 NOT RUN。
