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
# A hung command would keep this run going for good, and launchd starts no
# next one meanwhile: stop the whole run after 3 hours. GNU timeout (Homebrew
# coreutils) signals the command's whole process group, brew and all.
limit=()
for t in timeout gtimeout; do
  command -v "$t" >/dev/null 2>&1 && limit=("$t" --kill-after=5m 3h) && break
done
DOTFILES_UNATTENDED=1 DOTFILES_REPORT=$report ${limit[@]+"${limit[@]}"} ./script/update </dev/null
rc=$?
if [ "$rc" -eq 124 ] || [ "$rc" -eq 137 ]; then
  echo "failed: script/update (stopped after 3 hours)" >> "$report"
elif [ "$rc" -ne 0 ] && [ ! -s "$report" ]; then
  echo "failed: script/update (exit $rc, before its report)" > "$report"
elif [ ${#limit[@]} -eq 0 ]; then
  echo "no timeout command (brew install coreutils): script/update runs without a time limit" >> "$report"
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
# Pushover takes at most 1024 characters, the first line ("folder · host")
# included: as many warnings as fit in 900, then how many more are in the log
if [ ${#others[@]} -gt 0 ]; then
  body= n=0
  for line in "${others[@]}"; do
    [ $(( ${#body} + ${#line} + 1 )) -le 900 ] || break
    body+="$line"$'\n'
    n=$(( n + 1 ))
  done
  [ "$n" -eq ${#others[@]} ] ||
    body+="… $(( ${#others[@]} - n )) more in ~/Library/Logs/dotfiles-update.log"
  "$root/bin/push-notify" "${body%$'\n'}" "dotfiles update"
fi

echo "=== $(date '+%F %T') done (exit $rc)"
exit "$rc"
