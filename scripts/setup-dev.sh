#!/usr/bin/env bash
# Create a local virtualenv and install runtime + dev dependencies.
set -euo pipefail
cd "$(dirname "$0")/.."

PYTHON_BIN="${PYTHON_BIN:-python3}"
"$PYTHON_BIN" -m venv .venv
.venv/bin/python -m pip install --upgrade pip
.venv/bin/python -m pip install -r requirements.txt -r requirements-dev.txt

echo "Ready. Run: ./scripts/quality.sh"
