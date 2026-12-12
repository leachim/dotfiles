#!/usr/bin/env bash
#
# Regression test for tmux/resurrect-empty-title.patch: a pane whose title is
# empty must be saved and restored in its own working directory. Unpatched
# tmux-resurrect reads its tab-separated lines with `IFS=$'\t' read`, which
# collapses the empty title field and shifts the directory out of place, so the
# pane comes back in $HOME.
#
# Runs on a private tmux server (own socket, no config) and removes it after.

set -u
RESURRECT="${RESURRECT:-$HOME/.tmux/plugins/tmux-resurrect}"
work=$(mktemp -d)
sock="$work/sock"
trap 'tmux -S "$sock" kill-server 2>/dev/null; rm -rf "$work"' EXIT
mkdir -p "$work/save" "$work/panedir"

t() { tmux -S "$sock" "$@"; }
plugin_env() { TMUX="$sock,0,0" "$@"; }  # the plugin's scripts call plain `tmux`

start_server() {
  t -f /dev/null new-session -d -s probe -c "$HOME"
  t set -g @resurrect-dir "$work/save"
}

start_server
t new-session -d -s test -c "$work/panedir"
t select-pane -t test:0.0 -T ""
t new-session -d -s titled -c "$work/panedir"
t select-pane -t titled:0.0 -T "my: title"
plugin_env "$RESURRECT/scripts/save.sh" quiet

saved=$(awk -F'\t' '$1=="pane" && $2=="test" {print $8}' "$work/save/last")
t kill-server; sleep 0.2

start_server
plugin_env "$RESURRECT/scripts/restore.sh" >/dev/null 2>&1
restored=$(t display -p -t test:0.0 '#{pane_current_path}' 2>/dev/null)
title=$(t display -p -t titled:0.0 '#{pane_title}' 2>/dev/null)

fail=0
[ "$saved" = ":$work/panedir" ] ||
  { echo "FAIL save: dir field is '$saved'"; fail=1; }
[ "$restored" = "$work/panedir" ] ||
  { echo "FAIL restore: pane opened in '$restored'"; fail=1; }
[ "$title" = "my: title" ] ||
  { echo "FAIL restore: title is '$title'"; fail=1; }
[ $fail -eq 0 ] && echo "PASS: empty-title pane restored in its directory, titles intact"
exit $fail
