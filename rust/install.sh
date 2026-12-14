#!/bin/sh
#
# Rust toolchain (via rustup). The Rust command-line tools come from
# release/install.sh as prebuilt binaries.

set -e

if [ -f "$HOME/.cargo/env" ]; then
    echo "  Rust already installed, updating..."
    . "$HOME/.cargo/env"
    rustup update
else
    echo "  Installing Rust via rustup..."
    curl --proto '=https' --tlsv1.2 -sSf https://sh.rustup.rs | sh -s -- -y
fi
