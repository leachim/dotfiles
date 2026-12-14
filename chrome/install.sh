#!/usr/bin/env bash
#
# chrome-headless-shell (Chrome for Testing) in ~/.local/share/chrome-headless-shell,
# run through bin/chrome-headless-shell. Installs the current stable build and
# removes the older builds for this platform; script/update reruns it.

set -e -o pipefail

CHS_DIR="$HOME/.local/share/chrome-headless-shell/chrome-headless-shell"
FEED=https://googlechromelabs.github.io/chrome-for-testing/last-known-good-versions-with-downloads.json

# platform names the build directories (and keeps builds apart when the NFS home
# is shared across architectures); cft is Chrome for Testing's name for it.
case "$(uname -s)-$(uname -m)" in
  Darwin-arm64) platform=mac_arm cft=mac-arm64 ;;
  Darwin-x86_64) platform=mac cft=mac-x64 ;;
  Linux-x86_64) platform=linux cft=linux64 ;;
  Linux-aarch64) platform=linux_arm cft=linux-arm64 ;;
  *)
    echo "  chrome-headless-shell: no build for $(uname -s) $(uname -m), skipping"
    exit 0
    ;;
esac

stable=$(curl -fsSL "$FEED" | python3 -I -c '
import json, sys
stable = json.load(sys.stdin)["channels"]["Stable"]
url = next(d["url"] for d in stable["downloads"]["chrome-headless-shell"] if d["platform"] == sys.argv[1])
print(stable["version"], url)' "$cft")
read -r build url <<< "$stable"

dest="$CHS_DIR/$platform-$build"
if [ ! -x "$dest/chrome-headless-shell-$cft/chrome-headless-shell" ]; then
  echo "  chrome-headless-shell: downloading $build"
  mkdir -p "$CHS_DIR"
  # Unpacked next to its destination, so the final mv is a rename
  tmp=$(mktemp -d "$CHS_DIR/.download-XXXXXX")
  trap 'rm -rf "$tmp"' EXIT
  curl -fsSL -o "$tmp/chs.zip" "$url"
  unzip -q "$tmp/chs.zip" -d "$tmp/build"
  if [ ! -x "$tmp/build/chrome-headless-shell-$cft/chrome-headless-shell" ]; then
    echo "  chrome-headless-shell: no chrome-headless-shell-$cft/chrome-headless-shell in $url"
    exit 1
  fi
  rm -rf "$dest"
  mv "$tmp/build" "$dest"
fi

for old in "$CHS_DIR/$platform"-*; do
  if [ "$old" != "$dest" ]; then
    echo "  chrome-headless-shell: removing ${old##*/}"
    rm -rf "$old"
  fi
done

echo "  chrome-headless-shell: $build"
