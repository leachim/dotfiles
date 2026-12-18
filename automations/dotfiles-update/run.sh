#!/usr/bin/env bash
#
# The daily unattended script/update, run by the launchd agent install.sh
# loads. Nothing can ask for a password here: an update that needs sudo is
# skipped (see upgrade_casks_unattended in script/update) and sent to Pushover
# as a notification of its own, naming the app and the command to run by hand.
# Failed steps are sent as a notification too, the other warnings (an app
# behind its cask, a newer tmux, ...) low-key. Each is sent once, and again only
# after it has cleared and come back.

cd "$(dirname "$0")"/../.. || exit 1
root=$(pwd -P)
state=$HOME/.local/state/dotfiles-update
pushed=$state/pushed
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

# A warning's key drops the days it has been out, so it is sent only once
current=$(sed -E 's/ \(for [0-9]+ days?\)$//' "$report" | sort -u)
touch "$pushed"
new=$(comm -13 "$pushed" <(printf '%s\n' "$current" | sed '/^$/d'))

sent=() failures=() others=()
while IFS= read -r line; do
  case "$line" in
    '') ;;
    "needs sudo: "*)
      "$root/bin/push-notify" "$line" "dotfiles update" && sent+=("$line") ;;
    "failed: "*) failures+=("$line") ;;
    *) others+=("$line") ;;
  esac
done <<< "$new"
if [ ${#failures[@]} -gt 0 ]; then
  names=$(printf '%s, ' "${failures[@]#failed: }")
  "$root/bin/push-notify" "update failed: ${names%, } (log: ~/Library/Logs/dotfiles-update.log)" \
    "dotfiles update" && sent+=("${failures[@]}")
fi
if [ ${#others[@]} -gt 0 ] &&
  "$root/bin/push-info" "$(printf '%s\n' "${others[@]}")" "dotfiles update"; then
  sent+=("${others[@]}")
fi

# Keep what is still current and was sent before or now; a cleared one drops
# out, so it is sent again if it comes back
{
  comm -12 "$pushed" <(printf '%s\n' "$current")
  printf '%s\n' ${sent[@]+"${sent[@]}"}
} | sed '/^$/d' | sort -u > "$pushed.new" && mv "$pushed.new" "$pushed"

echo "=== $(date '+%F %T') done (exit $rc)"
exit "$rc"
