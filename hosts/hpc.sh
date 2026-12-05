#!/bin/bash
# Configuration for HPC cluster environments

# Core dumps off. Login nodes have `ulimit -c unlimited` and core_pattern=core_%h_%p,
# so any crash (python, an agent CLI, ...) writes a multi-GB core_<host>_<pid> into the
# cwd on a shared filesystem. Set shell-wide so every child process inherits it.
# Re-enable per shell with `ulimit -c unlimited` when a core is actually wanted.
ulimit -c 0 2>/dev/null || true

# Cluster-specific paths
export PATH="$HOME/.local/bin:$PATH"
export PATH=/iopsstor/scratch/cscs/mschneider/tools/cuda-12.9/bin:$HOME/.claude/local:$PATH
export XDG_CONFIG_HOME="$HOME/.config"

# uv cache ON $HOME, deliberately (2026-11-18). With the cache on scratch, uv could
# not hardlink across filesystems and copied every wheel into each venv: 11 venvs
# took 37 GB / 300k inodes of the 50 GB / 500k /vast quota. Cache and venvs on the
# same filesystem share files via hardlinks (~15 GB deduplicated). Deleting cache
# entries frees nothing while a venv still links them, but it does break sharing:
# venvs built later get fresh copies instead of links to what the pruned cache held.
export UV_CACHE_DIR="$HOME/.cache/uv"
export UV_LINK_MODE=hardlink

# Bytecode off $HOME (2026-12-05): .pyc files and __pycache__ dirs were ~27k of the
# 500k /vast inode quota. Python >= 3.8 then reads and writes bytecode only under this
# prefix. On iopsstor, not ritom: many ranks reading small files at import is fine on
# Lustre; purged files are simply recompiled on the next import.
if [ -d "/iopsstor/scratch/cscs/$USER" ]; then
    export PYTHONPYCACHEPREFIX="/iopsstor/scratch/cscs/$USER/CACHE/pycache"
fi

# GPU
alias nsmi="nvidia-smi"

# Slurm shortcuts (qsq* = squeue, qw* = watch, sqg = GPU detail)
alias qsq="squeue -u \$(whoami) -o \"%.18i %.12P %.20j %.3T %.12M %.10l %.6D %.4C %R\""
alias qsqa='squeue -o "%.18i %.12P %.20j %.8u %.3T %.12M %.10l %.6D %.4C %.16b %R" | sed "1!s/gres\/gpu:[^:]*://g; 1!s/N\/A/0/g"'
alias qsqd="squeue -u \$(whoami) -o \"%.14i %.20j %.2t %.10M %.9l %.5D %16R %5K %3C %o\""
alias qsqm='SACCT_FORMAT="JobID%20,JobName,User,Partition,NodeList,Elapsed,State,ExitCode,MaxRSS,AllocTRES%32" sacct'
sqg() { squeue -u "$(whoami)" -h -o "%i %j" | while read jobid name; do gpu=$(scontrol show job "$jobid" 2>/dev/null | sed -n 's/.*gres\/gpu:\([0-9]\+\).*/\1/p' | head -1); echo "Job $jobid ($name): ${gpu:-0} GPUs"; done; }
qsqc() { [[ -z "$1" || "$1" =~ ^[[:space:]]*$ ]] && { echo "Error: Pattern required" >&2; return 1; }; squeue -u "$(whoami)" -h -o "%i %j" | grep "$1" | awk '{print $1}' | xargs scancel; }
alias qwsq="watch -n 10 'squeue -u \$(whoami) -o \"%.18i %.12P %.20j %.3T %.12M %.10l %.6D %.4C %R\"'"
alias qwsqa='watch -n 10 '\''squeue -o "%.18i %.12P %.20j %.8u %.3T %.12M %.10l %.6D %.4C %.16b %R" | sed "1!s/gres\/gpu:[^:]*://g; 1!s/N\/A/0/g"'\'''
alias qwsqd="watch -n 10 -d 'squeue -u \$(whoami) -o \"%.14i %.20j %.2t %.10M %.9l %.5D %16R %5K %3C %o\"'"

# Skip heavy cluster initialization for AI agents
# Module loads can hang if cluster services are slow/unresponsive
# Any non-empty AI_AGENT means an agent is driving this shell. Each tool sets its
# own name -- Claude Code its own identifier, "codex", "opencode" and "gemini"
# from the wrappers in aliases/aliases.symlink -- so test for "set at all", never for one
# specific value. Set AI_AGENT=0 to force the human path.
if [ -z "$AI_AGENT" ] || [ "$AI_AGENT" = "0" ]; then
    [ -f /etc/profile.d/lmod.sh ] && source /etc/profile.d/lmod.sh
    [ -f /etc/profile.d/module_path.sh ] && source /etc/profile.d/module_path.sh

    # Starship config switcher: use fast config on cluster filesystems
    # (disables git scanning, language detection, custom commands)
    set_starship_config() {
        if [[ $PWD == /cluster/* ]]; then
            export STARSHIP_CONFIG=~/.starship_nogit.toml
        else
            export STARSHIP_CONFIG=~/.starship.toml
        fi
    }
    if [ -n "$ZSH_VERSION" ]; then
        precmd_functions+=(set_starship_config)
    elif [ -n "$BASH_VERSION" ]; then
        PROMPT_COMMAND="${PROMPT_COMMAND:+$PROMPT_COMMAND;}set_starship_config"
    fi

fi
