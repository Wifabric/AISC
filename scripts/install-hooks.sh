#!/usr/bin/env bash
# 安装 git 钩子（pre-commit: vendor 校验；pre-push: 推送凭据本地探测）
set -euo pipefail
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
mkdir -p "$here/../.git/hooks"
for hook in pre-commit pre-push; do
  cp "$here/git-hooks/$hook" "$here/../.git/hooks/$hook"
  chmod +x "$here/../.git/hooks/$hook"
  printf 'installed: %s\n' "$here/../.git/hooks/$hook"
done
