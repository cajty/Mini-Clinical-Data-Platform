#!/usr/bin/env bash
# Dev-only helper: run codeSkeleton check against .skel.json.
# Not part of quality.sh, runtime dependencies, or submission setup.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
SKEL_CLI="${SKEL_CLI:-$ROOT/../codeSkeleton/packages/cli/dist/index.js}"

if [[ ! -f "$SKEL_CLI" ]]; then
  echo "skel CLI not found: $SKEL_CLI" >&2
  echo "Set SKEL_CLI=/path/to/codeSkeleton/packages/cli/dist/index.js" >&2
  exit 2
fi

cd "$ROOT"
exec node "$SKEL_CLI" "${@:-check}"
