# Workbench 2.2.2 正式发布验证 · 2026-12-14（UTC+8）

[正式发布裁定](decisions.md#D-60) · [安装授权](decisions.md#D-61) · [GitHub Release](https://github.com/Wifabric/AISC/releases/tag/v2.2.2) · [安装包与摘要](../../releases/v2.2.2.md)

`v2.2.2` 指向 `579f3c63c85856f698f16b8fd03f7ea711965790`。[核验提交](https://github.com/Wifabric/AISC/commit/579f3c63c85856f698f16b8fd03f7ea711965790)。03:30 发布，已确认 latest、非草稿、非预发布。GitHub Release 使用标签提交内的说明。发布后补录仅更新账本。

| 项目 | 结果与证据 |
|---|---|
| 发布门禁 | 同一干净提交的本地 release 检查 ff2d7db79fc5 通过。Python 2160 通过、76 跳过，Rust 437 通过、2 忽略，前端 1104 通过。 |
| 同提交 CI | develop 推送触发 [Workbench](https://github.com/Wifabric/AISC/actions/runs/49148290628)。路径过滤未触发的 [CLI](https://github.com/Wifabric/AISC/actions/runs/49148317262) 和 [Linux/macOS](https://github.com/Wifabric/AISC/actions/runs/49148321801) 在 develop 手动触发，三项均通过。 |
| Windows 构建和首装 | [NSIS](https://github.com/Wifabric/AISC/actions/runs/49149321183) 首装、重装、PATH 及保留检查通过。按 D-61 采用 CI 首装，本机未另做干净首装。 |
| 升级 | [六份报告](https://github.com/Wifabric/AISC/actions/runs/49149321183/artifacts/16692533814) 共 62/62 步通过，覆盖 2.1.19、2.2.1、preview.7 和 preview.5 三种离线包残留。 |
| 公开下载 | 实收 387812984 字节，SHA-256 与 GitHub、随包摘要及六份报告一致。仅发布 Windows x64 安装器与摘要，未发布 PyPI 或其他平台安装包。 |
| 本机升级 | Windows 10 原位覆盖 E:/AISC Workbench，03:32 至 03:38，退出 0。程序、注册表 2.2.2，PATH 归属保留，镜像重建完成。未逐文件核验个人工作区。 |
| 安装版验证 | first.json 首次 full 14/14 PASS，无干预。CLI 与 bundle 均为 0.3.2。镜像 `sha256:ef2baa4dbfbf528bf9a3a47d5e4c24b8d780db709287e871685ef1fbaa3ac03e`。 |

原始安装证据保存在集成树 `.tools/checks/2.2.2-49149321183/`。first.json SHA-256 为 `95614836685a5f8a8a67debbf846678dd54e87f038f824da696a4f8c0455ee2f`。预览豁免未沿用。U-28 为已知限制，U-29 及隔离剪贴板等未在正式版另行复测，保留[待办](../../todo.md)。
