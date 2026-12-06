#!/usr/bin/env bash
# Kalshi desk pane proof through Desktop's own harness, from a NON-live hermes-agent checkout, on an isolated
# HERMES_HOME. Never the live install tree, never a live profile, nothing sent to Kalshi.
#
#   HERMES_DESKTOP_ROOT    apps/desktop of a hermes-agent checkout that is NOT %LOCALAPPDATA%\hermes\hermes-agent
#                          (its dist/ must be built: `pnpm run build`). Required.
#   KALSHI_PROOF_WT        the Force_2.1 checkout whose kalshi package is under test (default: this one).
#   KALSHI_LEG             a label for the receipts folder (default: head).
#   KALSHI_PROOF_DIR       receipts folder (default: S:/ForceProof/no-wi/t_e20f8100/<leg>).
#   HERMES_E2E_CORE_ROOT   sandbox parent (default: S:/ForceAgents/architect/scratch/t_e20f8100/sandboxes).
#   HERMES_DESKTOP_PYTHON  the gateway interpreter; resolved from the live Desktop's install record when unset
#                          (an interpreter only: the backend code runs from HERMES_DESKTOP_ROOT's checkout).
set -euo pipefail
unset ELECTRON_RUN_AS_NODE

_SCRIPT_DIR="$(cd "$(dirname "$0")" && (pwd -W 2>/dev/null || pwd))"
_MEDIA="$(cd "$_SCRIPT_DIR/../../.." && (pwd -W 2>/dev/null || pwd))"
export KALSHI_PROOF_WT="${KALSHI_PROOF_WT:-$(cd "$_MEDIA/../.." && (pwd -W 2>/dev/null || pwd))}"
export KALSHI_LEG="${KALSHI_LEG:-head}"
export KALSHI_PROOF_DIR="${KALSHI_PROOF_DIR:-S:/ForceProof/no-wi/t_e20f8100/$KALSHI_LEG}"
export HERMES_E2E_CORE_ROOT="${HERMES_E2E_CORE_ROOT:-S:/ForceAgents/architect/scratch/t_e20f8100/sandboxes}"

if [ -z "${HERMES_DESKTOP_ROOT:-}" ]; then
  echo "HERMES_DESKTOP_ROOT is required: apps/desktop of a non-live hermes-agent checkout with dist/ built" >&2
  exit 1
fi
_LIVE_TREE="$(cd "${LOCALAPPDATA:-C:/Users/$USER/AppData/Local}/hermes/hermes-agent" 2>/dev/null && (pwd -W 2>/dev/null || pwd) || true)"
_DESKTOP_W="$(cd "$HERMES_DESKTOP_ROOT" && (pwd -W 2>/dev/null || pwd))"
case "$(echo "$_DESKTOP_W" | tr '[:upper:]' '[:lower:]' | tr '\\' '/')" in
  "$(echo "$_LIVE_TREE" | tr '[:upper:]' '[:lower:]' | tr '\\' '/')"/*)
    echo "refusing to run from the live install tree: $HERMES_DESKTOP_ROOT" >&2
    exit 1 ;;
esac
if [ ! -f "$HERMES_DESKTOP_ROOT/dist/electron-main.mjs" ]; then
  echo "Desktop dist is not built under $HERMES_DESKTOP_ROOT (run pnpm run build there)" >&2
  exit 1
fi

# The gateway interpreter: the live Desktop's recorded pm environment (facts.json), an interpreter only.
_RESOLVER="$_MEDIA/avatar_map/desktop/e2e/resolve_desktop_python.py"
if [ -n "${HERMES_DESKTOP_PYTHON:-}" ]; then
  [ -f "$HERMES_DESKTOP_PYTHON" ] || { echo "Desktop interpreter is missing: $HERMES_DESKTOP_PYTHON" >&2; exit 1; }
else
  _LIVE_DESKTOP="$_LIVE_TREE/apps/desktop"
  BOOTSTRAP_PY=""
  for cand in "$_LIVE_TREE/venv/Scripts/python.exe" "$_LIVE_TREE/venv/bin/python"; do
    if [ -f "$cand" ]; then BOOTSTRAP_PY="$cand"; break; fi
  done
  [ -n "$BOOTSTRAP_PY" ] || BOOTSTRAP_PY="$(command -v python || command -v python3 || true)"
  [ -n "$BOOTSTRAP_PY" ] || { echo "no python to read the install record" >&2; exit 1; }
  export HERMES_DESKTOP_PYTHON="$(HERMES_DESKTOP_ROOT="$_LIVE_DESKTOP" "$BOOTSTRAP_PY" -B "$_RESOLVER")"
fi
export HERMES_E2E_PYTHON="$HERMES_DESKTOP_PYTHON"

export HERMES_DISABLE_LAZY_INSTALLS=1
export PYTHONPATH="$_MEDIA/avatar_map/desktop/e2e/snowballstemmer-stub${PYTHONPATH:+:$PYTHONPATH}"
export NODE_PATH="${NODE_PATH:-$HERMES_DESKTOP_ROOT/node_modules}"
PLAYWRIGHT="$HERMES_DESKTOP_ROOT/node_modules/.bin/playwright"
if [ ! -f "$PLAYWRIGHT" ] && [ ! -f "${PLAYWRIGHT}.cmd" ]; then
  echo "playwright is missing under HERMES_DESKTOP_ROOT: $PLAYWRIGHT" >&2
  exit 1
fi
mkdir -p "$KALSHI_PROOF_DIR"
echo "leg=$KALSHI_LEG wt=$KALSHI_PROOF_WT desktop=$HERMES_DESKTOP_ROOT python=$HERMES_DESKTOP_PYTHON out=$KALSHI_PROOF_DIR"
cd "$_SCRIPT_DIR"
exec "$PLAYWRIGHT" test --config playwright.config.ts --reporter=list
