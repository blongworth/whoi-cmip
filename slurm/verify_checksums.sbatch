#!/bin/bash
# sha256 of a candidate set (read-only). Select candidates first:
#   uv run scripts/audit/verify_checksums.py select --scan scan/ --ncinfo ncinfo/ \
#       --esgf esgf/esgf_compare.parquet --out $C/candidates.parquet
# Then, with C=/proj/cmip6/updates/audit/<date>_checksums:
#   N=10
#   sbatch --array=0-$((N - 1))%10 -o /proj/cmip6/logs/%x_%A_%a.out \
#       --export=ALL,CANDIDATES=$C/candidates.parquet,OUT=$C,N=$N \
#       slurm/verify_checksums.sbatch
#
#SBATCH --job-name=verify_checksums
#SBATCH --cpus-per-task=1
#SBATCH --mem=2G
#SBATCH --time=24:00:00
#SBATCH --output=logs/verify_checksums_%A_%a.out

set -euo pipefail
umask 002 # group-writable output: maintainers and the service account share it

: "${CANDIDATES:?set CANDIDATES to candidates.parquet}"
: "${OUT:?set OUT to the output directory}"
: "${N:?set N to the array size}"
: "${SLURM_ARRAY_TASK_ID:?submit as an array job}"

cd "${SLURM_SUBMIT_DIR}"
mkdir -p "$OUT"
echo "host=$(hostname) task=${SLURM_ARRAY_TASK_ID}/${N}"
uv run --frozen scripts/audit/verify_checksums.py hash --candidates "$CANDIDATES" \
    --out "$OUT" --n-shards "$N" --shard-index "${SLURM_ARRAY_TASK_ID}"
