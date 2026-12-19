#!/bin/sh
#
# Antigravity CLI (agy) — install binary + safe global configuration
#
# agy replaced Gemini CLI, which Google closed to personal accounts on
# 2026-06-18. It keeps its user config below ~/.gemini:
#
#   ~/.gemini/GEMINI.md                    global instructions, linked to
#                                          agents/CLAUDE.md so the personality and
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
# macOS: the binary goes to ~/.local/libexec/agy, off PATH, and runs only
# through the agy() wrapper in aliases/aliases.symlink, which starts it inside
# the sandbox profile `agy` of codex/requirements.macos.toml. Seatbelt does not
# nest, so agy's own terminal sandbox cannot run in there: settings.macos.json
# keeps agy out of auto mode, which would turn it on. `install.sh --update`
# replaces the binary when a new release is out; agy cannot update itself from
# inside the sandbox. It downloads only when the release's version differs from
# the one `agy --version` prints.
#
# Backs up existing files to $DOTFILES_BACKUP_DIR or ~/.gemini/*.backup

GEMINI_DIR="$HOME/.gemini"
DOTFILES_AGY="$HOME/.dotfiles/antigravity"
if [ "$(uname -s)" = Darwin ]; then
    AGY_BIN="$HOME/.local/libexec/agy"
else
    AGY_BIN="$HOME/.local/bin/agy"
fi
AGY_RELEASES="https://antigravity-cli-auto-updater-974169037036.us-central1.run.app"

install_agy () {
    case "$(uname -m)" in
        x86_64|amd64)  arch=amd64 ;;
        arm64|aarch64) arch=arm64 ;;
        *) echo "  agy: unsupported architecture $(uname -m)" >&2; return 1 ;;
    esac
    if [ "$(uname -s)" = Darwin ]; then
        platform="darwin_$arch"
    else
        platform="linux_$arch"
        if ldd /bin/ls 2>&1 | grep -q musl; then platform="${platform}_musl"; fi
    fi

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
    if [ -n "$version" ] && [ -x "$AGY_BIN" ] &&
       [ "$("$AGY_BIN" --version 2>/dev/null)" = "$version" ]; then
        echo "  agy $version is up to date"
        return 0
    fi

    stage=$(mktemp -d) || return 1
    echo "  Installing agy $version ($platform)..."
    if ! curl -fsSL -o "$stage/payload" "$url"; then
        rm -rf "$stage"; echo "  agy: download failed" >&2; return 1
    fi
    if command -v sha512sum > /dev/null 2>&1; then
        sum=$(sha512sum "$stage/payload")
    else
        sum=$(shasum -a 512 "$stage/payload")
    fi
    if [ "${sum%% *}" != "$sha512" ]; then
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
if [ "$1" = --update ]; then
    install_agy
    exit
fi
if [ -z "$DOTFILES_LINK_ONLY" ] && [ ! -x "$AGY_BIN" ] &&
   { [ "$(uname -s)" = Darwin ] || ! command -v agy > /dev/null 2>&1; }; then
    install_agy || exit 1
fi

if [ "$(uname -s)" = Darwin ] && ! grep -qxF '[permissions.agy]' /etc/codex/requirements.toml 2> /dev/null; then
    echo "  agy: /etc/codex/requirements.toml has no agy profile; run codex/install.sh, agy does not start without it"
fi

# macOS: CodexBar reads agy's usage but looks for the binary on PATH. A launchd
# agent sets ANTIGRAVITY_CLI_PATH for GUI apps at login and then starts
# CodexBar, so CodexBar always inherits it. As a login item CodexBar would
# race the agent at boot and miss the value: turn off its Launch at Login.
install_agy_path_agent () {
    label=local.antigravity-cli-path
    domain="gui/$(id -u)"
    dst="$HOME/Library/LaunchAgents/$label.plist"
    plist=$(cat <<EOF
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>Label</key>
  <string>$label</string>
  <key>ProgramArguments</key>
  <array>
    <string>/bin/sh</string>
    <string>-c</string>
    <string>/bin/launchctl setenv ANTIGRAVITY_CLI_PATH '$AGY_BIN'; /usr/bin/pgrep -xq CodexBar || /usr/bin/open -g -b com.steipete.codexbar 2> /dev/null; exit 0</string>
  </array>
  <key>RunAtLoad</key>
  <true/>
</dict>
</plist>
EOF
)
    if launchctl print "$domain/$label" > /dev/null 2>&1; then
        [ -f "$dst" ] && [ "$plist" = "$(cat "$dst")" ] && return 0
        launchctl bootout "$domain/$label"
        for _ in 1 2 3 4 5; do
            launchctl print "$domain/$label" > /dev/null 2>&1 || break
            sleep 1
        done
    fi
    mkdir -p "$(dirname "$dst")" && printf '%s\n' "$plist" > "$dst" &&
        launchctl bootstrap "$domain" "$dst" &&
        echo "  Loaded $label (ANTIGRAVITY_CLI_PATH for GUI apps)" ||
        echo "  agy: could not load $label" >&2
}
if [ "$(uname -s)" = Darwin ]; then
    install_agy_path_agent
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
link_agy "$HOME/.dotfiles/agents/CLAUDE.md" GEMINI.md

