#!/usr/bin/env bash
# Attach to (or create) the "cmip" tmux session.
# Wide/tall terminal: one window, main shell on the left, slurm queue (top)
# and logs shell (bottom) stacked on the right.
# Smaller terminal: separate main, slurm, and logs windows.
# The layout is chosen when the session is created, not on later attaches.
# Run from anywhere on an HPC login node. Install once as a symlink:
#   ln -s ~/whoi-cmip/scripts/tmux-cmip.sh ~/.local/bin/tmux-cmip
# Sessions live on one login node: ssh to the same node to find it again.
# CMIP_REPO overrides the repo path (default: the repo holding this script).
set -euo pipefail

S=cmip
REPO=${CMIP_REPO:-$(cd "$(dirname "$(readlink -f "$0")")/.." && pwd)}
MIN_COLS=${MIN_COLS:-80}
MIN_LINES=${MIN_LINES:-20}
WATCH="watch -n 5 'squeue -u \$USER'"

# Inside tmux already: switch to the session instead of nesting one.
attach_session() {
  if [[ -n ${TMUX:-} ]]; then
    exec tmux switch-client -t "$S"
  else
    exec tmux attach -t "$S"
  fi
}

if tmux has-session -t "$S" 2>/dev/null; then
  attach_session
fi

cols=$(tput cols)
lines=$(tput lines)

tmux new-session -d -s "$S" -n main -c "$REPO" -x "$cols" -y "$lines"
main=$(tmux display-message -p -t "$S" '#{pane_id}')

if ((cols >= MIN_COLS && lines >= MIN_LINES)); then
  slurm=$(tmux split-window -h -l 40% -t "$main" -c "$REPO" -P -F '#{pane_id}')
  tmux split-window -v -t "$slurm" -c "$REPO"
  tmux send-keys -t "$slurm" "$WATCH" Enter
  tmux select-pane -t "$main"
else
  slurm=$(tmux new-window -t "$S" -n slurm -c "$REPO" -P -F '#{pane_id}')
  tmux send-keys -t "$slurm" "$WATCH" Enter
  tmux new-window -t "$S" -n logs -c "$REPO"
  tmux select-window -t "$S:main"
fi

attach_session
