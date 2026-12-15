# Base PATH order.
#
# This is deliberately the ONLY file that orders the system prefixes, so that
# /usr/local/bin (a stale Intel-era binary there) never lands in front of
# Homebrew's /opt/homebrew/bin.
#
# `typeset -U path` (set in zshrc) keeps the leftmost occurrence, so prepending
# here promotes an entry even if it already appears further down.

path=(/usr/local/bin /usr/local/sbin $path)

# Homebrew must outrank /usr/local/bin, which is both a hand-install dumping
# ground and the Intel brew prefix.
[[ -d /opt/homebrew/bin ]] && path=(/opt/homebrew/bin /opt/homebrew/sbin $path)

# Completions for brew and brew-installed tools. macOS /bin/zsh only knows the
# Intel prefix (/usr/local/share/zsh/site-functions).
[[ -d /opt/homebrew/share/zsh/site-functions ]] && fpath=(/opt/homebrew/share/zsh/site-functions $fpath)

path=("$DOTFILES/bin" $path)

export MANPATH="/usr/local/man:$MANPATH"
