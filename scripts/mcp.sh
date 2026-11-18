#!/usr/bin/env bash
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
python3 "$ROOT/scripts/setup_runtime.py" >&2
export PYTHONPATH="$ROOT${PYTHONPATH:+:$PYTHONPATH}"
export ONBOARDING_DATA_DIR="${ONBOARDING_DATA_DIR:-$ROOT/data}"
exec "$ROOT/.venv/bin/python" "$ROOT/mcp/server.py"
