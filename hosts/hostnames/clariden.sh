#!/bin/bash
# Config for Clariden/Daint cluster nodes (aarch64, matches clariden-*, daint-*)
# Daint.sh is a symlink to this file — both clusters share the same architecture
# GPU nodes available but only used via containers (enroot/docker/podman)
# No module loads needed

# aarch64-specific prefix (shadows ~/.local/bin from hpc.sh)
export PATH="$HOME/.local/aarch64/bin:$PATH"
export LD_LIBRARY_PATH="$HOME/.local/aarch64/lib:${LD_LIBRARY_PATH:-}"
export CPATH="$HOME/.local/aarch64/include:${CPATH:-}"

# Override Starship cluster filesystem detection (/capstor instead of /cluster)
# Any non-empty AI_AGENT means an agent is driving this shell. Each tool sets its
# own name -- Claude Code its own identifier, "codex" and "opencode" from the
# wrappers in aliases/aliases.symlink -- so test for "set at all", never for one
# specific value. Set AI_AGENT=0 to force the human path.
if [ -z "$AI_AGENT" ] || [ "$AI_AGENT" = "0" ]; then
    set_starship_config() {
        if [[ $PWD == /capstor/* ]]; then
            export STARSHIP_CONFIG=~/.starship_nogit.toml
        else
            export STARSHIP_CONFIG=~/.starship.toml
        fi
    }
fi

# Codex without its background app-server daemon: the daemon's socket is in
# node-local /tmp but its state is in the NFS $HOME shared by all login nodes of
# both clusters, so switching nodes leaves it stale and codex refuses to start.
CODEX_NO_DAEMON=1

# Pin each Claude Code session to 4 CPUs (see _claude_run in aliases/aliases.symlink):
# CSCS caps a user at 1000 threads+processes per login node, and an unpinned
# session grows to ~64 threads on the 48-CPU login slice. 10 sessions x 4 = 40 CPUs.
CLAUDE_NCPU=4

# Claude Code temp dir (task outputs, shell cwd files, scratchpads) on iopsstor
# instead of node-local /tmp: CSCS's daily cscs-shared-cleanup deletes /tmp files
# untouched for >1 day, which loses background-task outputs of long sessions, and
# /tmp is tmpfs charged against the per-user memory cgroup. iopsstor's purge is
# 14 days. Per cluster, since clariden and daint share $SCRATCH; Claude wants 0700.
export CLAUDE_CODE_TMPDIR="${SCRATCH:-/iopsstor/scratch/cscs/$USER}/tmp/claude/${CLUSTER_NAME:-$(hostname -s | sed -E 's/-?ln[0-9]+$//')}"
[ -d "$CLAUDE_CODE_TMPDIR" ] || { mkdir -p "$CLAUDE_CODE_TMPDIR" && chmod 700 "$CLAUDE_CODE_TMPDIR"; }

# Per-host codex SQLite DBs. They run in WAL mode, whose -shm index is mmap'd and
# not coherent across NFS clients, so a second host opening the shared
# ~/.codex/state_5.sqlite fails with SQLITE_PROTOCOL ("locking protocol").
# Auth, config and session rollouts stay shared in ~/.codex.
export CODEX_SQLITE_HOME="$HOME/.codex/sqlite/$(hostname -s)"
[ -d "$CODEX_SQLITE_HOME" ] || mkdir -p "$CODEX_SQLITE_HOME"

# Podman-based container runtime (no Docker daemon on Clariden)
# AWS_ACCOUNT is an ECR registry account id, set in ~/.localrc.
aws-login() { aws ecr get-login-password | podman login --username AWS --password-stdin "$AWS_ACCOUNT" ; }
alias d="podman"
alias dima="podman images"
alias dim="podman images -f dangling=false"
alias dps="podman ps"
