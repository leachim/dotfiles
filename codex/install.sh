#!/bin/sh
#
# Codex CLI — install binary + symlink safe global configuration
#
# Backs up existing files/directories to $DOTFILES_BACKUP_DIR or ~/.codex/*.backup

# Printed, and kept in $DOTFILES_WARNINGS when set, for script/update to repeat
# at the end of its run
warning () {
    echo "  WARNING: $1"
    [ -z "$DOTFILES_WARNINGS" ] || printf '%s\n' "$1" >> "$DOTFILES_WARNINGS"
}

# Install codex, or replace one that npm, bun or Homebrew installed, with
# OpenAI's standalone build (codex/standalone.sh). --config-only (the codex
# wrapper, at each launch) and DOTFILES_LINK_ONLY (set by script/link) skip this.
if [ "$1" != --config-only ] && [ -z "$DOTFILES_LINK_ONLY" ]; then
    sh "$(dirname "$0")/standalone.sh"
fi

CODEX_DIR="$HOME/.codex"
DOTFILES_CODEX="$HOME/.dotfiles/codex"

mkdir -p "$CODEX_DIR"

backup_codex_item () {
    local item=$1
    if [ -n "$DOTFILES_BACKUP_DIR" ]; then
        mkdir -p "$DOTFILES_BACKUP_DIR/codex"
        mv "$item" "$DOTFILES_BACKUP_DIR/codex/$(basename "$item")"
        echo "  Backed up $item to $DOTFILES_BACKUP_DIR/codex/"
    else
        mv "$item" "${item}.backup"
        echo "  Backed up $item to ${item}.backup"
    fi
}

# One config per platform: macOS keeps the sandbox profile in the root-owned
# requirements file installed below, Linux hosts carry it in config.linux.toml.
link_codex_item () {
    local src=$1 dst=$2
    [ -f "$src" ] || return 0
    if [ -L "$dst" ]; then
        rm "$dst"
    elif [ -f "$dst" ]; then
        backup_codex_item "$dst"
    fi
    ln -s "$src" "$dst"
    echo "  Linked $src -> $dst"
}

# ~/.codex/config.toml is a real, untracked file: the tracked config, a marker
# line, then a per-host tail. Codex has no include directive and its other
# config layers live in root-owned /etc/codex, so the host-specific state it
# writes (project trust levels, TUI counters) cannot go to a separate file.
# It appends new tables at the end, below the marker, and each install keeps
# that tail while replacing everything above it with the tracked copy. Re-run
# this script after changing the tracked config. Edits codex makes to keys
# above the marker are dropped; the diff below shows them.
CODEX_LOCAL_MARK='# ---- host-local: untracked, kept by codex/install.sh; codex appends below ----'

# Deny lines for the Hugging Face token files, with ~/.cache/huggingface
# resolved: on the clusters it links to scratch, and codex refuses a deny path
# that runs through a symlink. They replace the @hf-token-deny@ line.
hf_token_deny () {
    local hf="$HOME/.cache/huggingface"
    [ -L "$hf" ] && hf=$(readlink -f "$hf")
    printf '"%s/token" = "deny"\n"%s/stored_tokens" = "deny"\n' "$hf" "$hf"
}

