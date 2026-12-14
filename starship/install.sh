#!/bin/sh
#
# starship

set -e

if command -v starship >/dev/null 2>&1; then
  echo "  starship: already installed ($(starship --version | head -1))"
  exit 0
fi

# A release binary like the other command-line tools: script/update upgrades it
# with them
exec bash "$(dirname "$0")/../release/install.sh" starship
