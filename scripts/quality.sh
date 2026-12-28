#!/usr/bin/env bash
# Code-quality gate: tests + pylint (duplication) + radon + vulture + import-linter.
set -euo pipefail
cd "$(dirname "$0")/.."

if [ -x .venv/bin/python ]; then
  PYTHON=.venv/bin/python
  BIN_DIR=.venv/bin
else
  PYTHON="${PYTHON:-python3}"
  BIN_DIR="$(dirname "$(command -v "$PYTHON")")"
fi

echo "== pytest"
"$PYTHON" -m pytest -q api/tests

echo "== pylint (duplicate-code)"
"$PYTHON" -m pylint api/app

echo "== radon (cyclomatic complexity)"
RADON_JSON="$("$PYTHON" -m radon cc api/app -j)"
printf '%s' "$RADON_JSON" | "$PYTHON" -c '
import collections
import json
import sys

data = json.load(sys.stdin)
blocks = [
    block
    for file_blocks in data.values()
    if isinstance(file_blocks, list)
    for block in file_blocks
    if isinstance(block, dict) and isinstance(block.get("complexity"), (int, float))
]
all_blocks = list(blocks)

def collect_closures(block):
    for child in block.get("closures", []):
        if isinstance(child, dict) and isinstance(child.get("complexity"), (int, float)):
            all_blocks.append(child)
            collect_closures(child)

for block in blocks:
    collect_closures(block)
ranks = collections.Counter(str(block.get("rank", "?")) for block in blocks)
print(
    "radon check:",
    f"{len(blocks)} blocks (+{len(all_blocks) - len(blocks)} closures); max complexity",
    max((block["complexity"] for block in all_blocks), default=0),
    "; ranks",
    " ".join(f"{rank}:{ranks[rank]}" for rank in sorted(ranks)),
)
bad = [block for block in all_blocks if block["complexity"] > 10]
for block in bad:
    name = block.get("name", "?")
    filename = block.get("filename", "?")
    lineno = block.get("lineno", "?")
    complexity = block["complexity"]
    print(f"  COMPLEXITY {complexity} > 10: {name} ({filename}:{lineno})")
if bad:
    sys.exit(1)
'
"$PYTHON" -m radon cc api/app -s -a

echo "== vulture (dead code, confidence >= 80)"
"$PYTHON" -m vulture api/app --min-confidence 80

echo "== import-linter (dependency direction)"
if [ -x "$BIN_DIR/lint-imports" ]; then
  PYTHONPATH=api "$BIN_DIR/lint-imports" --no-logo
else
  PYTHONPATH=api python3 -m importlinter.cli lint-imports --no-logo
fi

echo "All quality checks passed."
