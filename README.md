# Dotfiles

Cross-platform dotfiles for macOS and Linux servers. Clone once, run bootstrap, get a consistent environment everywhere.

## Quick Start

```bash
git clone https://github.com/YOUR_USER/dotfiles.git ~/.dotfiles
cd ~/.dotfiles
script/bootstrap
```

Bootstrap will prompt you for:

1. **Git identity** -- name and email (auto-detects credential helper per platform)
2. **Machine role** -- `mac`, `linux-desktop`, or `hpc` (stored locally, not tracked)
3. **Symlinks** -- all `*.symlink` files get linked into `$HOME`
4. **Homebrew** -- installs Homebrew and Brewfile packages (macOS only)
5. **Optional software** -- each prompted individually:
   - Homebrew packages (Brewfile, macOS) -- offered when `script/install` is run on its own
   - Oh My Zsh
   - Vim/Neovim plugins (vim-plug)
   - Tmux plugins (TPM)
   - Starship prompt
   - Rust (via rustup)
   - CLI tools as GitHub release binaries: gh, fzf, nvim, tectonic, starship, rg, sk,
     bat, fd, delta, zoxide, jq, and on Linux eza, btop
   - uv
   - chrome-headless-shell
   - Claude Code config
   - Codex CLI config
   - Ghostty config (links ~/.config/ghostty; the app comes from the Brewfile)
   - Hammerspoon config (links ~/.config/Hammerspoon2/init.js; macOS only, the app comes from the Brewfile)
   - Each automation in `automations/` (launchd agents, hourly, the update daily; macOS only), one prompt per automation
   - opencode config (Linux only)
   - Antigravity CLI (agy) and its config
   - pixi

## Updating

After pulling on a machine that is already set up, run `script/link`. It refreshes
the `*.symlink` files and re-runs the claude/codex/opencode/antigravity/ghostty/hammerspoon config linkers, so new
files in this repo (a new skill, a new config) get linked. It is idempotent and
installs no packages. On macOS it also refreshes the Claude Code and codex managed
sandbox settings: when the tracked copy has changed it prints the diff and asks for sudo.

Run `script/update` to update an existing installation. It runs `script/link`, then
updates each tool it finds installed (the `step` lines at the end of the script list
them). Anything absent is skipped, so it is safe on every host.
Only one run goes at a time: a second one waits until the first has
finished, for 2 hours at most, then goes ahead anyway.

`script/update` only upgrades what is already installed. On macOS `script/install`
also offers the Brewfile (`homebrew/install.sh`), so a formula or cask added there
gets installed. `macos/set-defaults.sh` reapplies the macOS defaults.

On macOS `automations/dotfiles-update` runs `script/update` every day at 10:00 (or
on waking, after a missed run), logging to `~/Library/Logs/dotfiles-update.log`.
Unattended nothing can type a password: an update that needs sudo (a cask that
installs a `.pkg`, a changed Claude Code or codex managed settings file) is skipped
and sent to Pushover as a notification of its own, naming it and the command to
run by hand. Failed steps are sent as one notification, other warnings as another; all
that is still open is sent again every day, until it is dealt with.
A newer version out for less than a day is only logged, marked "grace period":
an app's own updater gets that day to catch up.

## Repository Structure

```
~/.dotfiles/
├── aliases/           Shell aliases and git aliases, for bash and zsh (*.symlink)
├── bash/              Bash config (bash_profile, bashrc)
├── bin/               Executables added to $PATH
├── chrome/            chrome-headless-shell installer (bin/chrome-headless-shell, bin/chrome-fetch)
├── agents/            CLAUDE.md: the instructions every agent (Claude Code, Codex, opencode, agy) links to
├── claude/            Claude Code config (settings.json, accounts/ seeds)
├── codex/             Codex CLI config (config.toml)
├── opencode/          opencode config (opencode.jsonc, agents, commands)
├── antigravity/       Antigravity CLI (agy) installer and config (settings.json, hooks.json)
├── ghostty/           Ghostty config (linked to ~/.config/ghostty)
├── hammerspoon/       Hammerspoon 2 config (init.js linked into ~/.config/Hammerspoon2)
├── git/               Git config, aliases, completion
├── homebrew/          Brewfile and install script
├── hosts/             Role-specific config (mac.sh, linux-desktop.sh, hpc.sh)
├── macos/             macOS defaults, software updates, iTerm2 profile
├── automations/       launchd agents, one folder each with its own install.sh (macOS)
│   ├── mail-trash-read/        Marks Exchange calendar items in Mail's trash as read (hourly at :56)
│   └── notes-reminders-sync/   Apple Notes ↔ Reminders sync (hourly at :55)
├── pixi/              pixi installer
├── release/           CLI tools from GitHub releases (gh, fzf, nvim, tectonic, starship, Rust tools)
├── rust/              Rust toolchain via rustup
├── script/            Bootstrap, install, update, link
├── starship/          Starship prompt config
├── tmux/              Tmux configuration
├── uv/                uv installer
├── vim/               Vim/Neovim config and plugin installer
└── zsh/               Zsh config, Oh My Zsh, PATH, history, keybindings, functions/
```

