#!/usr/bin/env bash
# Dev-only: create missing project skeleton files from .skel.json via codeSkeleton.
# With no args, only files missing on disk are generated (never rewrites existing ones).
# Explicit args (e.g. --dry-run, --force, or file paths) are passed to `skel generate`.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
SKEL_CLI="${SKEL_CLI:-$ROOT/../codeSkeleton/packages/cli/dist/index.js}"

if [[ ! -f "$SKEL_CLI" ]]; then
  echo "skel CLI not found: $SKEL_CLI" >&2
  echo "Set SKEL_CLI=/path/to/codeSkeleton/packages/cli/dist/index.js" >&2
  exit 2
fi

cd "$ROOT"

if [[ $# -gt 0 ]]; then
  exec node "$SKEL_CLI" generate "$@"
fi

mapfile -t MISSING < <(python3 - <<'PY'
import json
from pathlib import Path
contract = json.loads(Path(".skel.json").read_text())
for path in sorted(contract.get("files", {})):
    if not Path(path).exists():
        print(path)
PY
)

if [[ ${#MISSING[@]} -eq 0 ]]; then
  echo "All .skel.json skeleton files already exist. Nothing to create."
  exit 0
fi

exec node "$SKEL_CLI" generate "${MISSING[@]}"
