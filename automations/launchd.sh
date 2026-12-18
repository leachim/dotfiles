# Sourced by automations/*/install.sh after script/lib.sh.

# launchd_hourly <label> <minute> <program> [args...]
#
# Load a launchd agent that runs the program at <minute> past every hour and
# logs to ~/Library/Logs/<label without "local.">.log. Changes nothing when
# the installed plist is identical and the agent is loaded.
launchd_hourly () {
  local label=$1 minute=$2
  shift 2
  launchd_load "$label" "hourly at :$minute" "
    <key>Minute</key>
    <integer>$minute</integer>" "$@"
}

# launchd_daily <label> <hour> <minute> <program> [args...]
#
# As launchd_hourly, once a day at <hour>:<minute>. A run missed while the Mac
# slept starts when it wakes.
launchd_daily () {
  local label=$1 hour=$2 minute=$3
  shift 3
  launchd_load "$label" "daily at $hour:$(printf %02d "$minute")" "
    <key>Hour</key>
    <integer>$hour</integer>
    <key>Minute</key>
    <integer>$minute</integer>" "$@"
}

# launchd_load <label> <when, for the message> <StartCalendarInterval keys> <program> [args...]
launchd_load () {
  local label=$1 when=$2 interval=$3
  shift 3
  local domain dst log args="" arg plist
  domain="gui/$(id -u)"
  dst="$HOME/Library/LaunchAgents/$label.plist"
  log="$HOME/Library/Logs/${label#local.}.log"

  for arg in "$@"; do
    args="$args
    <string>$arg</string>"
  done

  plist=$(cat <<EOF
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>Label</key>
  <string>$label</string>
  <key>ProgramArguments</key>
  <array>$args
  </array>
  <key>StartCalendarInterval</key>
  <dict>$interval
  </dict>
  <key>StandardOutPath</key>
  <string>$log</string>
  <key>StandardErrorPath</key>
  <string>$log</string>
</dict>
</plist>
EOF
)

  if launchctl print "$domain/$label" >/dev/null 2>&1; then
    if [ -f "$dst" ] && [ "$plist" = "$(cat "$dst")" ]; then
      skip "$label already loaded"
      return
    fi
    launchctl bootout "$domain/$label"
    for _ in 1 2 3 4 5; do
      launchctl print "$domain/$label" >/dev/null 2>&1 || break
      sleep 1
    done
  fi

  mkdir -p "$(dirname "$dst")" "$(dirname "$log")"
  printf '%s\n' "$plist" > "$dst" || fail "could not write $dst"
  launchctl bootstrap "$domain" "$dst" || fail "could not load $label"
  success "loaded $label ($when, log: $log)"
}
