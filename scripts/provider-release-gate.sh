#!/usr/bin/env bash
set -euo pipefail
ROOT="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
exec "${WAG_NODE:-node}" "$ROOT/scripts/provider-release-gate.mjs"
