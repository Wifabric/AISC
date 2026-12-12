#!/usr/bin/env bash
set -euo pipefail
options=(-c core.quotepath=false -c core.safecrlf=false)
if [[ "$OSTYPE" == msys* ]]; then options+=(-c core.filemode=false); fi
# Normalize quoted names (tabs, newlines) so directory prefixes still match.
{
    git "${options[@]}" diff --name-only --no-renames "${AISC_GATE_BASE:-origin/develop}...HEAD"
    git "${options[@]}" diff --cached --name-only --no-renames
    git "${options[@]}" diff --name-only --no-renames
    git "${options[@]}" ls-files --others --exclude-standard
} | sed 's/^"//'
