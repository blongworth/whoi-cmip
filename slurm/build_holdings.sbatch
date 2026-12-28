#!/bin/bash
# Build the store inventory (whoi_holdings.json: files and TB per non-CMIP6
# product, for the site's Products and Store contents pages) from holdings
# scans, and compare it with the one in catalog/live. Usually submitted by
# scripts/submit_holdings_build.sh after its scan arrays; by hand, with the
# scan_<tree> dirs already in OUT:
#
#   sbatch --export=ALL,OUT=/proj/cmip6/updates/audit/<date>_holdings slurm/build_holdings.sbatch
#
# Writes $OUT/whoi_holdings.json and $OUT/inventory/ (inventory.md,
# holdings_changes.md against live, duplicates, owners). Promotes nothing:
# review, then copy into live (docs/audit-runbook.md, "8c. Store inventory").
#
#SBATCH --job-name=cmip-holdings
#SBATCH --cpus-per-task=2
#SBATCH --mem=8G
#SBATCH --time=00:30:00
#SBATCH --output=logs/holdings_%j.log
set -euo pipefail
umask 002 # group-writable output: maintainers and the service account share it

: "${OUT:?set OUT to the run directory (holds the scan_<tree> dirs)}"
cd "${SLURM_SUBMIT_DIR:-.}"

L=${LIVE:-/proj/cmip6/catalog/live}
scans=()
for d in "$OUT"/scan_*/; do
  [[ -d $d ]] && scans+=(--scan "${d%/}")
done
[[ ${#scans[@]} -gt 0 ]] || { echo "no scan_* dirs in $OUT" >&2; exit 1; }
prev=()
if [[ -f $L/whoi_holdings.json ]]; then
  prev=(--previous "$L/whoi_holdings.json")
else
  echo "no $L/whoi_holdings.json: nothing to compare with" >&2
fi

uv run --frozen scripts/summarize_other.py "${scans[@]}" --depth era5=3 \
  --out "$OUT/inventory" --products manifests/catalogs.yaml \
  --site-json "$OUT/whoi_holdings.json" "${prev[@]}"
echo "built $OUT/whoi_holdings.json; review $OUT/inventory/holdings_changes.md"
