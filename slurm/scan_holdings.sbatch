#!/bin/bash
# Read-only holdings scan: one array task per top-level directory of $ROOT.
#
# Submit with the array size taken from the shard list, e.g.:
#   ROOT=/proj/cmip6/data/cmip6 OUT=/proj/cmip6/updates/audit/$(date +%F)_L4/scan
#   N=$(uv run scripts/audit/scan_holdings.py --root "$ROOT" --list-shards | wc -l)
#   sbatch --array=0-$((N - 1))%20 -o /proj/cmip6/logs/%x_%A_%a.out \
#       --export=ALL,ROOT="$ROOT",OUT="$OUT" \
#       slurm/scan_holdings.sbatch
# Split big dirs over more tasks: SPLIT="CMIP:CMIP/EC-Earth-Consortium" (colon
# separated). Use the same value for --list-shards (one --split per dir) and
# for sbatch --export, so the array size matches the shard list:
#   SPLIT="CMIP:CMIP/EC-Earth-Consortium"; args=(); IFS=: read -ra d <<< "$SPLIT"
#   for x in "${d[@]}"; do args+=(--split "$x"); done
#   N=$(uv run scripts/audit/scan_holdings.py --root "$ROOT" --list-shards "${args[@]}" | wc -l)
#   sbatch --array=0-$((N - 1))%20 --export=ALL,ROOT="$ROOT",OUT="$OUT",SPLIT="$SPLIT" ...
# One nested shard instead (L2/L3), no array: add SHARD=CMIP/NCAR/CESM2 to
#   --export and drop --array.
# Then:
#   uv run scripts/audit/summarize_scan.py --scan "$OUT" --out inventory/ --csv
#
#SBATCH --job-name=scan_holdings
#SBATCH --cpus-per-task=1
#SBATCH --mem=4G
# Longest task so far 2 min 13 s (94 tasks, CMIP6 and non-CMIP6, 2026-11);
# 1 h schedules sooner than the old 12 h and still leaves a wide margin.
#SBATCH --time=01:00:00
#SBATCH --output=logs/scan_holdings_%A_%a.out

set -euo pipefail
umask 002 # group-writable output: maintainers and the service account share it

: "${ROOT:?set ROOT to the tree to scan}"
: "${OUT:?set OUT to the output directory}"
: "${SHARD:=}"
if [[ -z "$SHARD" ]]; then : "${SLURM_ARRAY_TASK_ID:?submit as an array job, or set SHARD}"; fi

cd "${SLURM_SUBMIT_DIR}"
mkdir -p "$OUT"
split=()
if [[ -n "${SPLIT:-}" ]]; then
    IFS=: read -ra dirs <<< "$SPLIT"
    for d in "${dirs[@]}"; do split+=(--split "$d"); done
fi
if [[ -n "$SHARD" ]]; then sel=(--shard "$SHARD"); else sel=(--shard-index "${SLURM_ARRAY_TASK_ID}" ${split[@]+"${split[@]}"}); fi

echo "host=$(hostname) task=${SLURM_ARRAY_TASK_ID:-} shard=${SHARD} root=${ROOT} out=${OUT}"
uv run --frozen scripts/audit/scan_holdings.py --root "$ROOT" --out "$OUT" \
    "${sel[@]}"
