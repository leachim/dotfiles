#!/bin/sh
#
# Codex CLI — update the binary to the latest release
#
# The config in ~/.codex is managed by codex/install.sh and is untouched here.
# `codex update` knows how codex was installed and upgrades it the same way:
# OpenAI's standalone installer (codex/install.sh uses it), or npm, bun or
# Homebrew for an older install. CODEX_NON_INTERACTIVE keeps the standalone
# installer from prompting, and so from uninstalling or adding PATH lines.

set -e

if ! command -v codex >/dev/null 2>&1; then
    echo "  codex: not installed"
    exit 0
fi
# The NFS home is shared across architectures; skip a codex built for another one
if ! before=$(codex --version 2>/dev/null); then
    echo "  codex: $(command -v codex) does not run on $(uname -m), skipping"
    exit 0
fi
echo "  codex: $before ($(command -v codex))"
CODEX_NON_INTERACTIVE=1 codex update < /dev/null
echo "  codex: $(codex --version 2>/dev/null || echo unknown)"
