#!/bin/bash
# Weekly update of the ERA5T rolling archive (docs/era5t-plan.md): plan the
# rolling window, fetch, check, install the additions, expire what final ERA5
# now holds, rebuild, check and promote the catalog. Separate from ERA5's job
# (slurm/update_product.sbatch), which is not used here.
#
# MODE=refresh (default; the weekly scheduled run) or MODE=update ("daily" is
# an alias). Both fetch every missing day and month file in the window;
# refresh also re-fetches every month file in the window and one day per
# variable and compares them with the store (compare_refresh.py); files that
# differ get an UNAPPROVED replace plan and the run exits 1.
#
# Fully automated unless something fails (Brett, 2026-12-17): additions are
# installed only if every file passed (auto_install: additions); otherwise
# nothing is installed and moves-add.yaml waits for review. Any failure,
# a refresh difference, an expiry problem, a failed catalog check or a stale
# store exits 1, so Slurm mails the account (--mail-type FAIL); so does the
# time limit. The default STAMP is the ISO week: a resubmit in the same week
# resumes (plan and staged files reused).
#
# EXPIRE=dry (default) or EXPIRE=execute: expire_rolling.py deletes expired
# ERA5T files only with execute (the weekly chain runs with execute).
#
# Writes only:
#   $RUNS/era5t/$STAMP/        plan, fetch manifests, logs, reports, catalog
#   $STAGING/era5t/$STAMP/     downloads
#   the store, under data/era5t only: additions if the move manifest was
#              approved (auto_install: additions and every check passed), and
#              deletions by expire_rolling.py with EXPIRE=execute
#   $CATALOG/live/whoi_era5t.*  after a passing check_catalog.py --previous
#
# Submit from the repo root. The weekly schedule is a self-resubmitting
# chain (CHAIN=1, below), started once from the main checkout on main:
#   sbatch -J era5t-weekly --export=ALL,MODE=refresh,EXPIRE=execute,CHAIN=1 slurm/update_era5t.sbatch
# By hand:
#   mkdir -p logs
#   sbatch --export=ALL,EXPIRE=execute slurm/update_era5t.sbatch
#   sbatch --export=ALL,MODE=update slurm/update_era5t.sbatch   # no refresh
# Resubmit with the same STAMP to resume (the plan is reused).
#
#SBATCH --job-name=update_era5t
#SBATCH --cpus-per-task=4
#SBATCH --mem=8G
#SBATCH --time=12:00:00
#SBATCH --mail-type=FAIL,TIME_LIMIT
#SBATCH --output=logs/update_era5t_%j.out

set -euo pipefail

PRODUCT=era5t
SPEC="manifests/products/era5t.yaml"
FINAL_SPEC="${FINAL_SPEC:-manifests/products/era5.yaml}"
MODE="${MODE:-refresh}"
if [[ $MODE == daily ]]; then MODE=update; fi
EXPIRE="${EXPIRE:-dry}"
STORE="${STORE:-/proj/cmip6/data}"
STAGING="${STAGING:-/proj/cmip6/tmp/staging}"
QUARANTINE="${QUARANTINE:-/proj/cmip6/tmp/quarantine/era5t}"
RUNS="${RUNS:-/proj/cmip6/updates}"
CATALOG="${CATALOG:-/proj/cmip6/catalog}"
CATALOGS_YAML="${CATALOGS_YAML:-manifests/catalogs.yaml}"
WORKERS="${WORKERS:-4}"
# one CDS request per variable and month (queue time, not size, is the limit)
read -r -a download_args <<< "${DOWNLOAD_ARGS---month-requests}"
# stale: newest hourly day older than latency (6) + a week + 3 days
STALE_DAYS="${STALE_DAYS:-16}"
suffix=""
if [[ $MODE == update ]]; then suffix=_update; fi
STAMP="${STAMP:-$(date -u +%G-W%V)$suffix}"
OUTPUT="whoi_${PRODUCT}"

case "$MODE" in update | refresh) ;; *) echo "MODE must be refresh or update" >&2; exit 2 ;; esac
case "$EXPIRE" in dry | execute) ;; *) echo "EXPIRE must be dry or execute" >&2; exit 2 ;; esac

