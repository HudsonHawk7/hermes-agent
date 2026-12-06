#!/usr/bin/env bash
# The Kalshi desk on a phone through the web dashboard (kalshi-phone.spec.ts). The dashboard server runs from THIS
# checkout on an isolated HERMES_HOME made inside KALSHI_PHONE_SANDBOX; never the live install tree, never a live home,
# nothing sent to Kalshi.
#
#   KALSHI_PHONE_PYTHON         interpreter with this checkout's Python dependencies (not under the live install tree)
#   KALSHI_WEB_DIST             a built dashboard SPA (web/ build output; not under the live install tree)
#   KALSHI_PLAYWRIGHT_MODULES   a node_modules holding @playwright/test with Chromium installed (not the live tree's)
#   KALSHI_STANDIN_BASE         http://127.0.0.1:<port>/trade-api/v2   the Kalshi stand-in (not on this branch)
#   KALSHI_STANDIN_SPOT_REST    http://127.0.0.1:<port>/...            its spot price
#   KALSHI_STANDIN_SPOT_STREAM  ws://127.0.0.1:<port>/...              its spot stream
#   KALSHI_PHONE_SANDBOX        sandbox parent (default: S:/ForceAgents/architect/scratch/kalshi-phone/sandboxes)
#   KALSHI_PHONE_PROOF_DIR      pictures, server log, poll rate (default: S:/ForceProof/no-wi/kalshi-phone/<stamp>)
set -euo pipefail

_SCRIPT_DIR="$(cd "$(dirname "$0")" && (pwd -W 2>/dev/null || pwd))"
export KALSHI_PHONE_WT="$(cd "$_SCRIPT_DIR/../../../.." && (pwd -W 2>/dev/null || pwd))"
export KALSHI_PHONE_SANDBOX="${KALSHI_PHONE_SANDBOX:-S:/ForceAgents/architect/scratch/kalshi-phone/sandboxes}"
export KALSHI_PHONE_PROOF_DIR="${KALSHI_PHONE_PROOF_DIR:-S:/ForceProof/no-wi/kalshi-phone/$(date -u +%Y%m%dT%H%M%SZ)}"

_lower() { echo "$1" | tr '[:upper:]' '[:lower:]' | tr '\\' '/'; }
_LIVE_TREE="$(_lower "${LOCALAPPDATA:-C:/Users/$USER/AppData/Local}/hermes")"
_refuse_live() {
  case "$(_lower "$2")" in
    "$_LIVE_TREE"|"$_LIVE_TREE"/*) echo "refusing $1 under the live install tree: $2" >&2; exit 1 ;;
  esac
}
for name in KALSHI_PHONE_PYTHON KALSHI_WEB_DIST KALSHI_PLAYWRIGHT_MODULES KALSHI_STANDIN_BASE KALSHI_STANDIN_SPOT_REST KALSHI_STANDIN_SPOT_STREAM; do
  [ -n "${!name:-}" ] || { echo "$name is required" >&2; exit 1; }
done
_refuse_live KALSHI_PHONE_PYTHON "$KALSHI_PHONE_PYTHON"
_refuse_live KALSHI_WEB_DIST "$KALSHI_WEB_DIST"
_refuse_live KALSHI_PLAYWRIGHT_MODULES "$KALSHI_PLAYWRIGHT_MODULES"
_refuse_live KALSHI_PHONE_SANDBOX "$KALSHI_PHONE_SANDBOX"
[ -f "$KALSHI_PHONE_PYTHON" ] || { echo "no interpreter at $KALSHI_PHONE_PYTHON" >&2; exit 1; }
[ -f "$KALSHI_WEB_DIST/index.html" ] || { echo "no built SPA at $KALSHI_WEB_DIST (index.html missing)" >&2; exit 1; }
case "$KALSHI_STANDIN_BASE $KALSHI_STANDIN_SPOT_REST" in
  *"://127.0.0.1"*"://127.0.0.1"*|*"://localhost"*"://localhost"*) ;;
  *) echo "the stand-in addresses must be on 127.0.0.1 or localhost" >&2; exit 1 ;;
esac

PLAYWRIGHT="$KALSHI_PLAYWRIGHT_MODULES/.bin/playwright"
if [ ! -f "$PLAYWRIGHT" ] && [ ! -f "${PLAYWRIGHT}.cmd" ]; then
  echo "playwright is missing: $PLAYWRIGHT" >&2
  exit 1
fi
export NODE_PATH="$KALSHI_PLAYWRIGHT_MODULES"

# the desk's bundles must be the built ones before a browser opens them
node "$KALSHI_PHONE_WT/plugins/kalshi_desk/desktop/build.mjs" --check

mkdir -p "$KALSHI_PHONE_PROOF_DIR" "$KALSHI_PHONE_SANDBOX"
echo "wt=$KALSHI_PHONE_WT python=$KALSHI_PHONE_PYTHON web=$KALSHI_WEB_DIST out=$KALSHI_PHONE_PROOF_DIR"
cd "$_SCRIPT_DIR"
exec "$PLAYWRIGHT" test --config playwright.config.ts --reporter=list