## How It Works

### Backups

Bootstrap automatically backs up any existing config files before replacing them with symlinks. Backups are stored in a timestamped directory:

```
~/.dotfiles_backup/20260208_143022/
├── .zshrc
├── .vimrc
├── .gitconfig
└── claude/
    └── CLAUDE.md
```

This means running bootstrap on a machine with existing configs is safe -- nothing is lost. Install scripts (Claude Code, Oh My Zsh) use the same backup directory.

### Symlinks

Any file named `*.symlink` gets symlinked to `$HOME/.FILENAME` during bootstrap. For example:

- `zsh/zshrc.symlink` -> `~/.zshrc`
- `vim/vimrc.symlink` -> `~/.vimrc`
- `git/gitconfig.symlink` -> `~/.gitconfig`

### Auto-sourced files

The zsh config (`zshrc.symlink`) automatically sources all `*.zsh` files under
`$DOTFILES` (`~/.dotfiles`). Note `$ZSH` is a different variable -- zshrc points it
at `~/.oh-my-zsh`.

- `path.zsh` -- loaded first (PATH setup)
- `completion.zsh` -- loaded last (after compinit)
- Everything else -- loaded in between

The match is on the exact name `path.zsh`, so a file named `_path.zsh` lands in the
"everything else" pass instead. `zsh/path.zsh` is the single place that orders
the system prefixes, including Homebrew's.

This means adding a new `*.zsh` file to any topic directory picks it up automatically.

### Install scripts

Each `*/install.sh` is run by `script/install` with an interactive prompt. They handle their own platform detection.

### AI coding tools

Four CLIs are configured here: Claude Code (`claude/`), Codex (`codex/`),
opencode (`opencode/`) and Antigravity CLI (`antigravity/`). Each has its own `install.sh`
that installs the CLI if missing and symlinks config out of this repo.

On macOS, agents may write only inside the directory they were started in, so an
agent can edit this repo only when started in `~/.dotfiles`. Network access is
open. On Linux hosts (HPC, bsse) Claude Code and Codex run commands
unconfined, with only their permission rules and prompts; agy keeps its own
terminal sandbox, which its Auto mode needs.

- Claude Code: `claude/install.sh` copies `claude/managed-settings.macos.json` to
  `/Library/Application Support/ClaudeCode/managed-settings.json` (sudo; re-run
  the installer after editing it). It sandboxes Bash: writes only in the project
  and temp dirs, reads in `~` only from the project and `sandbox.filesystem`'s
  allow-list, and nothing from its deny-list (mounted volumes, Safari and Apple
  Mail data). The sandbox does not cover the file tools, so the
  `bin/claude-write-guard` hook applies the same rules to them. GitHub ssh
  remotes are rewritten to HTTPS with `gh` as credential helper, because ssh
  cannot pass the sandbox proxy; other ssh remotes do not work from Claude on
  macOS. The file also carries iTerm2's Claude Code status hooks.
- Codex: on macOS its `:workspace`-based permission profile limits writes to the
  workspace and temp dirs, and `codex/install.sh` copies
  `codex/requirements.macos.toml` to `/etc/codex/requirements.toml` (sudo),
  which rejects full-access sandbox modes however codex is launched. On Linux
  (`codex/config.linux.toml`) it runs with `:danger-full-access`, no sandbox, and
  asks only for what `codex/rules/ask.rules` marks `prompt` (deletes such as
  `rm`, `git rm`, `git clean`, `git branch -D`, and force-pushes whose flag
  comes before the refspec); other approval requests are declined unasked;
  the old `confined` profile stays in the file, unused, for switching back.
- opencode has no sandbox. On macOS `script/install` does not offer it, its
  installer skips, and the shell wrapper refuses to start it.
