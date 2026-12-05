#!/usr/bin/env bash
#
# Automations: run every automations/<name>/install.sh. Each one loads a
# launchd agent for a script in its folder. macOS only.

cd "$(dirname "$0")"/..
. script/lib.sh

[ "$(uname -s)" = Darwin ] || exit 0

status=0
for script in automations/*/install.sh; do
  [ -f "$script" ] || continue
  run_installer "$script" || status=1
done
exit $status
