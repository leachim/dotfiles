#!/bin/sh
#
# Gemini CLI — install binary + symlink safe global configuration (Linux only)
#
# Gemini CLI reads its user config from ~/.gemini. Only the tracked files below
# are linked into it; OAuth tokens (oauth_creds.json), trusted folders, session
# history and the policy file gemini writes itself (auto-saved.toml) stay
# untracked. It rewrites settings.json through the symlink when a setting is
# changed in the TUI (/settings, the auth choice), which shows up as a diff
# here.
#
# Global instructions (GEMINI.md) are linked to claude/CLAUDE.md so the
# personality and safety rules stay in one place across the tools.
#
# Backs up existing files to $DOTFILES_BACKUP_DIR or ~/.gemini/*.backup

if [ "$(uname -s)" = Darwin ]; then
    echo "  gemini: not installed on macOS -- no sandbox is configured for it here. Skipping."
    exit 0
fi

GEMINI_DIR="$HOME/.gemini"
DOTFILES_GEMINI="$HOME/.dotfiles/gemini"
GEMINI_PKG="@google/gemini-cli"

# Install the binary if not present. DOTFILES_LINK_ONLY (set by script/link)
# skips this and only links config. bun where it runs (the NFS home is shared
# across architectures), else npm, as for codex.
if [ -z "$DOTFILES_LINK_ONLY" ] && ! command -v gemini > /dev/null 2>&1; then
    if bun --version > /dev/null 2>&1; then
        echo "  Installing gemini (bun)..."
        # From $HOME, as in bun/install.sh: bun walks up from the cwd for a package.json
        (cd "$HOME" && bun install -g "$GEMINI_PKG") || exit 1
    elif command -v npm > /dev/null 2>&1; then
        echo "  Installing gemini (npm)..."
        npm install -g "$GEMINI_PKG" || exit 1
    else
        echo "  gemini: neither bun nor npm found; run bun/install.sh or load nvm first." >&2
        exit 1
    fi
fi

mkdir -p "$GEMINI_DIR/policies"

backup_gemini_item () {
    item=$1
    if [ -n "$DOTFILES_BACKUP_DIR" ]; then
        mkdir -p "$DOTFILES_BACKUP_DIR/gemini"
        mv "$item" "$DOTFILES_BACKUP_DIR/gemini/$(basename "$item")"
        echo "  Backed up $item to $DOTFILES_BACKUP_DIR/gemini/"
    else
        mv "$item" "${item}.backup"
        echo "  Backed up $item to ${item}.backup"
    fi
}

# Link one file into $GEMINI_DIR, backing up whatever is there first.
# Usage: link_gemini <source path> <destination path below ~/.gemini>
link_gemini () {
    src=$1
    dst="$GEMINI_DIR/$2"

    [ -e "$src" ] || return 0
    if [ -L "$dst" ]; then
        [ "$(readlink "$dst")" = "$src" ] && return 0
        rm "$dst"
    elif [ -e "$dst" ]; then
        backup_gemini_item "$dst"
    fi

    ln -s "$src" "$dst"
    echo "  Linked $src -> $dst"
}

# Settings: hooks and the few tracked preferences
link_gemini "$DOTFILES_GEMINI/settings.json" settings.json

# Tool policy. One file, not the directory: gemini saves "allow for all future
# sessions" choices next to it.
link_gemini "$DOTFILES_GEMINI/policies/dotfiles.toml" policies/dotfiles.toml

# Global instructions — shared with Claude Code rather than duplicated
link_gemini "$HOME/.dotfiles/claude/CLAUDE.md" GEMINI.md
