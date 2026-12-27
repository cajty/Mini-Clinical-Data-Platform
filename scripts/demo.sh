#!/usr/bin/env bash
# End-to-end demo: pipeline -> research answer -> bad-input rejections -> privacy refusal.
# Uses temp DBs and cleans up the API/demo files on exit. Never prints HMAC keys.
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
if [ -z "${MCDP_HMAC_KEY:-}" ]; then
  export MCDP_HMAC_KEY="demo-only-local-key"
fi

DATA_DIR="$ROOT_DIR/data/coherent-clinical-data-csv"
while [ "$#" -gt 0 ]; do
  case "$1" in
    --data)
      [ "$#" -ge 2 ] || { echo "usage: $0 [--data <dir>]" >&2; exit 2; }
      DATA_DIR="$2"
      shift 2
      ;;
    *)
      echo "usage: $0 [--data <dir>]" >&2
      exit 2
      ;;
  esac
done

if [ ! -d "$DATA_DIR" ]; then
  echo "data folder not found: $DATA_DIR" >&2
  exit 1
fi

TMP_DIR="$(mktemp -d "${TMPDIR:-/tmp}/mcdp-demo.XXXXXX")"
PORT="${MCDP_DEMO_PORT:-18081}"
API_PID=""

stop_api() {
  if [ -n "$API_PID" ] && kill -0 "$API_PID" 2>/dev/null; then
    kill "$API_PID" 2>/dev/null || true
    wait "$API_PID" 2>/dev/null || true
  fi
  API_PID=""
}

cleanup() {
  stop_api
  rm -rf "$TMP_DIR"
}
trap cleanup EXIT INT TERM

start_api() {
  local db_path="$1" log_path="$2"
  MCDP_DB_PATH="$db_path" \
    MCDP_HMAC_KEY="$MCDP_HMAC_KEY" \
    MCDP_MIN_GROUP_SIZE="${MCDP_MIN_GROUP_SIZE:-10}" \
    "$PYTHON" -m uvicorn app.main:app \
      --host 127.0.0.1 --port "$PORT" --workers 1 --no-access-log \
      >"$log_path" 2>&1 &
  API_PID=$!
  for _ in $(seq 1 50); do
    if curl -fsS "http://127.0.0.1:$PORT/health" >/dev/null 2>&1; then
      return 0
    fi
    if ! kill -0 "$API_PID" 2>/dev/null; then
      echo "API failed to start; log:" >&2
      cat "$log_path" >&2
      return 1
    fi
    sleep 0.2
  done
  echo "API did not become ready on port $PORT" >&2
  cat "$log_path" >&2
  return 1
}

request_json() {
  local method="$1" path="$2" data="${3:-}" body="$TMP_DIR/body.json" code
  if [ "$method" = "POST" ]; then
    code="$(curl -sS -o "$body" -w '%{http_code}' -X POST \
      -H 'Content-Type: application/json' -d "$data" \
      "http://127.0.0.1:$PORT$path")"
  else
    code="$(curl -sS -o "$body" -w '%{http_code}' "http://127.0.0.1:$PORT$path")"
  fi
  echo "HTTP $code"
  if [ -s "$body" ]; then
    "$PYTHON" -m json.tool "$body" 2>/dev/null || cat "$body"
    echo
  fi
}

echo "== 1/4 pipeline on $DATA_DIR"
"$ROOT_DIR/scripts/pipeline.sh" --data "$DATA_DIR" --db-path "$TMP_DIR/demo.duckdb"
echo

echo "== 2/4 research answer via the API"
start_api "$TMP_DIR/demo.duckdb" "$TMP_DIR/api-full.log"
request_json GET /api/v1/queries/metformin-hba1c
stop_api
echo

echo "== 3/4 bad-input rejections (synthetic bad fixture)"
"$ROOT_DIR/scripts/pipeline.sh" \
  --data "$ROOT_DIR/api/tests/fixtures/bad" \
  --db-path "$TMP_DIR/bad.duckdb"
echo

echo "== 4/4 privacy refusal (small synthetic fixture below minimum group size)"
"$ROOT_DIR/scripts/pipeline.sh" \
  --data "$ROOT_DIR/api/tests/fixtures/valid" \
  --db-path "$TMP_DIR/small.duckdb" >/dev/null
start_api "$TMP_DIR/small.duckdb" "$TMP_DIR/api-small.log"
request_json GET /api/v1/queries/metformin-hba1c
stop_api
echo

echo "Demo complete."
