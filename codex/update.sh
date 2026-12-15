#!/bin/sh
#
# Codex CLI — update the binary to the latest release
#
# The config in ~/.codex is managed by codex/install.sh and is untouched here.
# A codex from OpenAI's standalone installer is upgraded with `codex update`;
# CODEX_NON_INTERACTIVE keeps that installer from prompting, and so from
# uninstalling or adding PATH lines. A codex that npm, bun or Homebrew installed
# is replaced with the standalone build instead (codex/standalone.sh).

set -e

if ! command -v codex >/dev/null 2>&1; then
    echo "  codex: not installed"
    exit 0
fi
case "$(readlink -f "$(command -v codex)" 2>/dev/null)" in
    */.codex/packages/standalone/*) ;;
    *) exec sh "$(dirname "$0")/standalone.sh" ;;
esac
# The NFS home is shared across architectures; skip a codex built for another one
if ! before=$(codex --version 2>/dev/null); then
    echo "  codex: $(command -v codex) does not run on $(uname -m), skipping"
    exit 0
fi
echo "  codex: $before ($(command -v codex))"
# codex update reinstalls even the version it has, so it runs only when the
# latest stable release (where GitHub's latest-release link leads) is another
latest=$(curl -fsSLI -o /dev/null -w '%{url_effective}' https://github.com/openai/codex/releases/latest 2>/dev/null) || latest=
latest=${latest##*/rust-v}
case "$latest" in
    [0-9]*)
        if [ "${before##* }" = "$latest" ]; then
            echo "  codex: up to date"
            exit 0
        fi ;;
esac
CODEX_NON_INTERACTIVE=1 codex update < /dev/null
echo "  codex: $(codex --version 2>/dev/null || echo unknown)"
