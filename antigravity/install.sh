#!/bin/sh
#
# Antigravity CLI (agy) — install binary + safe global configuration (Linux only)
#
# agy replaced Gemini CLI, which Google closed to personal accounts on
# 2026-06-18. It keeps its user config below ~/.gemini:
#
#   ~/.gemini/GEMINI.md                    global instructions, linked to
#                                          claude/CLAUDE.md so the personality and
#                                          safety rules stay in one place
#   ~/.gemini/config/hooks.json            hooks, linked to hooks.json here
#   ~/.gemini/antigravity-cli/settings.json
#                                          agy owns this file (it rewrites it and
#                                          keeps trusted workspaces in it), so the
#                                          tracked settings.json is merged into it
#                                          instead of linked
#
# The binary is fetched as Google's own installer does it (release manifest,
# SHA-512 check), but without the `agy install` step: that appends a PATH line
# to every shell profile, which are tracked files here, and ~/.local/bin is on
# PATH already.
#
# Backs up existing files to $DOTFILES_BACKUP_DIR or ~/.gemini/*.backup

if [ "$(uname -s)" = Darwin ]; then
    echo "  agy: not installed on macOS -- no sandbox is configured for it here. Skipping."
    exit 0
fi

GEMINI_DIR="$HOME/.gemini"
DOTFILES_AGY="$HOME/.dotfiles/antigravity"
AGY_BIN="$HOME/.local/bin/agy"
AGY_RELEASES="https://antigravity-cli-auto-updater-974169037036.us-central1.run.app"

install_agy () {
    case "$(uname -m)" in
        x86_64|amd64)  arch=amd64 ;;
        arm64|aarch64) arch=arm64 ;;
        *) echo "  agy: unsupported architecture $(uname -m)" >&2; return 1 ;;
    esac
    platform="linux_$arch"
    if ldd /bin/ls 2>&1 | grep -q musl; then platform="${platform}_musl"; fi

    manifest=$(curl -fsSL "$AGY_RELEASES/manifests/$platform.json") || {
        echo "  agy: cannot fetch the release manifest; see https://antigravity.google/docs/install/?tab=cli" >&2
        return 1
    }
    manifest_key () {
        printf '%s' "$manifest" | sed -n 's/.*"'"$1"'"[[:space:]]*:[[:space:]]*"\([^"]*\)".*/\1/p'
    }
    url=$(manifest_key url); sha512=$(manifest_key sha512); version=$(manifest_key version)
    if [ -z "$url" ] || [ -z "$sha512" ]; then
        echo "  agy: release manifest has no url or sha512" >&2
        return 1
    fi

    stage=$(mktemp -d) || return 1
    echo "  Installing agy $version ($platform)..."
    if ! curl -fsSL -o "$stage/payload" "$url"; then
        rm -rf "$stage"; echo "  agy: download failed" >&2; return 1
    fi
    if [ "$(sha512sum "$stage/payload" | cut -d' ' -f1)" != "$sha512" ]; then
        rm -rf "$stage"; echo "  agy: checksum mismatch, not installed" >&2; return 1
    fi
    case "$url" in
        *.tar.gz*) tar -xzf "$stage/payload" -C "$stage" antigravity && mv "$stage/antigravity" "$stage/agy" ;;
        *)         mv "$stage/payload" "$stage/agy" ;;
    esac || { rm -rf "$stage"; echo "  agy: cannot unpack the release" >&2; return 1; }
    mkdir -p "$(dirname "$AGY_BIN")" && cp "$stage/agy" "$AGY_BIN" && chmod +x "$AGY_BIN"
    status=$?
    rm -rf "$stage"
    return $status
}

# Install the binary if not present. DOTFILES_LINK_ONLY (set by script/link)
# skips this and only links config.
if [ -z "$DOTFILES_LINK_ONLY" ] && ! command -v agy > /dev/null 2>&1 && [ ! -x "$AGY_BIN" ]; then
    install_agy || exit 1
fi

mkdir -p "$GEMINI_DIR/config" "$GEMINI_DIR/antigravity-cli"

