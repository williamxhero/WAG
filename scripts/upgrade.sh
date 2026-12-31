#!/usr/bin/env bash
set -euo pipefail

ROOT=/data/web-access-gateway
NODE="$ROOT/runtime/node/bin/node"
NPM="$ROOT/runtime/node/bin/npm"
usage() {
  echo "Usage: $0 --crawl4ai VERSION | --gateway" >&2
  exit 2
}
case "${1:-}" in
  --crawl4ai)
    [[ -n "${2:-}" ]] || usage
    "$ROOT/runtime/crawl4ai-venv/bin/pip" install --upgrade "crawl4ai==$2"
    PLAYWRIGHT_BROWSERS_PATH="$ROOT/runtime/crawl4ai-browsers" "$ROOT/runtime/crawl4ai-venv/bin/crawl4ai-setup"
    "$ROOT/runtime/crawl4ai-venv/bin/pip" freeze > "$ROOT/config/crawl4ai-requirements.lock"
    sudo systemctl restart web-access-crawl4ai.service
    ;;
  --gateway)
    PATH="$ROOT/runtime/node/bin:$PATH" "$NPM" ci --omit=dev --prefix "$ROOT/runtime/gateway"
    sudo systemctl restart web-access-gateway.service
    ;;
  *) usage ;;
esac
# Fail-closed: a nonzero healthcheck aborts here (set -e), so operators never see
# a green exit over an unhealthy upgrade. This convenience path is not
# transactional; the authoritative staged release with snapshot/restore rollback
# is scripts/deploy.sh (release.py prepare/activate/commit, abort/restore). Use it
# whenever an upgrade must be reversible.
"$ROOT/scripts/healthcheck.sh"
