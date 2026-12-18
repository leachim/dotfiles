#!/usr/bin/env bash
#
# The daily unattended script/update, run by the launchd agent install.sh
# loads. Nothing can ask for a password here: an update that needs sudo is
# skipped (see upgrade_casks_unattended in script/update) and sent to Pushover
# as a notification of its own, naming the app and the command to run by hand.
# Failed steps are sent as one notification, the other warnings (an app behind
# its cask, a newer tmux, ...) as another. Everything still open is sent again
# every day, until it is dealt with.
# A version out for less than a day ("grace period", see warn_behind in
# script/update) is only logged: the app's own updater may still catch up.

cd "$(dirname "$0")"/../.. || exit 1
root=$(pwd -P)
state=$HOME/.local/state/dotfiles-update
mkdir -p "$state"

# launchd starts with PATH=/usr/bin:/bin:/usr/sbin:/sbin
. "$HOME/.profile" >/dev/null 2>&1
eval "$(/opt/homebrew/bin/brew shellenv 2>/dev/null)"
for dir in "$HOME/.cargo/bin" "$HOME/.opencode/bin" "$HOME/.local/bin"; do
  [ -d "$dir" ] && PATH="$dir:$PATH"
done
export PATH

echo "=== $(date '+%F %T') dotfiles update"

# After waking the Mac the network can take a while: wait up to 10 minutes
for _ in $(seq 30); do
  curl -fsS -o /dev/null --max-time 10 https://github.com && break
  sleep 20
done

report=$state/report
rm -f "$report"
DOTFILES_UNATTENDED=1 DOTFILES_REPORT=$report ./script/update </dev/null
rc=$?
if [ "$rc" -ne 0 ] && [ ! -s "$report" ]; then
  echo "failed: script/update (exit $rc, before its report)" > "$report"
fi

failures=() others=()
while IFS= read -r line; do
  case "$line" in
    ''|*", grace period)") ;;
    "needs sudo: "*) "$root/bin/push-notify" "$line" "dotfiles update" ;;
    "failed: "*) failures+=("${line#failed: }") ;;
    *) others+=("$line") ;;
  esac
done < <(sort -u "$report" 2>/dev/null)
if [ ${#failures[@]} -gt 0 ]; then
  names=$(printf '%s, ' "${failures[@]}")
  "$root/bin/push-notify" "update failed: ${names%, } (log: ~/Library/Logs/dotfiles-update.log)" \
    "dotfiles update"
fi
if [ ${#others[@]} -gt 0 ]; then
  "$root/bin/push-notify" "$(printf '%s\n' "${others[@]}")" "dotfiles update"
fi

echo "=== $(date '+%F %T') done (exit $rc)"
exit "$rc"
