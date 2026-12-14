#!/bin/sh
#
# uv (standalone installer; script/update self-updates it where its receipt says)

if command -v uv >/dev/null 2>&1; then
  echo "  uv: already installed ($(uv --version))"
  exit 0
fi

# Into ~/.local/bin, or on a home shared across architectures (any
# ~/.local/<arch>/bin) into this architecture's own dir, as release/install.sh
# does: ~/.local/bin comes first on PATH on every host.
bin_dir="$HOME/.local/bin"
for d in "$HOME/.local/x86_64/bin" "$HOME/.local/aarch64/bin"; do
  [ -d "$d" ] && bin_dir="$HOME/.local/$(uname -m)/bin"
done

echo "  uv: installing into $bin_dir"
# Shell rc files are symlinks into this repo; PATH comes from profile.symlink
curl -LsSf https://astral.sh/uv/install.sh | env UV_NO_MODIFY_PATH=1 UV_INSTALL_DIR="$bin_dir" sh

# The pipeline's status is sh's, which hides a failed download
"$bin_dir/uv" --version
