#!/usr/bin/env bash
#
# Hammerspoon 2: link init.js into ~/.config/Hammerspoon2. macOS only (the app
# comes from the Brewfile).

cd "$(dirname "$0")"/..
. script/lib.sh

[ "$(uname -s)" = Darwin ] || exit 0

mkdir -p "$HOME/.config/Hammerspoon2"
link_file "$DOTFILES_ROOT/hammerspoon/init.js" "$HOME/.config/Hammerspoon2/init.js"
