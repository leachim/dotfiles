#!/usr/bin/env bash
#
# Command-line tools as prebuilt GitHub release binaries, on every Linux host
# (clusters and desktops): no toolchain in the home quota and no compiling on
# shared login nodes. macOS gets its tools from Homebrew instead.
#
# Binaries go into ~/.local/<arch>/bin where that exists (hosts whose NFS home
# is shared across architectures, see hosts/hostnames/), else ~/.local/bin.
# The release tag of each one is recorded next to it, so a rerun downloads only
# what has a newer release.
#
# With DOTFILES_UPGRADE (set by script/update) only tools already in the bin dir
# are updated; without it every tool below is installed. Tool names as
# arguments limit a run to those (starship/install.sh runs it with starship).
#
# Left out on purpose, upgraded by hand: tmux (a new client cannot talk to a
# running server of another version) and mmseqs/foldseek (a new version can
# change results).

set -e -o pipefail

if [ "$(uname -s)" != Linux ]; then
  echo "  release binaries: Linux only (macOS uses Homebrew)"
  exit 0
fi

arch=$(uname -m)
case "$arch" in
  x86_64)  goarch=amd64 ;;
  aarch64) goarch=arm64 ;;
  *) echo "  release binaries: unsupported architecture $arch"; exit 1 ;;
esac

# A home with any ~/.local/<arch>/bin is shared across architectures: then this
# architecture gets its own dir too, never ~/.local/bin. Every host has
# ~/.local/bin first on PATH (bash/bashrc.symlink, zsh/zshrc.symlink), so a
# binary there for one architecture would shadow the other's own and fail to run.
bin_dir="$HOME/.local/bin"
for d in "$HOME"/.local/x86_64/bin "$HOME"/.local/aarch64/bin; do
  [ -d "$d" ] && bin_dir="$HOME/.local/$arch/bin"
done
if [ ! -d "$bin_dir" ] && [ -n "$DOTFILES_UPGRADE" ]; then
  echo "  release binaries: $bin_dir does not exist, nothing to update"
  exit 0
fi
if [ "$bin_dir" != "$HOME/.local/bin" ]; then
  case ":$PATH:" in
    *":$bin_dir:"*) ;;
    *) echo "  release binaries: warning: $bin_dir is not on PATH; add it in this host's hosts/hostnames/ file (as clariden.sh does)" ;;
  esac
fi
# nvim finds its runtime and parsers relative to its binary, under this prefix
prefix=$(dirname "$bin_dir")
tag_dir="$bin_dir/.release-tags"
mkdir -p "$bin_dir" "$tag_dir"

# Tools marked cargo are left to cargo on hosts that have it (rust/install.sh,
# then cargo install-update in script/update): ~/.local/bin comes before
# ~/.cargo/bin on PATH, so a copy made here would shadow cargo's and never be
# updated by it.
has_cargo=
command -v cargo >/dev/null 2>&1 && has_cargo=1

# name, GitHub repo, cargo or -, attest or -, release asset. The asset is
# "rust" for an <arch>-unknown-linux-{musl,gnu} tarball, else an extended regex
# in which {arch} stands for uname -m and {goarch} for its Go name (amd64,
# arm64). attest: the project publishes GitHub build attestations for its
# release archives, so one is required (see verify_attestation).
TOOLS='
sk        skim-rs/skim                   cargo  -       rust
bat       sharkdp/bat                    cargo  -       rust
fd        sharkdp/fd                     cargo  attest  rust
eza       eza-community/eza              cargo  -       rust
delta     dandavison/delta               cargo  -       rust
zoxide    ajeetdsouza/zoxide             cargo  attest  rust
rg        BurntSushi/ripgrep             cargo  attest  rust
tectonic  tectonic-typesetting/tectonic  -      -       rust
gh        cli/cli                        -      attest  ^gh_[0-9.]+_linux_{goarch}\.tar\.gz$
fzf       junegunn/fzf                   -      -       ^fzf-[0-9.]+-linux_{goarch}\.tar\.gz$
nvim      neovim/neovim                  -      -       ^nvim-linux-({arch}|{goarch})\.tar\.gz$
starship  starship/starship              -      -       rust
'

# Attestations are checked with a logged-in gh (the GitHub API and Sigstore);
# without one, downloads are installed unchecked, as before.
can_attest=
if command -v gh >/dev/null 2>&1 && gh auth token >/dev/null 2>&1; then
  can_attest=1
else
  echo "  release binaries: no logged-in gh, attestations are not checked"
fi