# Drop deny lines for literal paths this host does not have. Codex masks a
# missing deny path with a placeholder file it creates in place, and its
# startup helpers race on creating it: the loser dies with "bwrap: Can't
# create file at ...: Permission denied" and codex does not start. Globs are
# expanded by codex itself and stay. The codex() wrapper re-runs this build
# (--config-only) at each launch on Linux, so a credential file created later
# is denied from the next launch on.
drop_missing_denies () {
    local line p f
    while IFS= read -r line; do
        case "$line" in
            '"'*'" = "deny"')
                p=${line#\"}; p=${p%%\"*}
                case "$p" in
                    *[*?[]*) ;;
                    "~/"*|/*)
                        f=$p
                        case "$f" in "~/"*) f="$HOME/${f#\~/}" ;; esac
                        [ -e "$f" ] || [ -L "$f" ] || continue ;;
                esac ;;
        esac
        printf '%s\n' "$line"
    done
}

build_codex_config () {
    local src=$1 dst=$2 tmp="$2.tmp.$$" hf_lines
    [ -f "$src" ] || return 0
    hf_lines=$(hf_token_deny)
    if [ -L "$dst" ]; then
        rm "$dst"
    elif [ -f "$dst" ] && ! grep -qxF "$CODEX_LOCAL_MARK" "$dst"; then
        backup_codex_item "$dst"
    fi
    {
        HF_LINES="$hf_lines" awk '/^# @hf-token-deny@/ { print ENVIRON["HF_LINES"]; next } 1' "$src" |
            drop_missing_denies
        printf '\n%s\n' "$CODEX_LOCAL_MARK"
        if [ -f "$dst" ]; then
            awk -v m="$CODEX_LOCAL_MARK" 'found; $0 == m { found = 1 }' "$dst"
            # Hook trust (/hooks) is written as [hooks.state."..."] tables next
            # to the tracked [[hooks.*]] tables, above the marker: move them
            # into the tail, or every launch asks to trust the hooks again.
            awk -v m="$CODEX_LOCAL_MARK" '$0 == m { exit }
                /^\[/ { keep = ($0 ~ /^\[hooks\.state[].]/) } keep' "$dst"
        fi
    } > "$tmp" || { rm -f "$tmp"; return 1; }
    if [ -f "$dst" ] && cmp -s "$tmp" "$dst"; then rm -f "$tmp"; return 0; fi
    if [ -f "$dst" ]; then diff -u "$dst" "$tmp" | sed 's/^/    /'; fi
    mv "$tmp" "$dst"
    echo "  Built $dst from $src (host-local tail kept)"
}

if [ "$(uname -s)" = Darwin ]; then cfg=config.toml; else cfg=config.linux.toml; fi
build_codex_config "$DOTFILES_CODEX/$cfg" "$CODEX_DIR/config.toml"
[ "$1" = --config-only ] && exit 0

# Global instructions: the same file as Claude Code's and opencode's, so the
# personality and safety rules cannot drift apart.
link_codex_item "$HOME/.dotfiles/agents/CLAUDE.md" "$CODEX_DIR/AGENTS.md"

# Linux: codex runs unsandboxed and asks only when a rule says so; ask.rules
# names the commands that must still ask (deletes, force-pushes). Codex reads
# every *.rules file in ~/.codex/rules, next to its own default.rules, but
# skips symlinks (0.179), so the file is copied: re-run after editing it.
if [ "$(uname -s)" != Darwin ]; then
    mkdir -p "$CODEX_DIR/rules"
    rules_dst="$CODEX_DIR/rules/ask.rules"
    [ -L "$rules_dst" ] && rm "$rules_dst"
    if ! cmp -s "$DOTFILES_CODEX/rules/ask.rules" "$rules_dst"; then
        cp "$DOTFILES_CODEX/rules/ask.rules" "$rules_dst" &&
            echo "  Copied $DOTFILES_CODEX/rules/ask.rules -> $rules_dst"
    fi
fi

# Unattended (the daily automations/dotfiles-update run) nothing can type the
# sudo password: name the file to install by hand instead
sudo_skipped () {
    [ -n "${DOTFILES_UNATTENDED:-}" ] || return 1
    warning "needs sudo: $1 differs from the tracked copy (run script/link)"
}

# Print the diff a sudo install applies: installed copy (or nothing) -> tracked copy
show_install_diff () {
    if [ -e "$2" ]; then diff -u "$2" "$1"; else diff -u /dev/null "$1"; fi | sed 's/^/    /'
}

# macOS: the sandbox profile, the choice of profile and approval policy, and
# the credential deny list, pinned for every launch path (CLI flags, --yolo,
# desktop app) via managed requirements. A requirements file codex cannot load
# stops every launch, so the install is checked and undone if codex rejects it.
if [ "$(uname -s)" = Darwin ]; then
    gitcfg_src="$HOME/.dotfiles/git/gitconfig.sandbox"
    gitcfg_dst=/etc/codex/gitconfig
    if ! cmp -s "$gitcfg_src" "$gitcfg_dst" && ! sudo_skipped "$gitcfg_dst"; then
        echo "  Installing $gitcfg_src -> $gitcfg_dst (sudo)"
        show_install_diff "$gitcfg_src" "$gitcfg_dst"
        { sudo mkdir -p /etc/codex && sudo cp "$gitcfg_src" "$gitcfg_dst"; } ||
            warning "could not install $gitcfg_dst; git fails inside the sandbox"
    fi

    req_src="$DOTFILES_CODEX/requirements.macos.toml"
    req_dst=/etc/codex/requirements.toml
    if ! cmp -s "$req_src" "$req_dst" && ! sudo_skipped "$req_dst"; then
        echo "  Installing $req_src -> $req_dst (sudo)"
        show_install_diff "$req_src" "$req_dst"
        if { sudo mkdir -p /etc/codex &&
             { [ ! -e "$req_dst" ] || [ -e "$req_dst.backup" ] || sudo cp "$req_dst" "$req_dst.backup"; } &&
             sudo cp "$req_src" "$req_dst"; }; then
            if command -v codex > /dev/null 2>&1 && ! err=$(codex features list 2>&1 > /dev/null); then
                echo "  codex cannot load $req_dst; restoring the previous file:"
                printf '%s\n' "$err" | sed 's/^/    /'
                if [ -e "$req_dst.backup" ]; then sudo cp "$req_dst.backup" "$req_dst"; else sudo rm -f "$req_dst"; fi
                exit 1
            fi
        else
            warning "could not install $req_dst; codex may run unsandboxed"
        fi
    fi
fi
