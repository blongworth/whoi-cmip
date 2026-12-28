#!/usr/bin/env bash
# Rebuild the store inventory (whoi_holdings.json) for the site: one read-only
# scan array per non-CMIP6 tree (slurm/scan_holdings.sbatch, stat only, no
# file opens), then slurm/build_holdings.sbatch once every scan succeeds.
# Run from the repo root on HPC:
#
#   scripts/submit_holdings_build.sh                     # all trees
#   TREES="era5 era5t" scripts/submit_holdings_build.sh  # a test run
#
# Output in OUT (default
# /proj/cmip6/updates/audit/<date>_holdings): scan_<tree>/, inventory/,
# whoi_holdings.json. Nothing is promoted: review and copy into live by hand
# (docs/audit-runbook.md, "8c. Store inventory"). cmip6 is never scanned
# (catalogued; far too big to walk). Failure mail goes to $CMIP_NOTIFY_EMAIL.
set -euo pipefail

cd "$(dirname "$0")/.."
D=${DATA:-/proj/cmip6/data}
RUNS=${RUNS:-/proj/cmip6/updates}
LOGS=${LOGS:-/proj/cmip6/logs}
OUT=${OUT:-$RUNS/audit/$(date +%F)_holdings}
TREES=${TREES:-era5 era5t reanalysis ocean_reanalysis cmems prism cesm}
umask 002
mkdir -p "$LOGS" "$OUT"

mail=()
if [[ -n ${CMIP_NOTIFY_EMAIL:-} ]]; then
  mail=(--mail-type=FAIL --mail-user="$CMIP_NOTIFY_EMAIL")
else
  echo "warning: CMIP_NOTIFY_EMAIL is not set; failures will not be mailed" >&2
fi

jobs=()
for t in $TREES; do
  [[ $t != cmip6 ]] || { echo "refusing to scan $D/cmip6" >&2; exit 1; }
  [[ -d $D/$t ]] || { echo "no tree $D/$t" >&2; exit 1; }
  # era5: one shard per product, so no task walks all of reanalysis
  split=
  if [[ $t == era5 ]]; then
    split=reanalysis:reanalysis/single-levels:reanalysis/pressure-levels
  fi
  args=()
  IFS=: read -ra dirs <<< "$split"
  for x in "${dirs[@]}"; do args+=(--split "$x"); done
  n=$(uv run --frozen scripts/audit/scan_holdings.py --root "$D/$t" --list-shards \
    "${args[@]}" | wc -l)
  [[ $n -gt 0 ]] || { echo "no shards in $D/$t" >&2; exit 1; }
  j=$(sbatch --parsable "${mail[@]}" --output="$LOGS/%x_%A_%a.out" --array=0-$((n - 1))%20 \
    "--export=ALL,ROOT=$D/$t,OUT=$OUT/scan_$t,SPLIT=$split" \
    slurm/scan_holdings.sbatch)
  echo "$t: $n shards, job $j"
  jobs+=("$j")
done

dep=$(IFS=:; echo "${jobs[*]}")
j=$(sbatch --parsable "${mail[@]}" --output="$LOGS/%x_%j.out" --dependency=afterok:"$dep" \
  --export=ALL,OUT="$OUT" slurm/build_holdings.sbatch)
echo "build: job $j (after $dep); output in $OUT"