- Antigravity CLI (`agy`, which replaced Gemini CLI when Google closed that to
  personal accounts). `antigravity/install.sh` downloads the binary the way
  Google's installer does (release manifest, SHA-512 check) but skips its
  `agy install` step, which appends a PATH line to every shell profile. On
  Linux it goes to `~/.local/bin/agy` and runs in its own terminal sandbox:
  `antigravity/settings.linux.json` pins `enableTerminalSandbox` on and the
  mode to `auto`. On macOS it
  goes to `~/.local/libexec/agy`, off PATH, and the `agy()` wrapper runs the
  whole process under `codex sandbox` with the profile `agy` of
  `codex/requirements.macos.toml`: the codex boundary plus write access to
  `~/.gemini`. agy's own terminal sandbox is not used there: it has no
  root-owned settings, an approved command leaves it, and Seatbelt does not
  nest, so `antigravity/settings.macos.json` starts agy in `accept-edits`
  mode instead of `auto`, which would switch it on. Inside the sandbox agy
  cannot open a browser and cannot replace its binary (`script/update` does).
  CodexBar reads agy's usage by running the binary itself, outside the
  sandbox, and finds it through `ANTIGRAVITY_CLI_PATH`: the installer loads
  the launchd agent `local.antigravity-cli-path`, which sets it for GUI apps
  at login and then starts CodexBar (whose own Launch at Login must be off, or
  it races the agent and misses the value), and `aliases/aliases.symlink` exports it for shells. Sign in once
  outside it with `~/.local/libexec/agy`; `codex sandbox --log-denials` shows
  what a failing command was refused. agy keeps its config below `~/.gemini`: the installer links
  `GEMINI.md` and `config/hooks.json`, and merges `antigravity/settings.json`
  into `antigravity-cli/settings.json`, a file agy rewrites itself. The merged
  `permissions.deny` rules refuse `sudo` and host control, `gh repo delete`,
  reads of `~/.secrets` and any command that names a `.secrets` path.
  `permissions.allow` makes `~/.notifications` readable and `~/.local/share/uv`,
  the uv cache (`UV_CACHE_DIR`, else `~/.cache/uv`), `~/.venvs` and `~/.venv`
  writable inside agy's terminal sandbox, and grants without a prompt agy's
  request to run `git`, SLURM (`squeue`, `sacct`, `sinfo`, `scontrol`,
  `sbatch`, `srun`, `scancel`) and `push-*` outside it, on every host.
  `permissions.ask` holds force-pushes and wins over the `git` allow. On Alps, the `agy()` wrapper passes
  the current project's `Results`/`Data` scratch folders via `--add-dir`
  (`codex_project_dirs`). A command
  the user approves to run outside the sandbox is checked only by the regex
  rules, which simple indirection defeats. `hooks.json`
  carries the Pushover ping for a turn of 60 s or more through
  `bin/claude-notify --agy` (`PreInvocation`/`Stop`); agy has no hook event
  for an approval prompt or a question, so those are not pinged. `settings.json` also sets the status line,
  `antigravity/statusline.py`, laid out like the Claude Code and Codex ones.
  Sign in by
  running `agy` once: over SSH it prints a URL to open locally and takes the
  code back. `agy-api` (eu) runs it on the key in `~/.secrets/gemini` instead.

Claude Code, Codex, opencode and Antigravity CLI share one set of instructions.
`agents/CLAUDE.md` is the single source, linked to `~/.claude/CLAUDE.md`,
`~/.codex/AGENTS.md`, `~/.config/opencode/AGENTS.md` and `~/.gemini/GEMINI.md`,
so the personality and safety rules cannot drift apart. Edit that one file to
change all four.

Only config files are linked, never whole tool directories. `~/.codex` is ~945MB
of installed packages, auth tokens and session history, so just `config.toml` is
symlinked out of it. Codex edits that file in place and preserves comments, so
the symlink survives its writes -- but its own bookkeeping (project trust levels,
model migration notices, TUI counters) is written back into the repo and shows up
as diffs. Project trust entries are per-machine; ones whose path is absent on the
current host are inert, so the union across machines is harmless.

opencode's config lives under `$XDG_CONFIG_HOME/opencode` (default
`~/.config/opencode`), not in `$HOME`, so it is linked by `opencode/install.sh`
rather than by the `*.symlink` mechanism. `opencode/opencode.jsonc` restates the
safety rules as tool-enforced permissions (`ask` on commits, pushes and `rm`;
`deny` on `sudo` and host control), so they hold even when the prompt is ignored.
`opencode/agent/` and `opencode/command/` are linked in and ready for custom
agents and slash commands -- see `opencode/README.md`.

