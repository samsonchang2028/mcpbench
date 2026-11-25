#!/bin/sh
# T037: preregistered analysis of the T034 campaign (docs/benchmark/PREREGISTRATION.md §6).
# Export (schema v2) then recompute every table from rows; never overwrites outputs.
set -eu
ROOT=$(cd "$(dirname "$0")/../.." && pwd)
PY="$ROOT/.venv/bin/python"
STAMP=$(date -u +%Y%m%d-%H%M)
EXPORT="$ROOT/artifacts/exports/t034-v1-$STAMP"
OUT="$ROOT/artifacts/analysis/t034-v1-$STAMP"
cd "$ROOT"
PYTHONPATH="$ROOT" "$PY" -m eval.export.campaign --manifest docs/benchmark/campaign/t034-v1.json \
    --artifacts artifacts/private/t034-runs/attempts --out "$EXPORT"
PYTHONPATH="$ROOT" "$PY" -m analysis run --export "$EXPORT/attempts.v2.json" \
    --protocol contracts/retrieval/v1/protocol.json --seed 20261124 --resamples 10000 --out "$OUT"
echo "export=$EXPORT analysis=$OUT"
