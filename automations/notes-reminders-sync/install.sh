#!/usr/bin/env bash
#
# Notes <-> Reminders sync: load a launchd agent that runs
# notes_reminders_sync.py from this repo at five minutes to every hour.
# macOS only.

cd "$(dirname "$0")"/../..
. script/lib.sh
. automations/launchd.sh

[ "$(uname -s)" = Darwin ] || exit 0

launchd_hourly local.notes-reminders-sync 55 /usr/bin/python3 \
  "$DOTFILES_ROOT/automations/notes-reminders-sync/notes_reminders_sync.py"
