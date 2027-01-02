# T11 · 身份隔离、轮换与撤销

2027-01-02 · [#205](../../owners/wangyuncepu/tickets/T11.md) · [D-212 入口二及 P05、P06](../../SPEC.md#testing-decisions--测试入口与成功标准) · [依赖与验收](../../TICKETS.md) · 开工基点 ca775f7f。

## 接线与边界

- 仅受控入口向 [运行时](../../../../../../../src/aisc/application/runtime.py) 传递授权和撤权回调。启动和读回前核对本机 Docker、工作区、运行时、完整容器 ID、所有权、专用入口与管理挂载。交付或登记失败时先撤权再清理。停止、销毁和自动更换旧镜像先要求宿主确认撤权。受控重建及切换沿用停止后替换流程，核实工作区与旧容器再换代。未授权的普通启动或重启仍拒绝。协议、默认能力与版本不变。
- [宿主端](../../../../../../../workbench/src-tauri/src/host_proxy/workspace.rs) 每次建立重新取随机数并绑定独立授权。仅交付一次，失败释放。撤权按三项身份核对，删除对应入口并复核 TCP、UDP。迟到的旧句柄无法按回收后的端口误删新入口。沿用 T10 的 Windows 接收套接字阻塞模式修正。
- 密钥只经受控管道和容器专用标准输入交付。[诊断包](../../../../../../../workbench/src-tauri/src/doctor.rs) 导出时按公开字段重建宿主代理事件，转发容器尾日志只保留固定阶段。容器 root 仍可能读到自己的临时身份。D-219 实测关闭 Docker 管理接口，不覆盖受信任管理员。D-213 默认能力仍关闭。
- 受控重建会更换容器，不保留可写层。终端连续性、故障重连、重启恢复和生产装配分别留给 T12–T14。测试只覆盖新请求的认证，尚未验证撤权时已建立的长期传输。

## 本机首测与回归

Windows x64、Python 3.12.7、Rust 1.100.1。使用独立工作树和合成 Docker 夹具。未在日常宿主启动转发容器、代理或改动网络。

1. [生命周期测试](../../../../../../../tests/test_runtime_authority.py) 首测缺 HostRuntimeAuthority。补移除撤权后，超时测试先因 CliError 的 message 字段断言方式修正，随后确认就绪超时未撤权。再测停止缺受控参数。补重建后配置夹具缺 schema_version 导致管理开关回到默认值，修正后重建与切换均保持关闭。交付中容器归属变化首次未被拦截，补登记前核对后通过。
2. 诊断包序列化首测仍含合成敏感标记。增加导出时事件裁剪和转发阶段白名单后，原用例通过。Rust 授权测试首编译缺 clone、revoke，补齐后可编译。真实核心测试按下节单独运行。
3. 下列定向 pytest 通过 92 项和 6 个子测试。离线来宾身份试验、安装版和 Preview V07 均为 **NOT RUN**，不能签收 P05、P06。

~~~powershell
. ./scripts/agent-env.ps1
python -m pytest -q tests/test_runtime_authority.py tests/test_runtime_lifecycle.py tests/test_runtime_host_proxy.py tests/test_runtime_commands.py
cargo test --offline --manifest-path workbench/src-tauri/Cargo.toml --lib doctor::tests::diagnostic_bundle_serializes_every_section_key -- --exact
$env:VITEST_MAX_WORKERS='3'
pwsh -NoProfile -File scripts/agent-gates.ps1 -Scoped -Base ca775f7f
~~~

## 离线来宾复验命令

只在 D-218、D-221 指定的 b3-proxy-001 运行。使用 [T09 Dockerfile、离线上下文和环境变量](../T09/README.md#离线来宾复验)，容器入口、src/aisc 与 [受控驱动](../../../../../../../tests/integration/docker/host_identity.py) 必须与本次测试程序来自同一版。核心摘要沿用 [T01](../T01/README.md#来源与许可) 和 [T02](../T02/README.md#实测)，限开发验证。未修改正式包。

~~~powershell
$env:AISC_TEST_OFFLINE_GUEST='b3-proxy-001'
$env:AISC_TEST_CHANNEL_DENIAL='1'
./t11.exe --ignored --exact host_proxy::workspace::identity_tests::revoke_requires_the_current_workspace_runtime_and_container --nocapture
./t11.exe --ignored --exact host_proxy::workspace::identity_tests::guest_workspace_authorization --nocapture
~~~

预期两个工作区各自实收。非关联工作区用临时客户端和合成身份作正反对照，正确身份每次实收 1，缺失、双向跨入口、旧密钥到新入口、切换和销毁后的身份每次实收 0，管理读取拒绝。每次轮换前后另一工作区仍可送达。核对三次 TCP、UDP 释放、日志和进程参数无合成密钥、最终容器全部移除。探针失败、计数缺失或观测点退出不计为零。

## 冻结快照与来宾夹具

首轮实现提交 12872d8c，范围门禁 e6cd1a856606（基点 ca775f7f）PASS。Python 2782 项和 310 个子测试通过、76 跳过、2 预期失败。Rust 461 通过、17 忽略。Vitest 1167 通过、4 跳过。vue-tsc、计划和文档链接检查通过，保留既有 i18n 提示。门禁同轮 Rust 测试程序 SHA256 为 df4aba3738e99bebc8be86b230fb4ae51a293af2e5e015a3f474030cff70eca8。已按门禁输出路径复制，核对用例清单并独立重跑诊断包测试通过。二进制不入仓。

主开发反馈 D-218 来宾拒绝绑定 Python 临时目录。改用与 T10 共用的 [fixture_root](../../../../../../../tests/integration/docker/host_channel.py)，在测试根创建唯一普通子目录，退出核实路径后清理。不调整权限。复验时同时复制 host_channel.py 与 host_identity.py。已在本机用隔离解释器检查夹具创建、移除和探针语法，未执行 Docker 挂载。来宾结果另记。
