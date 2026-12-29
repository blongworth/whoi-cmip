#!/usr/bin/env bash
# Install the scheduled jobs (slurm/schedule.cron) in this account's crontab.
#
#   scripts/schedule.sh             # dry run: checks, then the diff it would make
#   scripts/schedule.sh --install   # write the block (refused if a check fails)
#   scripts/schedule.sh --remove    # take the block out
#
# Run it on the node that runs crond (hydra-l1; scrontab is disabled on hydra),
# from the checkout the jobs should use: the main checkout, on main, with no
# uncommitted changes (jobs run committed code). It owns only its marked block;
# the account's other crontab lines are left alone, and re-running replaces it.
# Moving to another account: --install there, --remove here (docs/runbook-era5t.md).
set -euo pipefail

repo=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd -P)
src=$repo/slurm/schedule.cron
logs=${LOGS:-/proj/cmip6/logs}
group=${CMIP_GROUP:-sg-cmip6-mgr}
begin="# >>> whoi-cmip schedule (scripts/schedule.sh) >>>"
end="# <<< whoi-cmip schedule (scripts/schedule.sh) <<<"

action=${1:-dry}
case $action in
  dry | --install | --remove) ;;
  *) sed -n '2,7s/^# \{0,1\}//p' "$0"; exit 2 ;;
esac

current=$(crontab -l 2>/dev/null || true)
if grep -qxF "$begin" <<<"$current" && ! grep -qxF "$end" <<<"$current"; then
  echo "crontab has the begin marker but no end marker: fix it by hand (crontab -e)" >&2
  exit 1
fi
rest=$(awk -v b="$begin" -v e="$end" '$0 == b {s = 1; next} $0 == e {s = 0; next} !s' <<<"$current")

if [[ $action == --remove ]]; then
  new=$rest
else
  fail=0
  check() {  # check <description> <command...>
    local what=$1; shift
    if "$@" >/dev/null 2>&1; then echo "  [ok]   $what"; else echo "  [FAIL] $what"; fail=1; fi
  }
  in_group() { [[ " $(id -nG) " == *" $1 "* ]]; }
  echo "Checks ($(hostname -s), $repo):"
  check "crond running on this node" pgrep -x crond
  check "not a .worktrees/ checkout" test "${repo/\/.worktrees\//}" == "$repo"
  check "on branch main" test "$(git -C "$repo" branch --show-current)" == main
  check "no uncommitted changes to tracked files" \
    test -z "$(git -C "$repo" status --porcelain --untracked-files=no)"
  check "CMIP_NOTIFY_EMAIL set (failure mail)" test -n "${CMIP_NOTIFY_EMAIL:-}"
  check "account is in group $group (write access to the store)" in_group "$group"
  # without it neither cron's own log nor the job's can be written
  check "log directory $logs exists and is writable" test -d "$logs" -a -w "$logs"
  # permissions only; the file is never read
  check ".cdsapirc in home exists, mode 600" test "$(stat -c %a ~/.cdsapirc 2>/dev/null)" == 600
  block=$(
    echo "$begin"
    echo "# repo: $repo; host: $(hostname -s) (install where crond runs)"
    # the entries: everything after the header paragraph, blank lines dropped
    awk 'f && NF; /^[[:space:]]*$/ {f = 1}' "$src" | sed -e "s|@REPO@|$repo|g" -e "s|@LOGS@|$logs|g" -e "s|@MAIL@|${CMIP_NOTIFY_EMAIL:-}|g"
    echo "$end"
  )
  new=${rest:+$rest$'\n'}$block
fi

if [[ $new == "$current" ]]; then
  echo "no change"
else
  diff -u --label "crontab (now)" --label "crontab (new)" \
    <(printf '%s' "${current:+$current$'\n'}") <(printf '%s' "${new:+$new$'\n'}") || true
fi
if [[ $action == dry ]]; then
  echo "DRY RUN: nothing written (--install or --remove to apply)"
  exit 0
fi
if [[ $action == --install && $fail == 1 ]]; then
  echo "REFUSED: a check failed" >&2
  exit 1
fi
if [[ $new != "$current" ]]; then
  printf '%s\n' "$new" | crontab -
  echo "crontab written"
fi
