#!/bin/bash
# Query ESGF for the datasets in a problem register (cmip6_issues.py) and
# compare them with the local scan (read-only; writes only under $OUT).
# Queries can take ~40 s each, so a register of ~100 datasets takes about an
# hour. Responses are cached in $OUT: re-submitting after a time limit or a
# failure skips what is done.
#
# Submit from the repo root:
#   A=/proj/cmip6/updates/audit
#   sbatch -o /proj/cmip6/logs/%x_%j.out \
#       --export=ALL,SCAN=$A/<date>_L4/scan,OUT=$A/<date>_esgf_gaps,ISSUES=$A/<date>_repair0/issues.parquet,ISSUE_CLASS=missing \
#       slurm/check_esgf.sbatch
# Optional: ISSUE_CLASS (one or several separated by ":"; default broken and
# missing), SOURCE_IDS (":"-separated), INDEX_URL (default ORNL bridge).
#
#SBATCH --job-name=check_esgf
#SBATCH --cpus-per-task=1
#SBATCH --mem=8G
#SBATCH --time=12:00:00
#SBATCH --output=logs/check_esgf_%j.out

set -euo pipefail
umask 002 # group-writable output: maintainers and the service account share it

: "${SCAN:?set SCAN to the scan dir (holdings_*.parquet)}"
: "${OUT:?set OUT to the output dir}"
: "${ISSUES:?set ISSUES to issues.parquet (cmip6_issues.py)}"
INDEX_URL=${INDEX_URL:-https://esgf-node.ornl.gov/esgf-1-5-bridge}

cd "${SLURM_SUBMIT_DIR}"
mkdir -p "$OUT"

args=(--scan "$SCAN" --out "$OUT" --index-url "$INDEX_URL" --issues "$ISSUES")
IFS=: read -ra classes <<< "${ISSUE_CLASS:-}"
for c in "${classes[@]}"; do args+=(--issue-class "$c"); done
IFS=: read -ra sids <<< "${SOURCE_IDS:-}"
for s in "${sids[@]}"; do args+=(--source-id "$s"); done

echo "host=$(hostname) job=${SLURM_JOB_ID} out=${OUT} classes=${ISSUE_CLASS:-default} sources=${SOURCE_IDS:-all}"
# Fail fast if this node can't reach the index
curl -sS --max-time 30 -o /dev/null "${INDEX_URL}/search?limit=0&format=application%2Fsolr%2Bjson"
uv run --frozen scripts/audit/check_esgf.py "${args[@]}"