No credentials are tracked. Each machine authenticates on its own:
`~/.local/share/opencode/auth.json` for opencode, and the respective login flow
for the others. To use OpenRouter with opencode, set `OR_OPENCODE_API_KEY` in
`~/.secrets/opencode`; the `opencode()` wrapper loads that file in a subshell and
`opencode.jsonc` reads it as `{env:OR_OPENCODE_API_KEY}`, never storing the key.

#### AI_AGENT

`AI_AGENT` marks a shell as agent-driven and names the tool. `hosts/*.sh` check
it to skip slow cluster module loads. It does not gate credentials — see
[Credentials](#credentials).

| Tool | Value | Set by |
|------|-------|--------|
| Claude Code | `claude-code_<version>_agent` | Claude Code itself; its own value wins over any `env` in settings |
| Codex | `codex` | `codex()` wrapper, plus `shell_environment_policy` in `codex/config.toml` |
| opencode | `opencode` | `opencode()` wrapper in `aliases/aliases.symlink` |
| Antigravity CLI | `agy` | `agy()` wrapper in `aliases/aliases.symlink` |

The checks test whether `AI_AGENT` is set at all, not for one specific value,
because the tools name themselves differently. Set `AI_AGENT=0` to force the
human path.

Verify from inside an agent session:

```sh
echo "$AI_AGENT"                       # names the tool
env | grep -cE '_(TOKEN|KEY)='         # should print: 0
```

### Machine roles

The `hosts/` directory contains role-specific shell config. During bootstrap you pick a role, which gets written to `host_role` (gitignored). Your shell sources `hosts/<role>.sh` on startup.

Available roles:

| Role | Platform | Purpose |
|------|----------|---------|
| `mac` | macOS | macOS-specific setup |
| `linux-desktop` | Linux | Wayland/Sway desktop session |
| `hpc` | Linux | HPC cluster paths |

Add new roles by creating a file in `hosts/` and selecting it during bootstrap.

### Per-machine overrides

Non-secret per-machine variables (one-off paths, feature flags, account ids) go
in `~/.localrc`. It is sourced by bash and zsh, inherited by every child
process, and not tracked. See `localrc.symlink.example`.

### Credentials

Credentials go in `~/.secrets/<service>` — one file per service, dir 700, files
600, outside the repo. Nothing exports them, so they are absent from a shell
until asked for:

```sh
secrets                 # every service, into your interactive shell
secrets openrouter      # just that one
```

| File | Used by |
|------|---------|
| `~/.secrets/cloudflare` | `claude-op`, wrangler |
| `~/.secrets/openrouter` | `claude-op` |
| `~/.secrets/opencode` | `opencode()` |
| `~/.secrets/gemini` | `agy-api` |
| `~/.secrets/github` | nothing — drop it once `gh auth login` is in use |

Each wrapper names only the services its tool needs, so no tool sees another
tool's keys. All four agent configs deny read access to `~/.secrets` and leave `.env`
readable, so job environment variables can be wired up; opencode denies `.env` out of
the box, so `opencode.jsonc` allows it back explicitly.

`~/.notifications` is the one credential folder the agents may read: it holds
`pushover` (`PUSHOVER_API_TOKEN`, `PUSHOVER_USER_KEY`), which `bin/push` and
`push-route` read directly, and `telegram` (`TELEGRAM_CHANNELBOT_ID`), which
`bin/push-telegram` reads, so pings work from inside every sandbox.

## Platform Support

| Feature | macOS | Linux |
|---------|-------|-------|
| Shell config (zsh/bash) | Yes | Yes |
| Vim/Neovim | Yes | Yes |
| Tmux | Yes | Yes |
| Git config | Yes | Yes |
| Starship prompt | GitHub release binary | GitHub release binary |
| Rust | rustup | rustup |
| gh, nvim, fzf, tectonic, rg… | GitHub release binaries | GitHub release binaries |
| pixi | Optional | Optional |
| Homebrew + Brewfile | Yes | -- |
| macOS defaults | Yes | -- |
| Claude Code | Yes | Yes |
| Codex CLI | Yes | Yes |
| opencode | -- | Yes |
| Antigravity CLI | Yes | Yes |

## Where each tool comes from

There is no single manifest: each source below has its own list. `script/update`
upgrades everything here except the rows marked by hand.

| Tool | macOS | Linux | Defined in |
|------|-------|-------|------------|
| gh, fzf, nvim, tectonic, starship, rg, sk, bat, fd, delta, zoxide, jq | GitHub release binary | GitHub release binary | `release/install.sh` |
| eza, btop | Brewfile (no macOS release build) | GitHub release binary | `homebrew/Brewfile.symlink`, `release/install.sh` |
| Rust toolchain | rustup | rustup (not on the clusters) | `rust/install.sh` |
| uv, its Pythons and tools | standalone installer | standalone installer | `uv/install.sh` |
| pixi | pixi installer | pixi installer | `pixi/install.sh` |
| claude, codex, agy | vendor installer | vendor installer, into `~/.local/bin` | `claude/install.sh`, `codex/install.sh`, `antigravity/install.sh` |
| opencode | -- | vendor installer, into `~/.opencode` | `opencode/install.sh` |
| chrome-headless-shell | Chrome for Testing download | Chrome for Testing download | `chrome/install.sh` |
| Vim, tmux and zsh plugins | vim-plug, TPM, oh-my-zsh | same | `vim/`, `tmux/`, `zsh/` |
| tmux | Brewfile, upgraded by hand | by hand | -- |
| mmseqs, foldseek | -- | by hand: a new version can change results | -- |
| Hammerspoon, Spokenly, Vorssaint | Brewfile, then their own updaters, without delay | -- | `homebrew/Brewfile.symlink`, `macos/set-defaults.sh` |
| Other CLI tools and apps (ffmpeg, awscli, casks...) | Brewfile | system packages | `homebrew/Brewfile.symlink` |

`script/update` never upgrades tmux, on any host: a new client cannot talk to a
running server of another version, so an upgrade cuts off every open session.
It warns when a newer release is out; upgrade by hand when no tmux server is
running (`brew upgrade tmux` on macOS).

`codex/install.sh` and `script/update` replace a codex that npm, bun or Homebrew
installed with OpenAI's standalone build (`codex/standalone.sh`), which `codex
update` then keeps current.

Release binaries go into `~/.local/<arch>/bin` on a home shared across
architectures (one where any `~/.local/<arch>/bin` exists) and into
`~/.local/bin` otherwise; uv's installer follows the same rule. With a
logged-in `gh`, a release archive is installed only if its GitHub build
attestation verifies, for the tools whose projects publish them (gh, rg, fd,
zoxide, jq; the `attest` column in `release/install.sh`); the others are trusted
over HTTPS alone. A release file is installed only once it has been on GitHub
for the hours in the `hours` column of `release/install.sh`
(`DOTFILES_MIN_AGE_HOURS` replaces them all, 0 to skip the wait, or
`release/install.sh --now <tool>` for one run): while the latest is younger,
the newest of its last 10 releases past the wait is taken instead (found in
the project's release feed, so no `gh` is needed).

Homebrew formulae and casks wait the hours `homebrew/delays` gives them (3 for
any not listed): `script/update` upgrades one only once its current version
has been in its tap that long (the last commit to its file in the tap's
repository, looked up with a logged-in `gh`; without one only those with 0
hours are upgraded). Older versions are not available from Homebrew, so a held
one stays on the installed version; formulae that use it wait with it. `brew
upgrade <name>` by hand skips the wait. Everything else is updated as soon as a
new version is out: vendor-updated tools (claude, codex, agy, opencode, pixi,
uv), plugins, and the apps that update themselves (`auto_updates` casks such as
Hammerspoon, Spokenly, Vorssaint, Firefox, Signal, Zotero). `script/update`
warns as soon as one of these is behind its cask, and when `gh` is not logged
in.

`macos/apps` lists the apps on the Mac that brew does not install, grouped by
how they were installed, with how the latest version of each is found: a cask (`cask:<token>`), a GitHub release
(`github:<owner>/<repo>`) or the App Store (`appstore`), or `-` for one only
recorded. `script/update` warns as soon as a newer version of a checked one is
out. With the Brewfile it records what is on the Mac: `script/update` also warns
about a formula or cask installed but not in the Brewfile.
`~/.local/bin` comes first on PATH on every host. The claude, codex and agy installers,
and the `python3.x` links uv makes, always write there: on a shared home those
work on one architecture only.

## Prerequisites

Install these before running bootstrap:

- `git`
- `curl`
- `zsh` (or use bash -- both are configured)
- `vim` or `neovim` (optional, for plugin install)

On macOS, Homebrew handles most dependencies. On Linux, install via your package manager.
