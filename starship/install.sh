#!/bin/sh
#
# starship

set -e

# Check if starship is already installed (e.g., via cargo)
if command -v starship >/dev/null 2>&1; then
  echo "  starship: already installed ($(starship --version | head -1))"
  exit 0
fi

if [ "$(uname -s)" = Darwin ]; then
  brew install starship
else
  # A release binary like the other Linux tools: per architecture on a shared
  # home, and script/update upgrades it with them
  exec bash "$(dirname "$0")/../release/install.sh" starship
fi
