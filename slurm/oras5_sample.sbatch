#!/bin/bash
# ORAS5 extraction estimate (docs/oras5-plan.md step 1). Read-only on the store.
# For one archive per grid/variable it times extraction into node-local scratch,
# records compressed and extracted bytes, and (sampled files) the size and time
# of a NetCDF4 (deflate level 1 + shuffle) copy. Scratch is removed at exit.
#
#   mkdir -p logs runs/$(date +%F)_oras5
#   sbatch --export=ALL,OUT=runs/$(date +%F)_oras5/sample.csv slurm/oras5_sample.sbatch
#
#SBATCH --job-name=oras5-sample
#SBATCH --cpus-per-task=4
#SBATCH --mem=16G
#SBATCH --time=03:00:00
#SBATCH --output=logs/oras5_sample_%j.log
set -euo pipefail
export HDF5_USE_FILE_LOCKING=FALSE

ROOT=/proj/cmip6/data/ocean_reanalysis/ORAS5/oras5/monthly/oras5
OUT=${OUT:?set OUT=runs/<date>_oras5/sample.csv}
cd "${SLURM_SUBMIT_DIR:-.}"
mkdir -p "$(dirname "$OUT")"
scratch=$(mktemp -d "${TMPDIR:-/tmp}/oras5.XXXXXX")
trap 'rm -rf "$scratch"' EXIT
echo "node $(hostname) scratch $scratch"; df -h "$scratch" | tail -1

echo "archive,tgz_bytes,n_files,nc_bytes,extract_s,nc4_files,nc4_src_bytes,nc4_bytes,nc4_s" >"$OUT"
# one archive per grid/variable: the 1995 archive of the first member that has
# one (any year for LSM_r1x1)
for gv in "$ROOT"/*/*/; do
  a=$(find "$gv" -name '*1995*.tar.gz' | sort | head -1)
  [[ -z $a ]] && a=$(find "$gv" -name '*.tar.gz' | sort | head -1)
  [[ -z $a ]] && continue
  d=$scratch/x; rm -rf "$d"; mkdir -p "$d"
  t0=$(date +%s.%N)
  tar -xzf "$a" -C "$d"
  t1=$(date +%s.%N)
  n=$(find "$d" -type f | wc -l)
  nb=$(find "$d" -type f -printf '%s\n' | awk '{s+=$1} END {print s+0}')
  # NetCDF4 copy of the first two files (keeps the estimate short)
  c=0; cs=0; cb=0; t2=$(date +%s.%N)
  while IFS= read -r f; do
    nccopy -4 -d 1 -s "$f" "$f.nc4"
    cs=$((cs + $(stat -c %s "$f"))); cb=$((cb + $(stat -c %s "$f.nc4"))); c=$((c + 1))
  done < <(find "$d" -type f -name '*.nc' | sort | head -2)
  t3=$(date +%s.%N)
  printf '%s,%s,%s,%s,%.1f,%s,%s,%s,%.1f\n' "${a#"$ROOT"/}" "$(stat -c %s "$a")" "$n" "$nb" \
    "$(awk -v a="$t0" -v b="$t1" 'BEGIN {print b - a}')" "$c" "$cs" "$cb" \
    "$(awk -v a="$t2" -v b="$t3" 'BEGIN {print b - a}')" | tee -a "$OUT"
  rm -rf "$d"
done
echo "done"
