#!/usr/bin/env bash
# Run the eval-copy call demo. Never the live solara profile.
set -euo pipefail
unset ELECTRON_RUN_AS_NODE

export HERMES_DESKTOP_ROOT="${HERMES_DESKTOP_ROOT:-C:/Users/judso/AppData/Local/hermes/hermes-agent/apps/desktop}"
export HERMES_E2E_CORE_ROOT="${HERMES_E2E_CORE_ROOT:-S:/ForceAgents/aurora/scratch/call-demo-sandboxes}"
export CALL_DEMO_OUT="${CALL_DEMO_OUT:-S:/ForceAgents/aurora/scratch/call-demo-out}"
export CALL_LIBRARY_SRC="${CALL_LIBRARY_SRC:-S:/ForceAgents/solara/work/call-library/solara}"
export CALL_SOUL_SRC="${CALL_SOUL_SRC:-C:/Users/judso/AppData/Local/hermes/profiles/solara/SOUL.md}"

_SCRIPT_DIR="$(cd "$(dirname "$0")" && (pwd -W 2>/dev/null || pwd))"
_DEFAULT_MEDIA="$(cd "$_SCRIPT_DIR/../../.." && (pwd -W 2>/dev/null || pwd))"
export FORCE_MEDIA_ROOT="${FORCE_MEDIA_ROOT:-$_DEFAULT_MEDIA}"

# Live Desktop interpreter: facts.json / install record, never a hard-coded env hash.
_RESOLVER="$_SCRIPT_DIR/resolve_desktop_python.py"
if [ -n "${HERMES_DESKTOP_PYTHON:-}" ]; then
  if [ ! -f "$HERMES_DESKTOP_PYTHON" ]; then
    echo "Desktop interpreter is missing: $HERMES_DESKTOP_PYTHON" >&2
    exit 1
  fi
else
  _PROJECT="$(cd "$HERMES_DESKTOP_ROOT/../.." && (pwd -W 2>/dev/null || pwd))"
  BOOTSTRAP_PY=""
  for cand in "$_PROJECT/venv/Scripts/python.exe" "$_PROJECT/venv/bin/python"; do
    if [ -f "$cand" ]; then BOOTSTRAP_PY="$cand"; break; fi
  done
  if [ -z "$BOOTSTRAP_PY" ]; then
    BOOTSTRAP_PY="$(command -v python || command -v python3 || true)"
  fi
  if [ -z "$BOOTSTRAP_PY" ]; then
    echo "Desktop interpreter: no python on PATH to read facts.json" >&2
    exit 1
  fi
  export HERMES_DESKTOP_PYTHON="$("$BOOTSTRAP_PY" -B "$_RESOLVER")"
fi

export HERMES_DISABLE_LAZY_INSTALLS=1
export PYTHONPATH="$FORCE_MEDIA_ROOT/avatar_map/desktop/e2e/snowballstemmer-stub${PYTHONPATH:+:$PYTHONPATH}"
export NODE_PATH="${NODE_PATH:-$HERMES_DESKTOP_ROOT/node_modules}"
PLAYWRIGHT="$HERMES_DESKTOP_ROOT/node_modules/.bin/playwright"
if [ ! -f "$PLAYWRIGHT" ] && [ ! -f "${PLAYWRIGHT}.cmd" ]; then
  echo "playwright is missing under HERMES_DESKTOP_ROOT: $PLAYWRIGHT" >&2
  exit 1
fi
cd "$FORCE_MEDIA_ROOT/avatar_map/desktop/e2e"
exec "$PLAYWRIGHT" test --config playwright.config.ts --reporter=list
