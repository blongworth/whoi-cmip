#!/bin/bash
# Extract archives into staging: one array task per shard dir
# (scripts/audit/extract_archives.py; ORAS5 plan: docs/archive/oras5-plan.md). Reads the
# store, writes only staging and node-local scratch. Resubmit to resume.
#
#   R=/proj/cmip6/updates/oras5/$(date +%F)_extract; mkdir -p $R
#   ROOT=/proj/cmip6/data/ocean_reanalysis/ORAS5/oras5/monthly/oras5
#   uv run scripts/audit/extract_archives.py shards --root $ROOT > $R/shards.txt
#   N=$(wc -l < $R/shards.txt)
#   sbatch --array=0-$((N - 1))%8 -o /proj/cmip6/logs/%x_%A_%a.out \
#       --export=ALL,ROOT=$ROOT,LOGDIR=$R/extract \
#       slurm/extract_archives.sbatch
# One shard, no array: add SHARD=r1x1/sosaline/opa0 to --export, drop --array.
# SHARDS_FILE=<file>: task i takes line i+1 of the file (a fixed list, safe
# while moves change which dirs still hold archives).
# EXTRA="--no-convert" keeps the archived format; EXTRA="--limit 2" for a test.
#
#SBATCH --job-name=extract_archives
#SBATCH --cpus-per-task=2
#SBATCH --mem=8G
#SBATCH --time=08:00:00
#SBATCH --output=logs/extract_archives_%A_%a.out
set -euo pipefail
umask 002 # group-writable output: maintainers and the service account share it

: "${ROOT:?set ROOT to the archive tree}"
: "${LOGDIR:?set LOGDIR to the log directory}"
: "${STORE:=/proj/cmip6/data}"
: "${STAGING:=/proj/cmip6/tmp/staging}"
: "${SHARD:=}"
export HDF5_USE_FILE_LOCKING=FALSE # VAST/NFS (docs/audit-findings.md)
cd "${SLURM_SUBMIT_DIR:-.}"
if [[ -z $SHARD && -n ${SHARDS_FILE:-} ]]; then
  : "${SLURM_ARRAY_TASK_ID:?SHARDS_FILE needs an array job}"
  SHARD=$(sed -n "$((SLURM_ARRAY_TASK_ID + 1))p" "$SHARDS_FILE")
  [[ -n $SHARD ]] || { echo "no line $((SLURM_ARRAY_TASK_ID + 1)) in $SHARDS_FILE" >&2; exit 1; }
fi
if [[ -n $SHARD ]]; then sel=(--shard "$SHARD"); else
  : "${SLURM_ARRAY_TASK_ID:?submit as an array job, or set SHARD}"
  sel=(--shard-index "$SLURM_ARRAY_TASK_ID")
fi
echo "host=$(hostname) task=${SLURM_ARRAY_TASK_ID:-} shard=${SHARD} root=$ROOT"
df -h "${TMPDIR:-/tmp}" | tail -1
# shellcheck disable=SC2086 # EXTRA is a list of options
uv run --frozen scripts/audit/extract_archives.py extract --root "$ROOT" "${sel[@]}" \
  --store-root "$STORE" --staging-root "$STAGING" --log-dir "$LOGDIR" \
  --execute ${EXTRA:-}
