#!/bin/bash
#
# Tmux Plugin Manager (TPM) and the plugins in tmux.conf

set -e

if ! command -v tmux >/dev/null 2>&1; then
  echo "  tmux: not installed"
  exit 1
fi

TPM_DIR="$HOME/.tmux/plugins/tpm"
if [ ! -d "$TPM_DIR" ]; then
  git clone https://github.com/tmux-plugins/tpm "$TPM_DIR"
fi

# Install plugins headlessly
"$TPM_DIR/bin/install_plugins"

# Local fix for tmux-resurrect (tested by test-resurrect-empty-title.sh): a pane with an
# empty title loses its directory on restore. Applied unless already present.
RESURRECT_DIR="$HOME/.tmux/plugins/tmux-resurrect"
PATCH="$(cd "$(dirname "$0")" && pwd)/resurrect-empty-title.patch"
if [ -d "$RESURRECT_DIR" ] && ! git -C "$RESURRECT_DIR" apply --check -R "$PATCH" 2>/dev/null; then
  git -C "$RESURRECT_DIR" apply "$PATCH" && echo "  tmux-resurrect: applied empty-title patch" \
    || echo "  tmux-resurrect: empty-title patch no longer applies; check upstream"
fi
