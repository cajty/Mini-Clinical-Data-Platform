#!/usr/bin/env bash
# Build/replace the pseudonymized DuckDB file from the four source CSVs.
# Safe rebuild: a temp DB is built and atomically swapped only after success.
# Requires --data <dir>; optional --db-path <path>; MCDP_HMAC_KEY from env or .env.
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

export PYTHONPATH="$ROOT_DIR/api${PYTHONPATH:+:$PYTHONPATH}"
exec "$PYTHON" -m app.ingestion.cli "$@" --reset