# Settings: merge the tracked keys into agy's own file. Permission rules are
# added to the lists already there; any other tracked key replaces its value.
#
# The ~/.secrets rules are generated here, because they need the absolute path
# (a "~" target is ignored by the terminal sandbox). The directory is denied
# for read_file, which is recursive and covers the read tool and sandboxed
# commands. ~/.notifications (Pushover credentials) is allowed for read_file,
# and uv/venv directories are allowed for write_file so managed Python
# interpreters and virtualenvs work inside the sandbox. The sandbox has no
# network, so the tracked settings also allow git, the SLURM commands and
# push-*: agy's request to run one of them outside the sandbox is then granted
# without a prompt. Force-pushes are on ask, which wins over the git allow;
# the regex rules generated below catch the flag at any position. The
# uv cache grant follows UV_CACHE_DIR (hosts/hostnames/eu.sh moves it).
#
# A command that leaves the sandbox is not checked against read_file rules,
# so regex rules deny any command naming a .secrets path. agy matches a regex
# rule token by token from the start of the command, each token anchored, so
# there is one rule per token position, up to 12.
#
# macOS adds the keys of settings.macos.json, Linux those of settings.linux.json,
# which pin the terminal sandbox on and Auto mode (commands run sandboxed
# without asking; leaving the sandbox is reviewed first).
if [ "$(uname -s)" = Darwin ]; then os_settings="$DOTFILES_AGY/settings.macos.json"; else os_settings="$DOTFILES_AGY/settings.linux.json"; fi
python3 -I - "$GEMINI_DIR/antigravity-cli/settings.json" "$DOTFILES_AGY/settings.json" $os_settings <<'EOF' || exit 1
import json, os, sys

live_path, *tracked_paths = sys.argv[1:]
tracked = {}
for path in tracked_paths:
    with open(path) as f:
        tracked.update(json.load(f))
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
            # A rule tracked under one kind leaves the other kinds, so moving
            # it (allow <-> ask) takes effect in a file merged earlier. A deny
            # added by hand on a host is never removed.
            for other in ("allow", "ask"):
                if other != kind and other in perms:
                    perms[other] = [r for r in perms[other] if r not in rules]
    else:
        live[key] = value

secrets = os.path.expanduser("~/.secrets")
perms = live.setdefault("permissions", {})
for kind in ("allow", "ask", "deny"):
    if kind in perms:
        perms[kind] = [r for r in perms[kind] if ".secrets" not in r]
deny = perms.setdefault("deny", [])
deny.append("read_file(%s)" % secrets)
deny.extend("command(regex:%s)" % " ".join([".*"] * i + [r".*\.secrets.*"]) for i in range(12))
# Force-pushes prompt wherever the flag stands: git, then any tokens, then
# --force*, a short-flag group with f, or a +refspec. Same one-rule-per-token-
# position form as the .secrets rules; ask wins over the command(git) allow.
ask = perms.setdefault("ask", [])
for i in range(1, 8):
    rule = "command(regex:%s)" % " ".join(["git"] + [".*"] * i + [r"(--force.*|-[A-Za-z]*f[A-Za-z]*|\+.+)"])
    if rule not in ask:
        ask.append(rule)
grants = [
    "read_file(%s)" % os.path.expanduser("~/.notifications"),
    "write_file(%s)" % os.path.expanduser("~/.local/share/uv"),
    "write_file(%s)" % (os.environ.get("UV_CACHE_DIR") or os.path.expanduser("~/.cache/uv")),
]
for venv_dir in ("~/.venvs", "~/.venv"):
    path = os.path.expanduser(venv_dir)
    if os.path.lexists(path):
        grants.append("write_file(%s)" % path)
allow = perms.setdefault("allow", [])
for grant in grants:
    if grant not in allow:
        allow.append(grant)

if json.dumps(live, sort_keys=True) != before:
    tmp = live_path + ".tmp"
    with open(os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w") as f:
        json.dump(live, f, indent=2)
        f.write("\n")
    os.replace(tmp, live_path)
    print("  Merged", *tracked_paths, "into", live_path)
EOF