# A GitHub build attestation proves the archive was built by a workflow in the
# project's own repository, so a release file swapped or altered after the
# build fails. A changed file has a digest no attestation names, which looks
# the same as a project that publishes none: so for tools marked attest a
# missing one fails too; for the others one is verified when found.
verify_attestation () {
  local name=$1 repo=$2 required=$3 file=$4 digest out
  [ -n "$can_attest" ] || return 0
  digest=$(sha256sum "$file" | awk '{ print $1 }') || return 1
  if ! out=$(gh api "repos/$repo/attestations/sha256:$digest" --jq '.attestations | length' 2>&1); then
    case "$out" in
      *"Not Found"*) out=0 ;;
      *) echo "  $name: attestation lookup failed: $(echo "$out" | tail -1)"; return 1 ;;
    esac
  fi
  if [ "$out" = 0 ]; then
    if [ "$required" = attest ]; then
      echo "  $name: no attestation for $(basename "$file") (sha256 $digest), though $repo publishes them"
      return 1
    fi
    return 0
  fi
  if ! out=$(gh attestation verify "$file" --repo "$repo" 2>&1); then
    echo "  $name: attestation of $(basename "$file") did not verify against $repo: $(echo "$out" | tail -1)"
    return 1
  fi
  echo "  $name: attestation verified"
}

# The asset for this architecture. For "rust": a static musl build if there is
# one, else gnu; tarballs only, so eza's _no_libgit variant is skipped.
pick_asset () {
  local spec=$1 assets=$2 libc re
  if [ "$spec" = rust ]; then
    for libc in musl gnu; do
      echo "$assets" | grep -E "(^|[-_])$arch-unknown-linux-$libc\.(tar\.gz|tgz|tar\.xz)$" | head -1
    done | head -1
  else
    re=${spec//\{arch\}/$arch}
    re=${re//\{goarch\}/$goarch}
    echo "$assets" | grep -E "$re" | head -1
  fi
}

# nvim's release is a tree: bin/nvim plus lib/nvim (parsers) and
# share/nvim/runtime. Each directory is staged next to its target and renamed
# into place, as the binaries are; the old one is renamed aside first, since on
# the NFS home a directory with a file still open in it (a running nvim) cannot
# be deleted. Leftovers from earlier runs are deleted once nothing holds them.
install_nvim_tree () {
  local root=$1 d stamp
  stamp=$(date +%Y%m%d%H%M%S)
  for d in lib/nvim share/nvim/runtime; do
    rm -rf "$prefix/$d".old-* 2>/dev/null || true
    [ -d "$root/$d" ] || { echo "  nvim: $d missing in the release"; return 1; }
    mkdir -p "$prefix/$(dirname "$d")" &&
      rm -rf "$prefix/$d.new" &&
      cp -R "$root/$d" "$prefix/$d.new" || return 1
  done
  for d in lib/nvim share/nvim/runtime; do
    if [ -e "$prefix/$d" ]; then
      mv "$prefix/$d" "$prefix/$d.old-$stamp" || return 1
    fi
    mv "$prefix/$d.new" "$prefix/$d" || return 1
    rm -rf "$prefix/$d.old-$stamp" 2>/dev/null || true
  done
}

# Called on the left of ||, where set -e does not apply: every step checks itself.
install_tool () {
  local name=$1 repo=$2 attest=$3 spec=$4 tag assets asset tmp exe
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
  asset=$(pick_asset "$spec" "$assets")
  if [ -z "$asset" ]; then
    echo "  $name: no $arch Linux tarball in $repo $tag"
    return 1
  fi
  tmp=$(mktemp -d) || return 1
  # Copy next to the target and rename over it: a rename works while the old
  # binary is running, where overwriting in place fails with "Text file busy".
  # The tag is recorded only after the rename, so a failure retries next run.
  if ! { curl -fsSL -o "$tmp/$asset" "https://github.com/$repo/releases/download/$tag/$asset" &&
         verify_attestation "$name" "$repo" "$attest" "$tmp/$asset" &&
         tar -xf "$tmp/$asset" -C "$tmp" &&
         exe=$(find "$tmp" -type f -path "*/bin/$name" | head -1) &&
         { [ -n "$exe" ] || exe=$(find "$tmp" -type f -name "$name" | head -1); } &&
         [ -n "$exe" ] &&
         "$exe" --version >/dev/null 2>&1 &&
         cp "$exe" "$bin_dir/.$name.new" &&
         chmod +x "$bin_dir/.$name.new" &&
         { [ "$name" != nvim ] || install_nvim_tree "$(dirname "$(dirname "$exe")")"; } &&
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

for name in "$@"; do
  if ! echo "$TOOLS" | awk '{ print $1 }' | grep -qxF "$name"; then
    echo "  release binaries: unknown tool $name"
    exit 1
  fi
done

failed=()
cargo_tools=()
while read -r name repo cargo attest spec; do
  [ -z "$name" ] && continue
  if [ $# -gt 0 ] && ! printf '%s\n' "$@" | grep -qxF "$name"; then
    continue
  fi
  if [ "$cargo" = cargo ] && [ -n "$has_cargo" ]; then
    cargo_tools+=("$name")
    continue
  fi
  install_tool "$name" "$repo" "$attest" "$spec" || failed+=("$name")
done <<< "$TOOLS"

if [ ${#cargo_tools[@]} -gt 0 ]; then
  echo "  cargo is installed, left to it: ${cargo_tools[*]}"
fi
if [ ${#failed[@]} -gt 0 ]; then
  echo "  release binaries failed: ${failed[*]}"
  exit 1
fi