R="$RUNS/$PRODUCT/$STAMP"
S="$STAGING/$PRODUCT/$STAMP"
F="$R/fetch.yaml"

cd "${SLURM_SUBMIT_DIR:-.}"

# CHAIN=1: the weekly schedule without cron (scrontab and crontab are disabled
# on hydra). First thing, submit next Monday's run unless one is pending, so a
# failure or timeout does not break the chain. Stop it with
#   scancel -u $USER -n era5t-weekly -t PENDING
# (chain runs are named era5t-weekly; runs by hand stay update_era5t)
if [[ ${CHAIN:-0} == 1 ]]; then
    if squeue -h -u "$USER" -n era5t-weekly -t PENDING -o %i | grep -q .; then
        echo "chain: a run is already pending; not submitting another"
    else
        env -u STAMP -u DOWNLOAD_ARGS sbatch -J era5t-weekly --begin="$(date -d 'next monday 06:00' +%FT%T)" \
            --export=ALL,MODE="$MODE",EXPIRE="$EXPIRE",CHAIN=1 slurm/update_era5t.sbatch
    fi
    # scheduled runs use committed code on main only
    branch=$(git rev-parse --abbrev-ref HEAD)
    if [[ $branch != main ]] || ! git diff --quiet HEAD -- src scripts slurm manifests; then
        echo "chain: checkout $PWD is on '$branch' or has local changes; not running" >&2
        exit 1
    fi
fi

mkdir -p "$R"
export HDF5_USE_FILE_LOCKING=FALSE
py() { uv run --frozen "$@"; }
echo "host=$(hostname) job=${SLURM_JOB_ID:-none} mode=$MODE expire=$EXPIRE run=$R"
rc=0

# 1. plan the rolling window (reused on resubmit)
if [[ ! -f "$F" ]]; then
    refresh=()
    [[ $MODE == refresh ]] && refresh=(--refresh)
    py scripts/plan_product.py --product "$SPEC" --store-root "$STORE" \
        --out "$R/plan" --fetch-out "$F" --check-expver \
        --reference-product "$FINAL_SPEC" "${refresh[@]}"
fi
n_items=$(grep -c '^- url:' "$F" || true)
echo "== $n_items files planned ($F)"

# 2. download; edge days the CDS doesn't serve yet are not_yet_available
dl_rc=0
if ((n_items > 0)); then
    py scripts/download_product.py --fetch "$F" --staging-root "$S" \
        --log "$R/download.parquet" --workers "$WORKERS" --execute \
        "${download_args[@]}" || dl_rc=$?
fi
((dl_rc == 0)) || rc=1

# 3. additions: auto-approved only if auto_install: additions and all passed
installed=0
if ((n_items > 0)); then
    py scripts/plan_moves.py install --fetch "$F" --staging-root "$S" \
        --store-root "$STORE" --download-log "$R/download.parquet" \
        --auto-approve --out "$R/moves-add.yaml"
    if grep -q '^approved_by: auto' "$R/moves-add.yaml"; then
        py scripts/apply_moves.py --manifest "$R/moves-add.yaml" \
            --log "$R/moves-add.jsonl" --execute
        installed=1
    fi
fi

# 4. replacements (never applied here): refresh -> the files that differ;
#    daily -> present files with an expver not accepted (rare)
replace_fetch="$F"
if [[ $MODE == refresh ]] && ((n_items > 0)); then
    py scripts/compare_refresh.py --fetch "$F" --staging-root "$S" \
        --store-root "$STORE" --out "$R/refresh" \
        --differs-out "$R/fetch-differs.yaml" || rc=1
    replace_fetch="$R/fetch-differs.yaml"
fi
if ((n_items > 0)); then
    py scripts/plan_moves.py replace --fetch "$replace_fetch" --staging-root "$S" \
        --store-root "$STORE" --quarantine-root "$QUARANTINE" \
        --out "$R/moves-replace.yaml"
fi

