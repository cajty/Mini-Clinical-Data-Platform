#!/usr/bin/env bash
# Start the single-process API (one uvicorn worker, no access log).
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "$0")/.." && pwd)"
if [ -f "$ROOT_DIR/.env" ]; then
  set -a
  # shellcheck disable=SC1091
  . "$ROOT_DIR/.env"
  set +a
fi

if [ -x "$ROOT_DIR/.venv/bin/python" ]; then
  PYTHON="$ROOT_DIR/.venv/bin/python"
else
  PYTHON="${PYTHON:-python3}"
fi

PORT="${MCDP_PUBLIC_PORT:-18080}"
export PYTHONPATH="$ROOT_DIR/api${PYTHONPATH:+:$PYTHONPATH}"
exec "$PYTHON" -m uvicorn app.main:app \
  --host 127.0.0.1 \
  --port "$PORT" \
  --workers 1 \
  --no-access-log
