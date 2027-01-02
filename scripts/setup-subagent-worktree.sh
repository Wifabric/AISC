#!/usr/bin/env bash
# setup-subagent-worktree.sh — implementer 子代理在 worktree 里的开工第一步（retro 落实）。
#
# 用法：bash scripts/setup-subagent-worktree.sh [--check-only] [<integration-branch>]
# 当前计划推断唯一集成分支，先验基点，再准备依赖。只读模式用于主实施者。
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
cd "$root" || exit 1
check_only=false
if [[ ${1:-} == --check-only ]]; then check_only=true; shift; fi
plans=()
for plan in docs/plans/*-dev-plans/README.md; do
    if [[ -f "$plan" ]]; then
        python3 scripts/plan-phase.py "$plan" || exit 1
        dir="${plan%/README.md}"
        plans+=("$(basename "$dir" -dev-plans)")
    fi
done
if (( ${#plans[@]} != 1 )); then echo "Expected one active plan" >&2; exit 1; fi
version=${plans[0]}
integration=${1:-}
if [[ -z "$integration" ]]; then
    mapfile -t branches < <(git for-each-ref --format='%(refname:strip=2)' "refs/heads/$version-*-integration")
    if (( ${#branches[@]} != 1 )); then echo "Specify integration branch for $version" >&2; exit 1; fi
    integration=${branches[0]}
fi
[[ "$integration" == "$version"-*-integration || "$integration" == "origin/$version"-*-integration ]] || {
    echo "Wrong integration for $version" >&2; exit 1;
}
head=$(git rev-parse HEAD) || exit 1
ref="refs/heads/$integration"
if [[ "$integration" == origin/* ]]; then ref="refs/remotes/$integration"; fi
tip=$(git rev-parse --verify "$ref^{commit}") || exit 1
echo "[setup] version=$version integration=$integration tip=$tip HEAD=$head"
flags=()
if [[ "$OSTYPE" == msys* ]]; then flags=(-c core.filemode=false); fi
git "${flags[@]}" status --short --branch || exit 1
git rev-list --left-right --count "$tip...$head" || exit 1
if [[ "$head" != "$tip" ]]; then echo "Base mismatch. Preserve changes and start from $integration." >&2; exit 1; fi
if [[ "$OSTYPE" == msys* && -f scripts/worktree-tools.py ]]; then
  mode=init
  if $check_only; then mode=check; fi
  exec python scripts/worktree-tools.py "$mode" "$integration"
fi
$check_only && exit 0
if [[ "$root" -ef "$main" ]]; then echo "Use a linked worktree for implementation" >&2; exit 1; fi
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
    ln -s "$src" "$dst" || exit 1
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

# 3) Python 测试环境
if [ -x "$root/.venv/bin/python" ]; then
  echo "[setup] Python: 用 $root/.venv/bin/python -m pytest"
else
  echo "[setup] Python: 无 .venv，用 PYTHONPATH=src python3 -m pytest"
fi