# 5. expire: before the window and held as final by ERA5
expire_args=()
[[ $EXPIRE == execute ]] && expire_args=(--execute)
py scripts/expire_rolling.py --product "$SPEC" --final "$FINAL_SPEC" \
    --store-root "$STORE" --out "$R/expire" --log "$R/expire.jsonl" \
    "${expire_args[@]}" || rc=1
deleted=0
[[ -f "$R/expire.jsonl" ]] && deleted=$(wc -l < "$R/expire.jsonl")

# 6. catalog: rebuild if anything changed, check against live, promote
promoted=0
if ((installed || deleted)); then
    py scripts/build_catalog.py --manifest "$CATALOGS_YAML" --product "$PRODUCT" \
        --include-disabled --out "$R/catalog" --jobs "${SLURM_CPUS_PER_TASK:-1}"
    mkdir -p "$R/catalog/checks"
    prev=()
    [[ -f "$CATALOG/live/$OUTPUT.json" ]] && prev=(--previous "$CATALOG/live/$OUTPUT.json")
    if py scripts/check_catalog.py --catalog "$R/catalog/$OUTPUT.json" "${prev[@]}" \
        --products "$CATALOGS_YAML" --report "$R/catalog/checks/$OUTPUT.json"; then
        if [[ -f "$CATALOG/live/$OUTPUT.json" ]]; then
            mkdir -p "$R/catalog/live-before"
            for f in "$CATALOG/live/$OUTPUT".csv "$CATALOG/live/${OUTPUT}"_invalid.parquet \
                "$CATALOG/live/$OUTPUT".json; do
                if [[ -f "$f" ]]; then cp -p "$f" "$R/catalog/live-before/"; fi
            done
            # the window moves: allow the dataset count to change
            if py scripts/promote_catalog.py --name "$OUTPUT" --next "$R/catalog" \
                --live "$CATALOG/live" --report "$R/catalog/checks/$OUTPUT.json" \
                --allow-drop --execute; then
                promoted=1
            else
                echo "promote_catalog refused: live catalog left as it was" >&2
                rc=1
            fi
        else
            echo "no live $OUTPUT yet: first promotion is by hand (T3)" >&2
        fi
    else
        echo "check_catalog failed: live catalog left as it was" >&2
        rc=1
    fi
fi

# 7. freshness: the newest hourly day on the store
newest=$(py python - "$SPEC" "$STORE" <<'EOF'
import sys
from datetime import date
from whoi_cmip import cds
from whoi_cmip.manifest import ProductManifest, load
m = load(sys.argv[1], ProductManifest)
days = [f["period"] for f in cds.rolling_files(m, sys.argv[2])
        if f["known"] and f["period"] and len(f["period"]) == 10]
print(max(days) if days else "none")
EOF
)
stale=0
limit=$(date -u -d "-${STALE_DAYS} days" +%F)
if [[ $newest == none || $newest < $limit ]]; then stale=1; rc=1; fi

# 8. report
{
    echo "# Update $PRODUCT $STAMP ($MODE)"
    echo
    echo "- run: \`$R\`, staging: \`$S\`"
    echo "- files planned: $n_items (plan: \`$R/plan.md\`)"
    echo "- download exit code: $dl_rc (log: \`$R/download.parquet\`)"
    if [[ -f "$R/moves-add.yaml" ]]; then
        if ((installed)); then
            echo "- additions: installed (\`$R/moves-add.yaml\`)"
        else
            echo "- additions: NOT approved; review \`$R/moves-add.yaml\`"
        fi
    fi
    if [[ -f "$R/refresh.md" ]]; then
        echo "- refresh compare: \`$R/refresh.md\`"
    fi
    if [[ -f "$R/moves-replace.yaml" ]]; then
        n_rep=$(grep -c '^- src:' "$R/moves-replace.yaml" || true)
        echo "- replacement moves waiting for review: $n_rep (\`$R/moves-replace.yaml\`)"
    fi
    echo "- expiry ($EXPIRE): $deleted deleted (\`$R/expire.md\`)"
    echo "- catalog promoted: $promoted"
    echo "- newest hourly day on the store: $newest$( ((stale)) && echo ' **STALE**')"
} > "$R/report.md"
cat "$R/report.md"
exit "$rc"
