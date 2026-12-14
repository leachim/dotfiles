#!/bin/sh
#
# Codex CLI from OpenAI's standalone installer: releases under
# ~/.codex/packages/standalone, checked against their SHA256 sums, linked into
# ~/.local/bin, upgraded by `codex update` (codex/update.sh).
#
# Installs codex when it is missing, and replaces one that npm, bun or Homebrew
# installed: `codex update` would upgrade that copy with its own package
# manager, and bun is no longer part of these dotfiles. Non-interactive, so the
# installer neither prompts nor starts codex. It edits a shell rc file (here a
# symlink into this repo) when ~/.local/bin is not on PATH or it finds another
# codex on PATH, so it runs with ~/.local/bin in front and the directories of
# other codex copies left out. The old copy stays where it is: ~/.local/bin
# comes first on PATH, and a session still running from it keeps working.

set -e

is_standalone () {
    case "$(readlink -f "$1" 2>/dev/null || echo "$1")" in
        */.codex/packages/standalone/*) return 0 ;;
    esac
    return 1
}

old=$(command -v codex 2>/dev/null || true)
if [ -n "$old" ] && is_standalone "$old"; then
    exit 0
fi

path="$HOME/.local/bin:$PATH"
if [ -n "$old" ]; then
    echo "  codex: replacing $(readlink -f "$old" 2>/dev/null || echo "$old") with OpenAI's standalone build"
    # Drop every PATH directory that holds a codex other than the standalone one
    kept=
    IFS=:
    for dir in $path; do
        if [ "$dir" != "$HOME/.local/bin" ] && [ -x "$dir/codex" ] && ! is_standalone "$dir/codex"; then
            continue
        fi
        kept="${kept:+$kept:}$dir"
    done
    unset IFS
    path=$kept
else
    echo "  codex: installing OpenAI's standalone build"
fi

curl -fsSL https://chatgpt.com/codex/install.sh | PATH="$path" CODEX_NON_INTERACTIVE=1 sh
"$HOME/.local/bin/codex" --version

if [ -n "$old" ] && [ "$old" != "$HOME/.local/bin/codex" ]; then
    case "$(readlink -f "$old" 2>/dev/null || echo "$old")" in
        */node_modules/@openai/codex/*) hint="npm uninstall -g @openai/codex (or delete it, if bun installed it)" ;;
        */Caskroom/*|*/Cellar/*) hint="brew uninstall codex" ;;
        *) hint="delete it" ;;
    esac
    echo "  codex: the old copy at $old is unused now; once no session runs from it: $hint"
fi