backup_agy_item () {
    item=$1
    if [ -n "$DOTFILES_BACKUP_DIR" ]; then
        mkdir -p "$DOTFILES_BACKUP_DIR/antigravity"
        mv "$item" "$DOTFILES_BACKUP_DIR/antigravity/$(basename "$item")"
        echo "  Backed up $item to $DOTFILES_BACKUP_DIR/antigravity/"
    else
        mv "$item" "${item}.backup"
        echo "  Backed up $item to ${item}.backup"
    fi
}

# Link one file into $GEMINI_DIR, backing up whatever is there first.
# Usage: link_agy <source path> <destination path below ~/.gemini>
link_agy () {
    src=$1
    dst="$GEMINI_DIR/$2"

    [ -e "$src" ] || return 0
    if [ -L "$dst" ]; then
        [ "$(readlink "$dst")" = "$src" ] && return 0
        rm "$dst"
    elif [ -e "$dst" ]; then
        backup_agy_item "$dst"
    fi

    ln -s "$src" "$dst"
    echo "  Linked $src -> $dst"
}

# Hooks: the Pushover turn pings
link_agy "$DOTFILES_AGY/hooks.json" config/hooks.json

# Global instructions — shared with Claude Code rather than duplicated
link_agy "$HOME/.dotfiles/claude/CLAUDE.md" GEMINI.md

# Settings: merge the tracked keys into agy's own file. Permission rules are
# added to the lists already there; any other tracked key replaces its value.
#
# The ~/.secrets rules are generated here, not tracked. Credentials are off
# limits except ~/.secrets/pushover, which push-info, push-notify and
# push-alert read. agy lets deny beat allow and has no exceptions, so instead
# of the directory each other file in it is denied by absolute path (a "~"
# target is ignored by the terminal sandbox). That covers the read tool and
# sandboxed commands; the sandbox hides files outside the workspace anyway,
# hence the allow rule for pushover. A file added to ~/.secrets later has no
# read_file rule until this installer runs again (script/link).
#
# Commands that leave the sandbox are covered by regex rules. agy matches a
# regex rule token by token from the start of the command, so there is one
# rule per position of a .secrets path other than pushover, up to 12 tokens.
python3 -I - "$DOTFILES_AGY/settings.json" "$GEMINI_DIR/antigravity-cli/settings.json" <<'EOF' || exit 1
import json, os, sys

tracked_path, live_path = sys.argv[1:3]
with open(tracked_path) as f:
    tracked = json.load(f)
try:
    with open(live_path) as f:
        live = json.load(f)
except FileNotFoundError:
    live = {}

before = json.dumps(live, sort_keys=True)
for key, value in tracked.items():
    if key == "permissions":
        perms = live.setdefault("permissions", {})
        for kind, rules in value.items():
            have = perms.setdefault(kind, [])
            have.extend(r for r in rules if r not in have)
    else:
        live[key] = value

secrets = os.path.expanduser("~/.secrets")
try:
    names = sorted(n for n in os.listdir(secrets) if n != "pushover")
except OSError:
    names = []
deny = live.setdefault("permissions", {}).setdefault("deny", [])
deny[:] = [r for r in deny if ".secrets" not in r]
deny.extend("read_file(%s/%s)" % (secrets, n) for n in names)
token = (
    r".*\.secrets($|[^/]|/$|/(p|pu|pus|push|pusho|pushov|pushove)$"
    r"|/([^p]|p[^u]|pu[^s]|pus[^h]|push[^o]|pusho[^v]|pushov[^e]|pushove[^r]|pushover[\w.-])).*"
)
deny.extend("command(regex:%s)" % " ".join([".*"] * i + [token]) for i in range(12))
allow = live["permissions"].setdefault("allow", [])
grant = "read_file(%s/pushover)" % secrets
if grant not in allow:
    allow.append(grant)

if json.dumps(live, sort_keys=True) != before:
    tmp = live_path + ".tmp"
    with open(os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w") as f:
        json.dump(live, f, indent=2)
        f.write("\n")
    os.replace(tmp, live_path)
    print("  Merged", tracked_path, "into", live_path)
EOF
