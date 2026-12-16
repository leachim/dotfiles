#!/usr/bin/env bash
#
# Command-line tools as prebuilt GitHub release binaries, the same set on every
# host (macOS, Linux desktops and clusters): no toolchain in the home quota, no
# compiling on shared login nodes, and a release delay set per tool (TOOLS).
#
# Binaries go into ~/.local/<arch>/bin where that exists (hosts whose NFS home
# is shared across architectures, see hosts/hostnames/), else ~/.local/bin.
# The release tag of each one is recorded next to it, so a rerun downloads only
# what has a newer release.
#
# With DOTFILES_UPGRADE (set by script/update) only tools already installed are
# updated: in the bin dir, or anywhere on PATH (a copy from cargo or Homebrew is
# then replaced by the release binary, which comes first on PATH); without it
# every tool below is installed. On macOS the tools in brew_on_macos are left
# out: their projects publish no macOS build, so the Brewfile has them. Tool names as
# arguments limit a run to those (starship/install.sh runs it with starship).
# --now installs the latest release without the delay:
#   release/install.sh --now fzf
#
# Left out on purpose, upgraded by hand: tmux (a new client cannot talk to a
# running server of another version) and mmseqs/foldseek (a new version can
# change results).

set -e -o pipefail

arch=$(uname -m)
case "$arch" in
  x86_64)        goarch=amd64 ;;
  aarch64|arm64) arch=aarch64 goarch=arm64 ;;
  *) echo "  release binaries: unsupported architecture $arch"; exit 1 ;;
esac
# os: how release file names spell this system (matched ignoring case).
# targets: its Rust target triples, preferred first (a static musl build on Linux).
case "$(uname -s)" in
  Linux)  os=linux targets="$arch-unknown-linux-musl $arch-unknown-linux-gnu" brew_on_macos= ;;
  Darwin) os='(darwin|macos)' targets="$arch-apple-darwin" brew_on_macos=' eza btop ' ;;
  *) echo "  release binaries: unsupported system $(uname -s)"; exit 1 ;;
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
    *) msg="release binaries: $bin_dir is not on PATH; add it in this host's hosts/hostnames/ file (as clariden.sh does)"
       echo "  $msg"
       [ -z "$DOTFILES_WARNINGS" ] || printf '%s\n' "$msg" >> "$DOTFILES_WARNINGS" ;;
  esac
fi
# nvim finds its runtime and parsers relative to its binary, under this prefix
prefix=$(dirname "$bin_dir")
tag_dir="$bin_dir/.release-tags"
mkdir -p "$bin_dir" "$tag_dir"

# name, hours, GitHub repo, attest or -, release asset. hours: how long a
# release file must have been on GitHub before it is installed (0: at once), so
# a compromised release that is found and pulled quickly never arrives; it
# counts from the file's upload, so a file replaced later starts over.
# DOTFILES_MIN_AGE_HOURS, when set, replaces it for every tool. The asset is "rust" for an
# archive named by a Rust target triple (see targets), else an extended regex, matched ignoring case, in which
# {os} stands for this system's name, {arch} for x86_64 or aarch64 and {goarch}
# for its Go name (amd64, arm64). attest: the project publishes GitHub build
# attestations for its release archives, so one is required (see
# verify_attestation).
TOOLS='
gh        0   cli/cli                        attest  ^gh_[0-9.]+_{os}_{goarch}\.(tar\.gz|zip)$
sk        24  skim-rs/skim                   -       rust
bat       24  sharkdp/bat                    -       rust
eza       24  eza-community/eza              -       rust
btop      24  aristocratos/btop              -       rust
fd        24  sharkdp/fd                     attest  rust
delta     24  dandavison/delta               -       rust
zoxide    24  ajeetdsouza/zoxide             attest  rust
rg        24  BurntSushi/ripgrep             attest  rust
tectonic  24  tectonic-typesetting/tectonic  -       rust
fzf       24  junegunn/fzf                   -       ^fzf-[0-9.]+-{os}_{goarch}\.tar\.gz$
nvim      24  neovim/neovim                  -       ^nvim-{os}-({arch}|{goarch})\.tar\.gz$
starship  24  starship/starship              -       rust
jq        24  jqlang/jq                      attest  ^jq-{os}-{goarch}$
'

