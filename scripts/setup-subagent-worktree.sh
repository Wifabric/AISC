#!/usr/bin/env bash
# setup-subagent-worktree.sh — implementer 子代理在 worktree 里的开工第一步（retro 落实）。
#
# 用法：bash scripts/setup-subagent-worktree.sh [<integration-branch>]
# 默认集成分支：develop；可用环境变量 AISC_MAIN_CHECKOUT 覆盖主 checkout 路径。
#
# 作用：
#   1) symlink 主 checkout 的三处 gitignored 构建产物（AGENTS.md「子代理 worktree」）
#   2) 校验 worktree HEAD 与集成分支 tip 一致，不一致打印 reset 命令（不自动 reset）
#   3) 打印 Python 测试环境提示（.venv 缺失时用 PYTHONPATH=src）
set -uo pipefail

root="$(cd "$(dirname "$0")/.." && pwd)"
# 主 checkout 用 git 自己解析：`--git-common-dir` 指向主 checkout 的 .git（worktree 下是
# 共享的同一个 .git），其父目录即主 checkout 根。早前用固定「上三级」推断，只对
# <main>/.claude/worktrees/agent-* 成立；worktree 放别处会解析成 / 并静默跳过所有软链。
main="${AISC_MAIN_CHECKOUT:-}"
if [ -z "$main" ]; then
  common_dir="$(git -C "$root" rev-parse --path-format=absolute --git-common-dir 2>/dev/null)"
  if [ -n "$common_dir" ]; then
    main="$(cd "$common_dir/.." && pwd)"
  fi
fi
if [ -z "$main" ]; then
  printf '[setup] FATAL: 无法解析主 checkout（git rev-parse --git-common-dir 失败）；可设 AISC_MAIN_CHECKOUT 指定\n' >&2
  exit 1
fi
integration="${1:-develop}"

echo "[setup] worktree      = $root"
echo "[setup] main checkout = $main"

# 1) symlink 三处构建产物
for rel in \
  "workbench/node_modules" \
  "workbench/src-tauri/binaries/aisc-x86_64-unknown-linux-gnu" \
  "workbench/src-tauri/nsis/bundle/aisc-bundle"; do
  src="$main/$rel"
  dst="$root/$rel"
  if [ -e "$src" ] && [ ! -e "$dst" ] && [ ! -L "$dst" ]; then
    mkdir -p "$(dirname "$dst")"
    ln -s "$src" "$dst"
    echo "[setup] symlinked $rel"
  elif [ -L "$dst" ]; then
    echo "[setup] $rel 已是 symlink"
  elif [ ! -e "$src" ]; then
    echo "[setup] 主 checkout 无此产物：$src"
  else
    echo "[setup] 未软链（目标已存在但不是软链）：$dst"
  fi
done

# node_modules 缺失会让子代理跑不了全量 vitest，必须响铃而不是静默跳过。
if [ ! -e "$root/workbench/node_modules" ]; then
  printf '[setup] FATAL: workbench/node_modules 不可用（主 checkout: %s/workbench/node_modules）\n' "$main" >&2
  printf '        子代理无法跑 vitest。检查主 checkout 是否装过依赖，或用 AISC_MAIN_CHECKOUT 指对主 checkout。\n' >&2
  exit 1
fi

# 2) 基点校验
head="$(git -C "$root" rev-parse HEAD 2>/dev/null)"
tip="$(git -C "$root" rev-parse "$integration" 2>/dev/null)"
if [ -n "$head" ] && [ -n "$tip" ] && [ "$head" = "$tip" ]; then
  echo "[setup] OK: HEAD == $integration tip（$head）"
else
  echo "[setup] WARN: HEAD（$head）!= $integration tip（$tip）——开工前先："
  echo "        git -C '$root' fetch origin $integration && git -C '$root' reset --hard origin/$integration"
fi

# 3) Python 测试环境
if [ -x "$root/.venv/bin/python" ]; then
  echo "[setup] Python: 用 $root/.venv/bin/python -m pytest"
else
  echo "[setup] Python: 无 .venv，用 PYTHONPATH=src python3 -m pytest"
fi
