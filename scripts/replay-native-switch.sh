#!/usr/bin/env bash
# Usage: bash scripts/replay-native-switch.sh /path/to/2.2.0/aisc-bundle/container/downloads [image]
set -euo pipefail
repo="$(cd "$(dirname "$0")/.." && pwd)"
bundle="$(cd "${1:?provide the Linux x64 bundle downloads directory}" && pwd)"
image="${2:-aisc-handtest:2.1.20-preview.3}"
if command -v cygpath >/dev/null; then
    repo="$(cygpath -m "$repo")"
    bundle="$(cygpath -m "$bundle")"
    export MSYS_NO_PATHCONV=1
fi
docker run --rm --network none --platform linux/amd64 \
    --add-host api.anthropic.com:127.0.0.1 --add-host chatgpt.com:127.0.0.1 \
    --add-host api.openai.com:127.0.0.1 \
    -v "$bundle:/bundle:ro" -v "$repo/container:/product:ro" \
    -v "$repo/container/aisc-cc-provider:/usr/local/bin/aisc-cc-provider:ro" \
    -v "$repo/container/lib/env-inject.sh:/usr/local/bin/lib/env-inject.sh:ro" \
    -v "$repo/tests/integration/docker/replay_native_switch.py:/replay.py:ro" \
    --entrypoint python3 "$image" -u /replay.py
