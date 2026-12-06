#!/usr/bin/env bash
# check-plan-consistency.sh — 计划一致性守卫（retro 落实）：
#   1. 每个「已完成」批次都有 bN.evidence.md
#   2. HANDTEST 产物来源版本 == workbench/src-tauri/tauri.conf.json 版本
# 用法：bash scripts/check-plan-consistency.sh
# 退出码：0 通过；1 不一致

set -uo pipefail
root="$(cd "$(dirname "$0")/.." && pwd)"
cd "$root"

bad=0

# 1. 已完成批次 → 证据文件
readme="$(find docs/plans -maxdepth 2 -name README.md -path '*dev-plans*' 2>/dev/null | grep -v '/archive/' | sort | tail -1)"
if [ -z "$readme" ]; then
  echo 'check-plan-consistency: 未找到 active plan README'
  exit 1
fi
plan_dir="$(dirname "$readme")"

# 1.5. plan README 必须有「状态：阶段 N」行（version-cycle 续跑固定点）
if ! grep -qE '^\*\*状态：阶段 [1-6]' "$readme"; then
  echo "MISSING status: $readme 缺「**状态：阶段 N（…）**」行"
  bad=$((bad + 1))
fi

# 1.6. 修复批次必须有「批次流程裁定」（retro 落实：漏选流程直接实现被主开发抓出）
if grep -qE '^\*\*状态：阶段 [1-6].*修复批次' "$readme"; then
  dec="$(find "$plan_dir" -maxdepth 1 -name decisions.md -print -quit 2>/dev/null)"
  if [ -z "$dec" ] || ! grep -qF '批次流程裁定' "$dec"; then
    echo "MISSING flow-ruling: 状态行含「修复批次」但 decisions.md 缺「批次流程裁定」"
    bad=$((bad + 1))
  fi
fi

while IFS= read -r batch; do
  ev="$(find "$plan_dir/owners" -name "${batch}.evidence.md" -print -quit 2>/dev/null)"
  if [ -z "$ev" ]; then
    echo "MISSING evidence: ${batch} 已标「已完成」但无 ${batch}.evidence.md"
    bad=$((bad + 1))
  fi
done < <(grep -E '^\| b[0-9]+ ' "$readme" | grep '| 已完成 |' | grep -oE 'b[0-9]+' | sort -u)

# 2. HANDTEST 产物来源版本 == tauri 版本
handtest="$(find docs/plans -maxdepth 2 -name HANDTEST.md -path '*dev-plans*' 2>/dev/null | grep -v '/archive/' | sort | tail -1)"
tauri_ver="$(grep -oE '"version": "[^"]+"' workbench/src-tauri/tauri.conf.json | sed 's/.*"version": "//; s/"$//')"
if [ -z "$tauri_ver" ]; then
  echo 'check-plan-consistency: 无法解析 tauri.conf.json 版本'
  bad=$((bad + 1))
elif [ -n "$handtest" ] && ! grep -E '^\| 版本与测试范围 \|' "$handtest" | grep -qF "$tauri_ver"; then
  echo "DRIFT: HANDTEST「版本与测试范围」未等于当前版本 $tauri_ver"
  bad=$((bad + 1))
fi

# 2.5. HANDTEST P 编号不得重复（retro 落实：R1/R4 各自编 P11 冲突）
if [ -n "$handtest" ]; then
  dupes="$(grep -oE '\| P[0-9]+ ' "$handtest" | grep -oE 'P[0-9]+' | sort | uniq -d | tr '\n' ' ')"
  if [ -n "$dupes" ]; then
    echo "DUPLICATE: HANDTEST P 编号重复: $dupes"
    bad=$((bad + 1))
  fi
fi

# 3. 残留/locked worktree 告警（不判红，仅提示 implement-spec 收尾清理）
wt_dir="$root/.claude/worktrees"
if [ -d "$wt_dir" ] && [ -n "$(find "$wt_dir" -mindepth 1 -maxdepth 1 2>/dev/null | head -1)" ]; then
  wt_n="$(find "$wt_dir" -mindepth 1 -maxdepth 1 -type d 2>/dev/null | wc -l | tr -d ' ')"
  locked_n="$(git -C "$root" worktree list --porcelain 2>/dev/null | grep -c '^locked$' || true)"
  echo "WARN: .claude/worktrees/ 残留 $wt_n 个 worktree（locked: $locked_n）——implement-spec 收尾应清理"
fi

# 4. 主 checkout 被并行子代理污染告警（停在 bNN 分支或有未提交改动，不判红）
main_branch="$(git -C "$root" branch --show-current 2>/dev/null)"
if [[ "$main_branch" =~ ^[0-9.]+-b[0-9]+ ]] || [ -n "$(git -C "$root" status --porcelain 2>/dev/null | head -1)" ]; then
  echo "WARN: 主 checkout 停在 '$main_branch' 或有未提交改动——并行子代理应各自落在 .claude/worktrees/ 下，勿污染主 checkout"
fi

if [ "$bad" -eq 0 ]; then
  echo 'check-plan-consistency: OK'
  exit 0
fi
echo "check-plan-consistency: $bad 处不一致"
exit 1
