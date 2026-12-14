# preview.2 遗留项复核 · 2026-12-13（上海）

## 证据归属

| 对象 | 内容 | 结论 |
|---|---|---|
| `develop` 与 `v2.2.2-preview.2` | 同为 `44a94866`。主工作区未提交的 HANDTEST 与集成点内容一致，README 的进度不同。 | 保留原工作区。T3、T5 仍为历史 FAIL。 |
| `2.2.2-implementation-integration` | `fdba1ec5`，第 7 批已入该分支。 | 三个测试模块 PASS，补充复现两项 FAIL。 |
| `2.2.2-b21-preview-fixes` | 基于 `44a94866` 的未提交实验，7 个文件。稳定 patch-id 为 `fe4340183b237edc77c5edea3c875ec23c58698b`。 | 名称含 b21，但与正式 b21 无关。未合入集成分支。 |

## 第 7 批

| 工单 | 实现 → 集成提交 | 覆盖与边界 |
|---|---|---|
| [b21](implementation/tickets/b21.md) · [原证据](b21.evidence.md) | `bc74f902` → `48da8abf` | GitHub MCP 的 HTTP 条目清理 stdio 键。未证明静默闪烁由 MCP 引起。 |
| [b22](implementation/tickets/b22.md) · [原证据](b22.evidence.md) | `95db5f28` → `6942fa16` | 空串表示、编辑和读取。没有覆盖空目录排序与默认请求。 |
| [b23](implementation/tickets/b23.md) · [原证据](b23.evidence.md) | `72e245bd` → `69f4ec07` | `aggregate_models`、`aisc-model-list`、自定义 `/models`。真实安装包命令发现和派发待测。 |

在 Windows Docker 29.10.1 运行 `super-claude`，关闭网络，集成代码与主仓 Python 3.11 虚拟环境只读挂载到 `/code`、`/venv`。在 `/code` 执行：

```sh
PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=/code/src /venv/bin/python -m pytest -p no:cacheprovider -q tests/test_default_github_mcp.py tests/test_cc_switch_provider_adapter.py tests/test_model_routes.py --tb=short
```

退出 0，185 passed，11 subtests passed，28.37 秒。完整集成门禁本轮 NOT RUN。见 [b24 复现](b24.evidence.md) 与 [b25 复现](b25.evidence.md)。

## 旧基线实验的限度

此前在 Docker 内用与实验工作树 7 个文件 SHA-256 一致的副本运行 `bash scripts/local-gates.sh --scoped`。初次环境与打包依赖错误，修复环境后 4 项校验值过期，刷新后最终退出 0，1894 passed，217 skipped，44 warnings，251 subtests passed，615 项校验通过，计划一致性通过。Rust 和前端未执行。该结果只归实验补丁。

两条开发线同时涉及 `container/aisc-cc-provider`、`container/lib/model_routes.py`、`tests/test_model_routes.py`、`vendor/checksums.txt`。若获准，按工单重做差异验证，不能直接复用旧校验清单或替代第 7 批真机验收。
