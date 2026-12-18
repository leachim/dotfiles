#!/usr/bin/env bash
#
# Daily dotfiles update: load a launchd agent that runs run.sh (script/update,
# unattended, warnings to Pushover) every day at 5:30, or when the Mac wakes
# after a missed run. macOS only.

cd "$(dirname "$0")"/../..
. script/lib.sh
. automations/launchd.sh

[ "$(uname -s)" = Darwin ] || exit 0

launchd_daily local.dotfiles-update 5 30 /bin/bash \
  "$DOTFILES_ROOT/automations/dotfiles-update/run.sh"
