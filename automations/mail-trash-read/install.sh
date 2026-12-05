#!/usr/bin/env bash
#
# Mail trash cleanup: load a launchd agent that runs
# mail_trash_read.applescript from this repo at four minutes to every hour.
# macOS only.

cd "$(dirname "$0")"/../..
. script/lib.sh
. automations/launchd.sh

[ "$(uname -s)" = Darwin ] || exit 0

launchd_hourly local.mail-trash-read 56 /usr/bin/osascript \
  "$DOTFILES_ROOT/automations/mail-trash-read/mail_trash_read.applescript"
