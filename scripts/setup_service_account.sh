#!/usr/bin/env bash
# Set up the service account's home on hydra. Run as that account, on a login
# node (needs outbound HTTPS). Dry run unless --execute; safe to re-run: what
# is already in place is left alone. Full order: docs/service-account.md.
#
#   setup_service_account.sh --account NAME --mail ADDRESS            # dry run
#   setup_service_account.sh --account NAME --mail ADDRESS --execute
#
# Does: uv, Quarto (the version CI uses, checksum verified), a marked block in
# ~/.bashrc, the scheduled checkout (~/whoi-cmip) and the work tree
# (~/whoi-cmip-work), their environments, the notebook filter, and
# ~/.local/bin/wcmip. Deletes nothing (the Quarto download stays in ~/opt).
# Does not: put keys in place, touch the crontab, or write to /proj/cmip6.
# Keys are only checked for existence and mode 600, never read.
set -euo pipefail

QUARTO_VERSION=1.10.19
QUARTO_SHA256=8e38c2b2df6a6dbd369ea16e15acded6894545258d13a02f777f81ad18fd7973
REPO_URL=${REPO_URL:-https://github.com/blongworth/whoi-cmip.git}
PUSH_URL=${PUSH_URL:-git@github.com:blongworth/whoi-cmip.git}
main=$HOME/whoi-cmip
work=$HOME/whoi-cmip-work

account='' mail='' execute=0
while [[ $# -gt 0 ]]; do
  case $1 in
    --account) account=${2:?--account needs a name}; shift 2 ;;
    --mail) mail=${2:?--mail needs an address}; shift 2 ;;
    --execute) execute=1; shift ;;
    *) sed -n '2,7s/^# \{0,1\}//p' "$0"; exit 2 ;;
  esac
done
[[ -n $account && -n $mail ]] || { echo "--account and --mail are required" >&2; exit 2; }
# the address is written into ~/.bashrc: allow only address characters
[[ $mail =~ ^[A-Za-z0-9._+-]+@[A-Za-z0-9.-]+$ ]] || { echo "bad address: $mail" >&2; exit 2; }
[[ $(id -un) == "$account" ]] || { echo "run this as $account (you are $(id -un))" >&2; exit 1; }
umask 002
export PATH="$HOME/.local/bin:$HOME/opt/quarto/bin:$PATH" UV_LINK_MODE=copy

begin="# >>> whoi-cmip >>>"
end="# <<< whoi-cmip <<<"
bashrc_block() {
  cat <<SH
$begin
export PATH="\$HOME/.local/bin:\$HOME/opt/quarto/bin:\$PATH"
export UV_LINK_MODE=copy
export CMIP_NOTIFY_EMAIL="$mail"
umask 002
$end
SH
}

# each step: is it done already, and how to do it
uv_done() { [[ -x ~/.local/bin/uv ]]; }
uv_do() { curl -LsSf https://astral.sh/uv/install.sh | env UV_NO_MODIFY_PATH=1 sh; }

quarto_done() { [[ $(~/opt/quarto/bin/quarto --version) == "$QUARTO_VERSION" ]]; }
quarto_do() {
  local tgz=quarto-$QUARTO_VERSION-linux-amd64.tar.gz
  mkdir -p ~/opt
  curl -fsSL -o ~/opt/"$tgz" \
    "https://github.com/quarto-dev/quarto-cli/releases/download/v$QUARTO_VERSION/$tgz"
  (cd ~/opt && echo "$QUARTO_SHA256  $tgz" | sha256sum -c - && tar -xzf "$tgz")
  ln -sfn "quarto-$QUARTO_VERSION" ~/opt/quarto
}

bashrc_done() { [[ $(sed -n "/^$begin\$/,/^$end\$/p" ~/.bashrc) == "$(bashrc_block)" ]]; }
bashrc_do() {
  local rest=''
  if [[ -f ~/.bashrc ]]; then
    if grep -qxF "$begin" ~/.bashrc && ! grep -qxF "$end" ~/.bashrc; then
      echo ".bashrc has the begin marker but no end marker: fix it by hand" >&2
      return 1
    fi
    cp -p ~/.bashrc ~/.bashrc.before-whoi-cmip
    rest=$(sed "/^$begin\$/,/^$end\$/d" ~/.bashrc)
  fi
  printf '%s\n%s\n' "$rest" "$(bashrc_block)" > ~/.bashrc
}

clone_done() { [[ -e $main/.git ]]; }
clone_do() { git clone "$REPO_URL" "$main"; }

push_done() { [[ $(git -C "$main" remote get-url --push origin) == "$PUSH_URL" ]]; }
push_do() { git -C "$main" remote set-url --push origin "$PUSH_URL"; }

work_done() { [[ -e $work/.git ]]; }
work_do() { git -C "$main" worktree add --detach "$work" origin/main; }

env_main_done() { [[ -x $main/.venv/bin/wcmip ]]; }
env_main_do() { (cd "$main" && uv sync --frozen --all-groups); }
env_work_done() { [[ -x $work/.venv/bin/wcmip ]]; }
env_work_do() { (cd "$work" && uv sync --frozen --all-groups); }

# README, "Notebooks in git"; the work tree shares the clone's config
filter_done() { [[ $(git -C "$main" config filter.nbstripout.required) == true ]]; }
filter_do() {
  git -C "$main" config filter.nbstripout.clean \
    'uv run --no-sync nbstripout --keep-id --extra-keys metadata.language_info'
  git -C "$main" config filter.nbstripout.smudge cat
  git -C "$main" config filter.nbstripout.required true
}

link_done() { [[ $(readlink ~/.local/bin/wcmip) == "$main/.venv/bin/wcmip" ]]; }
link_do() { mkdir -p ~/.local/bin && ln -sfn "$main/.venv/bin/wcmip" ~/.local/bin/wcmip; }

step() {  # step <name> <description>
  if "$1_done" >/dev/null 2>&1; then
    echo "  [done] $2"
  elif [[ $execute == 0 ]]; then
    echo "  [todo] $2"
  else
    echo "  [run]  $2"
    "$1_do"
  fi
}

echo "Setup for $account on $(hostname -s), home $HOME:"
step uv "uv in ~/.local/bin"
step quarto "Quarto $QUARTO_VERSION in ~/opt/quarto"
step bashrc "whoi-cmip block in ~/.bashrc"
step clone "scheduled checkout $main"
step push "push address $PUSH_URL (deploy key)"
step work "work tree $work"
step env_main "environment of $main"
step env_work "environment of $work"
step filter "notebook filter"
step link "wcmip in ~/.local/bin"

echo "By hand (checked, never read):"
key() {
  local mode
  mode=$(stat -c %a "$2" 2>/dev/null || echo missing)
  if [[ $mode == 600 ]]; then echo "  [ok]   $1: $2"; else echo "  [TODO] $1: $2 ($mode, want 600)"; fi
}
key "CDS key" ~/.cdsapirc
key "Earthdata token" ~/.config/earthdata/token
key "GitHub deploy key" ~/.ssh/id_ed25519
grep -qs bashrc ~/.bash_profile ~/.profile ||
  echo "  [TODO] ~/.bash_profile must source ~/.bashrc (sudo -i is a login shell)"
[[ $execute == 1 ]] || echo "DRY RUN: nothing changed (--execute runs the [todo] steps)"
