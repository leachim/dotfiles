#!/usr/bin/env bash
#
# The Rust command-line tools as prebuilt GitHub release binaries, for Linux
# hosts without cargo (the clusters): no toolchain in the home quota and no
# compiling on shared login nodes. Hosts with cargo use rust/install.sh and
# cargo install-update instead; macOS uses Homebrew.
#
# Binaries go into ~/.local/<arch>/bin where that exists (hosts whose NFS home
# is shared across architectures, see hosts/hostnames/), else ~/.local/bin.
# The release tag of each one is recorded next to it, so a rerun downloads only
# what has a newer release.
#
# With DOTFILES_UPGRADE (set by script/update) only tools already in the bin dir
# are updated; without it every tool below is installed.

set -e -o pipefail

if [ "$(uname -s)" != Linux ]; then
  echo "  release binaries: Linux only (macOS uses Homebrew)"
  exit 0
fi
# script/update skips this when cargo exists, so copies made here would never be
# updated, and ~/.local/bin comes before ~/.cargo/bin on PATH
if command -v cargo >/dev/null 2>&1; then
  echo "  release binaries: cargo is installed, rust/install.sh manages these tools"
  exit 0
fi

arch=$(uname -m)
case "$arch" in
  x86_64|aarch64) ;;
  *) echo "  release binaries: unsupported architecture $arch"; exit 1 ;;
esac

bin_dir="$HOME/.local/bin"
[ -d "$HOME/.local/$arch/bin" ] && bin_dir="$HOME/.local/$arch/bin"
tag_dir="$bin_dir/.release-tags"
mkdir -p "$bin_dir" "$tag_dir"

# binary name, GitHub repo
TOOLS="
sk      skim-rs/skim
bat     sharkdp/bat
fd      sharkdp/fd
eza     eza-community/eza
delta   dandavison/delta
zoxide  ajeetdsouza/zoxide
rg      BurntSushi/ripgrep
"

# The asset for this architecture: a static musl build if there is one, else gnu.
# Tarballs only; eza's _no_libgit variant is skipped.
pick_asset () {
  local assets=$1 libc
  for libc in musl gnu; do
    echo "$assets" | grep -E "(^|[-_])$arch-unknown-linux-$libc\.(tar\.gz|tgz|tar\.xz)$" | head -1
  done | head -1
}

# Called on the left of ||, where set -e does not apply: every step checks itself.
install_tool () {
  local name=$1 repo=$2 tag assets asset tmp exe
  if [ -n "$DOTFILES_UPGRADE" ] && [ ! -e "$bin_dir/$name" ]; then
    return 0
  fi
  # Latest release from the redirect of releases/latest, and its assets from the
  # page GitHub's release view loads: neither counts against the API rate limit,
  # which every user behind a login node's address shares.
  tag=$(curl -fsSLI -o /dev/null -w '%{url_effective}' "https://github.com/$repo/releases/latest") || return 1
  tag=${tag##*/}
  case "$tag" in ''|latest|releases) echo "  $name: no latest release found for $repo"; return 1 ;; esac
  if [ -x "$bin_dir/$name" ] && [ "$(cat "$tag_dir/$name" 2>/dev/null)" = "$tag" ]; then
    echo "  $name: $tag is the latest"
    # A bindings download that failed after sk was installed is retried here
    if [ "$name" = sk ] && [ ! -f "$HOME/.skim/shell/key-bindings.bash" ]; then
      skim_bindings "$tag" || return 1
    fi
    return 0
  fi
  assets=$(curl -fsSL "https://github.com/$repo/releases/expanded_assets/$tag" |
    grep -oE "href=\"/$repo/releases/download/[^\"]*\"" | sed 's|.*/||; s|"$||') || return 1
  asset=$(pick_asset "$assets")
  if [ -z "$asset" ]; then
    echo "  $name: no $arch Linux tarball in $repo $tag"
    return 1
  fi
  tmp=$(mktemp -d) || return 1
  # Copy next to the target and rename over it: a rename works while the old
  # binary is running, where overwriting in place fails with "Text file busy".
  # The tag is recorded only after the rename, so a failure retries next run.
  if ! { curl -fsSL -o "$tmp/$asset" "https://github.com/$repo/releases/download/$tag/$asset" &&
         tar -xf "$tmp/$asset" -C "$tmp" &&
         exe=$(find "$tmp" -type f -name "$name" | head -1) && [ -n "$exe" ] &&
         "$exe" --version >/dev/null 2>&1 &&
         cp "$exe" "$bin_dir/.$name.new" &&
         chmod +x "$bin_dir/.$name.new" &&
         mv -f "$bin_dir/.$name.new" "$bin_dir/$name" &&
         echo "$tag" > "$tag_dir/$name"; }; then
    echo "  $name: installing $asset failed"
    rm -rf "$tmp" "$bin_dir/.$name.new"
    return 1
  fi
  rm -rf "$tmp"
  echo "  $name: installed $tag ($asset)"
  if [ "$name" = sk ]; then
    skim_bindings "$tag" || return 1
  fi
}

# bashrc sources ~/.skim/shell/key-bindings.bash; fetch it from the same release
# as sk (script/update refreshes it only once it exists)
skim_bindings () {
  local file="$HOME/.skim/shell/key-bindings.bash"
  mkdir -p "$(dirname "$file")" &&
    curl -fsSL -o "$file.tmp" "https://raw.githubusercontent.com/skim-rs/skim/$1/shell/key-bindings.bash" &&
    mv -f "$file.tmp" "$file" &&
    echo "  sk: key-bindings $1"
}

failed=()
while read -r name repo; do
  [ -z "$name" ] && continue
  install_tool "$name" "$repo" || failed+=("$name")
done <<< "$TOOLS"

if [ ${#failed[@]} -gt 0 ]; then
  echo "  release binaries failed: ${failed[*]}"
  exit 1
fi
