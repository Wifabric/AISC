#!/usr/bin/env bash
# Inside the disposable, network-disabled Linux container only.
set -euo pipefail
check_runtime() (
    export CODEX_CONFIG_DIR=/tmp/test-home AISC_CODEX_DIAGNOSTICS=1
    export NPM_CONFIG_PREFIX=/opt/test-codex
    mkdir -p "$CODEX_CONFIG_DIR"
    ln -s node_modules/.bin "$NPM_CONFIG_PREFIX/bin"
    bash container/codex-wrapper --version
    grep -F 'stage=exec-update' "$CODEX_CONFIG_DIR/aisc-startup.log" | grep -F "version=$EXPECTED_CODEX"
    [[ $(/opt/test-cli/node_modules/.bin/claude --version | cut -d' ' -f1) == "$EXPECTED_CLAUDE" ]] ||
        { echo 'Claude Code version mismatch' >&2; exit 1; }
    [[ $(cc-switch --version) == "cc-switch $EXPECTED_CC" ]] ||
        { echo 'Use a base image with the pinned cc-switch version' >&2; exit 1; }
)
check_runtime
case "$1" in
    picker)
        [[ "$(claude-real --version | cut -d' ' -f1)" == "$EXPECTED_CLAUDE" ]]
        [[ "$(codex-real --version | awk '{print $NF}')" == "$EXPECTED_CODEX" ]]
        python -u tests/integration/docker/replay_native_route.py "${2:?engine required}"
        ;;
    smoke)
        bash tools/vendor-verify.sh
        python -m pytest -q tests/test_model_routes.py tests/test_route_upgrade.py \
            tests/test_cc_switch_runtime.py tests/test_local_gates.py
        ;;
    scoped) bash scripts/local-gates.sh --scoped ;;
    full) bash scripts/local-gates.sh ;;
    *) exit 2 ;;
esac