# GNU date on Linux, BSD date on macOS: seconds since the epoch of an ISO 8601
# UTC time
epoch () {
  date -u -d "$1" +%s 2>/dev/null || date -u -j -f '%Y-%m-%dT%H:%M:%SZ' "$1" +%s
}

# The delay for every tool in place of its hours in TOOLS (--now: 0)
override=${DOTFILES_MIN_AGE_HOURS-}
names=()
for a in "$@"; do
  if [ "$a" = --now ]; then override=0; else names+=("$a"); fi
done
set -- ${names[@]+"${names[@]}"}
case "$override" in
  *[!0-9]*) echo "  release binaries: DOTFILES_MIN_AGE_HOURS must be a number of hours"; exit 1 ;;
esac

# A logged-in gh (the GitHub API and Sigstore) checks attestations. Without
# one, downloads are installed unchecked.
has_gh=
if command -v gh >/dev/null 2>&1 && gh auth token >/dev/null 2>&1; then
  has_gh=1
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
  [ -n "$has_gh" ] || return 0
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

# The asset for this system and architecture; for "rust" the first of targets
# that has an archive.
pick_asset () {
  local spec=$1 assets=$2 target re
  if [ "$spec" = rust ]; then
    for target in $targets; do
      echo "$assets" | grep -E "(^|[-_])$target\.(tar\.gz|tgz|tar\.xz)$" | head -1
    done | head -1
  else
    re=${spec//\{os\}/$os}
    re=${re//\{arch\}/$arch}
    re=${re//\{goarch\}/$goarch}
    echo "$assets" | grep -i -E "$re" | head -1
  fi
}

# The executable in the downloaded file $2: unpacked from an archive, or the
# file itself where a project releases bare binaries (jq). Sets the caller's exe.
unpack () {
  local name=$1 file=$2 dir
  dir=$(dirname "$file")
  case "$file" in
    *.tar.gz|*.tgz|*.tar.xz|*.zip)
      tar -xf "$file" -C "$dir" || return 1
      exe=$(find "$dir" -type f -path "*/bin/$name" | head -1)
      [ -n "$exe" ] || exe=$(find "$dir" -type f -name "$name" | head -1)
      [ -n "$exe" ] ;;
    *) chmod +x "$file" && exe=$file ;;
  esac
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

# The asset for this architecture in release $3, and its age in whole hours
# since upload, from the page GitHub's release view loads (no API rate limit,
# which every user behind a login node's address shares). Sets the caller's
# asset and age; asset is empty when the release has none.
release_asset () {
  local repo=$1 spec=$2 tag=$3 page when
  page=$(curl -fsSL "https://github.com/$repo/releases/expanded_assets/$tag" | tr -d '\n') || return 1
  asset=$(pick_asset "$spec" "$(echo "$page" |
    grep -oE "href=\"/$repo/releases/download/[^\"]*\"" | sed 's|.*/||; s|"$||')")
  [ -n "$asset" ] || return 0
  # Each file's link is followed by its upload time
  when=$(echo "$page" | grep -oE "href=\"/$repo/releases/download/[^\"]*\"|datetime=\"[^\"]*\"" |
    awk -v a="$asset" -F'"' '/^href=/ { n = split($2, p, "/"); hit = (p[n] == a); next } hit { print $2; exit }')
  if [ -z "$when" ]; then
    echo "  no upload time for $asset in $repo $tag"
    return 1
  fi
  if ! when=$(epoch "$when"); then
    echo "  cannot read the upload time of $asset in $repo $tag"
    return 1
  fi
  age=$(( ($(date +%s) - when) / 3600 ))
}

# The newest of the last 10 releases last changed at least the caller's min_age
# hours ago, from the release feed (no API rate limit). The feed also lists prereleases
# (nightly, rc1) and releases of a project's other components
# (tectonic_io_base@0.6.0), so only tags spelled like the latest one count: the
# same prefix followed by a version of digits and dots.
older_release () {
  local repo=$1 latest=$2 feed prefix rest tag when
  feed=$(curl -fsSL "https://github.com/$repo/releases.atom") || return 1
  prefix=${latest%%[0-9]*}
  while read -r tag when; do
    rest=${tag#"$prefix"}
    [ "$prefix$rest" = "$tag" ] && [[ $rest =~ ^[0-9]+(\.[0-9]+)*$ ]] || continue
    when=$(epoch "$when") || continue
    if [ $(( ($(date +%s) - when) / 3600 )) -ge "$min_age" ]; then
      echo "$tag"
      return 0
    fi
  done < <(echo "$feed" | awk -F'[<>]' '
    /<id>tag:github.com,/ { n = split($3, p, "/"); tag = p[n] }
    /<updated>/ && tag != "" { print tag, $3; tag = "" }')
}

# Whether version tag $1 sorts after $2
newer () {
  [ "$1" != "$2" ] && [ "$(printf '%s\n%s\n' "$1" "$2" | sort -V | tail -1)" = "$1" ]
}

# Called on the left of ||, where set -e does not apply: every step checks itself.
install_tool () {
  local name=$1 min_age=$2 repo=$3 attest=$4 spec=$5 tag latest installed asset age tmp exe
  if [ -n "$DOTFILES_UPGRADE" ] && [ ! -e "$bin_dir/$name" ] && ! command -v "$name" >/dev/null 2>&1; then
    return 0
  fi
  # The tag recorded at install; empty for a copy installed some other way
  installed=
  [ -x "$bin_dir/$name" ] && installed=$(cat "$tag_dir/$name" 2>/dev/null)
  # Latest release from the redirect of releases/latest (no API rate limit)
  latest=$(curl -fsSLI -o /dev/null -w '%{url_effective}' "https://github.com/$repo/releases/latest") || return 1
  latest=${latest##*/}
  case "$latest" in ''|latest|releases) echo "  $name: no latest release found for $repo"; return 1 ;; esac
  if [ -n "$installed" ] && [ "$installed" = "$latest" ]; then
    echo "  $name: $latest is the latest"
    # A bindings download that failed after sk was installed is retried here
    if [ "$name" = sk ] && [ ! -f "$HOME/.skim/shell/key-bindings.bash" ]; then
      skim_bindings "$latest" || return 1
    fi
    return 0
  fi
  tag=$latest
  release_asset "$repo" "$spec" "$tag" || return 1
  if [ -z "$asset" ]; then
    echo "  $name: no $(uname -s) $arch release file in $repo $tag"
    return 1
  fi
  if [ "$age" -lt "$min_age" ]; then
    # Too new: the newest release past the delay instead, if that is an upgrade
    tag=$(older_release "$repo" "$latest") || return 1
    if [ -z "$tag" ]; then
      echo "  $name: $latest is $age hours old and none of the last 10 releases is $min_age hours old"
      [ -x "$bin_dir/$name" ]
      return
    fi
    if [ -x "$bin_dir/$name" ] && { [ -z "$installed" ] || ! newer "$tag" "$installed"; }; then
      echo "  $name: keeping ${installed:-the installed copy}, $latest is $age hours old (waits $min_age)"
      return 0
    fi
    release_asset "$repo" "$spec" "$tag" || return 1
    if [ -z "$asset" ]; then
      echo "  $name: no $(uname -s) $arch release file in $repo $tag"
      return 1
    fi
    if [ "$age" -lt "$min_age" ]; then
      echo "  $name: $asset in $tag was uploaded $age hours ago, waiting until it is $min_age"
      [ -x "$bin_dir/$name" ]
      return
    fi
    echo "  $name: $latest is too new, taking $tag"
  fi
  tmp=$(mktemp -d "${TMPDIR:-/tmp}/release.XXXXXX") || return 1
  # Copy next to the target and rename over it: a rename works while the old
  # binary is running, where overwriting in place fails with "Text file busy".
  # The tag is recorded only after the rename, so a failure retries next run.
  if ! { curl -fsSL -o "$tmp/$asset" "https://github.com/$repo/releases/download/$tag/$asset" &&
         verify_attestation "$name" "$repo" "$attest" "$tmp/$asset" &&
         unpack "$name" "$tmp/$asset" &&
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
while read -r name hours repo attest spec; do
  [ -z "$name" ] && continue
  if [ $# -gt 0 ] && ! printf '%s\n' "$@" | grep -qxF "$name"; then
    continue
  fi
  case "$brew_on_macos" in
    *" $name "*) [ $# -eq 0 ] || echo "  $name: no macOS release build, the Brewfile installs it"; continue ;;
  esac
  install_tool "$name" "${override:-$hours}" "$repo" "$attest" "$spec" || failed+=("$name")
done <<< "$TOOLS"

if [ ${#failed[@]} -gt 0 ]; then
  echo "  release binaries failed: ${failed[*]}"
  exit 1
fi
