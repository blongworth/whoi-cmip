#!/bin/bash
# Download the redownload actions of a repairs manifest into staging (one job;
# files in sequence). Use for downloads over ~5 GB. Smaller ones run
# interactively on a login node (tmux). Never writes to the store; installing
# is a reviewed move afterwards (plan_moves.py repairs, apply_moves.py).
#
# Dry run first on the login node, then submit from the repo root:
#   sbatch -o /proj/cmip6/logs/%x_%j.out \
#       --export=ALL,REPAIRS=manifests/repairs/<date>.yaml,STAGING=/proj/cmip6/tmp/staging,LOG=/proj/cmip6/updates/cmip6/<date>_esgf/download.parquet \
#       slurm/download_esgf.sbatch
# Optional: TIMEOUT (read timeout, seconds; default 300). THREDDS NCSS subsets
# (HYCOM) build the file before sending: use e.g. TIMEOUT=1800.
# Re-submitting resumes interrupted files (.part) and skips finished ones, so a
# job that hits its time limit can simply be submitted again.
#
#SBATCH --job-name=download_esgf
#SBATCH --cpus-per-task=1
#SBATCH --mem=4G
#SBATCH --time=12:00:00
#SBATCH --output=logs/download_esgf_%j.out

set -euo pipefail
umask 002 # group-writable output: maintainers and the service account share it

: "${REPAIRS:?set REPAIRS to the repairs manifest (plan_repairs.py)}"
: "${STAGING:?set STAGING to the staging root}"
: "${LOG:?set LOG to the download log parquet}"

cd "${SLURM_SUBMIT_DIR}"
mkdir -p "$(dirname "$LOG")"

echo "host=$(hostname) job=${SLURM_JOB_ID} repairs=${REPAIRS} staging=${STAGING}"
# Fail fast if this node has no route to the data nodes (compute nodes may
# not): passes if any URL of the first item (url, then mirrors) answers. Only
# checks reachability: a 404 here is reported per file. A host that times out
# is skipped by the downloader in favour of the mirrors.
mapfile -t first_urls < <(uv run --frozen python - "$REPAIRS" <<'EOF'
import sys, yaml
for a in yaml.safe_load(open(sys.argv[1]))["actions"]:
    if a.get("action") == "redownload" and a.get("url"):
        print("\n".join([a["url"], *(a.get("mirrors") or [])]))
        break
EOF
)
if (( ${#first_urls[@]} )); then
    ok=0
    for u in "${first_urls[@]}"; do
        if curl -sSI --max-time 30 -o /dev/null "$u"; then ok=1; break; fi
        echo "unreachable: $u" >&2
    done
    (( ok )) || { echo "no URL of the first item is reachable from $(hostname)" >&2; exit 1; }
fi
uv run --frozen scripts/audit/download_esgf.py --repairs "$REPAIRS" \
    --staging-root "$STAGING" --log "$LOG" --execute \
    ${TIMEOUT:+--timeout "$TIMEOUT"}
