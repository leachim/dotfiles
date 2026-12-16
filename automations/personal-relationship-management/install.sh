#!/usr/bin/env bash
#
# Personal relationship management: load a launchd agent that runs
# friend_sync.py from this repo at three minutes to every hour.
# macOS only.

cd "$(dirname "$0")"/../..
. script/lib.sh
. automations/launchd.sh

[ "$(uname -s)" = Darwin ] || exit 0

launchd_hourly local.personal-relationship-management 57 /usr/bin/python3 \
  "$DOTFILES_ROOT/automations/personal-relationship-management/friend_sync.py"
