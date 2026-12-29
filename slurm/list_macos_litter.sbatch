#!/bin/bash
# List macOS litter (.DS_Store, AppleDouble ._*) under ROOT. Read-only; delete
# by hand after review. One find per top-level dir, in parallel.
#
#   sbatch -o /proj/cmip6/logs/%x_%j.out \
#       --export=ALL,OUT=/proj/cmip6/updates/audit/$(date +%F)_macos_litter slurm/list_macos_litter.sbatch
#
# Output: $OUT/all.txt (absolute paths, sorted), $OUT/find.err (non-empty =
# list incomplete; job exits 1), per-dir lists in $OUT/parts/.
#
# Inspect, then delete:
#   wc -l $OUT/all.txt; cat $OUT/find.err
#   xargs -d '\n' -a $OUT/all.txt stat -c '%s %U %n' | sort -n | tail  # AppleDouble ~4 KB
#   xargs -d '\n' -a $OUT/all.txt rm -f --
# Rerun with a new OUT to confirm all.txt is empty.
#
# Stop Macs writing .DS_Store on network shares:
#   defaults write com.apple.desktopservices DSDontWriteNetworkStores -bool true
#
# Needs: OUT. Optional: ROOT (default /proj/cmip6/data).
#
#SBATCH --job-name=macos_litter
#SBATCH --cpus-per-task=8
#SBATCH --mem=2G
#SBATCH --time=08:00:00
#SBATCH --output=logs/macos_litter_%j.out

set -euo pipefail
umask 002 # group-writable output: maintainers and the service account share it

: "${OUT:?set OUT}"
ROOT="${ROOT:-/proj/cmip6/data}"
[[ -d "$ROOT" ]] || { echo "no such directory: $ROOT" >&2; exit 1; }
mkdir -p "$OUT/parts"
: > "$OUT/find.err"

# find errors go to find.err (checked below), so ignore exit codes here
find "$ROOT" -mindepth 1 -maxdepth 1 -type f \( -name .DS_Store -o -name '._*' \) \
    > "$OUT/parts/_top" 2>> "$OUT/find.err" || true
# SC2016: the sh -c script is single-quoted on purpose; it expands its own $1/$2
# shellcheck disable=SC2016
find "$ROOT" -mindepth 1 -maxdepth 1 -type d -print0 |
    xargs -0 -P "${SLURM_CPUS_PER_TASK:-8}" -I{} sh -c \
        'find "$1" -type f \( -name .DS_Store -o -name "._*" \) > "$2/parts/$(basename "$1")" 2>> "$2/find.err"' \
        _ {} "$OUT" || true

find "$OUT/parts" -type f -exec cat {} + | sort > "$OUT/all.txt"
echo "files: $(wc -l < "$OUT/all.txt")"
[[ ! -s "$OUT/find.err" ]] || { echo "find errors, list incomplete: $OUT/find.err" >&2; exit 1; }
