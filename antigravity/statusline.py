"""Antigravity CLI status line, laid out like the Claude Code and Codex ones.

agy runs this on every state change (at most every 300 ms, 5 s limit) with the
session state as JSON on stdin and shows what it prints; see statusLine in
antigravity/settings.json and https://antigravity.google/docs/cli/statusline.

  ~/novell main · Fix the loader · working
  Gemini 4 Neon (High) ##-------- 14% | 7d 93% ◷ 92% | $0.42 ↑88k ↓61k | up 5m

Line 1: path and git branch (bin/claude-footer), conversation title, agent
state unless idle. Line 2: model, context bar, each quota bucket's share left
and time to its reset, session cost and tokens, uptime of this agy process.
A red bar sits on top while a tool call waits for approval.
"""

import json
import os
from pathlib import Path
import subprocess
import sys
import time

GREEN, YELLOW, ORANGE, RED = "\033[32m", "\033[33m", "\033[38;5;208m", "\033[31m"
DIM, RESET = "\033[2m", "\033[0m"

FOOTER = Path(__file__).resolve().parents[1] / "bin" / "claude-footer"
STATE_DIR = Path.home() / ".cache" / "claude-state"


def tokens(n):
    if n >= 1000000:
        return f"{n / 1000000:.1f}M"
    return f"{n // 1000}k" if n >= 1000 else str(n)


def duration(seconds):
    minutes = seconds // 60
    if minutes >= 1440:
        return f"{minutes // 1440}d{minutes % 1440 // 60}h"
    if minutes >= 60:
        return f"{minutes // 60}h{minutes % 60:02d}m"
    return f"{minutes}m"


def workspace(cwd):
    """Claude's compact path and Git HEAD formatting."""
    try:
        raw = subprocess.check_output([str(FOOTER), cwd], timeout=1)
        return " ".join(raw.decode("utf-8", errors="replace").split())[:100]
    except (OSError, subprocess.SubprocessError, ValueError):
        return os.path.basename(cwd) or cwd


def quota(bucket_id, bucket):
    """One quota bucket: share left, then time left (weekly: share of the week).

    Orange at 20% left and red at 10%; a weekly bucket is yellow once the quota
    left falls more than 5 points below the week left, any other from 30%.
    """
    label = bucket_id.replace("gemini-", "")
    weekly = "week" in label
    if weekly:
        label = "7d"
    fraction = bucket.get("remaining_fraction")
    if fraction is None:
        amount = bucket.get("remaining_amount")
        return None if amount is None else f"{DIM}{label} {amount}{RESET}"
    left = max(0, min(100, int(fraction * 100)))
    color, value = GREEN, f"{label} {left}%"
    reset = bucket.get("reset_in_seconds")
    if weekly and reset is not None:
        week_left = min(100, int(100 * reset / 604800))
        value += f" ◷ {week_left}%"
        if left < week_left - 5:
            color = YELLOW
    else:
        if reset is not None:
            value += f" ◷ {duration(int(reset))}"
        if left <= 30:
            color = YELLOW
    if left <= 20:
        color = RED if left <= 10 else ORANGE
    return f"{color}{value}{RESET}"


def agy_pid():
    """The agy process this runs under: `sh -c` sits in between."""
    pid = os.getppid()
    for _ in range(3):
        try:
            if "agy" in Path(f"/proc/{pid}/comm").read_text():
                return pid
            pid = int(Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()[1])
        except (OSError, ValueError, IndexError):
            break
    return os.getppid()


def uptime(session, now):
    """Since the first refresh by this agy process: a resume starts at 0."""
    path = STATE_DIR / f"{session}.up"
    pid = str(agy_pid())
    try:
        saved_pid, start = path.read_text().split()
        start = int(start)
    except (OSError, ValueError):
        saved_pid, start = None, now
    if saved_pid != pid:
        start = now
        try:
            path.write_text(f"{pid} {now}\n")
        except OSError:
            pass
    return "up " + duration(now - start)


def render(state):
    now = int(time.time())
    session = "".join(c for c in state.get("session_id") or "" if c.isalnum() or c in "_-")
    title = " ".join((state.get("conversation_title") or "").split())
    if session:
        try:
            STATE_DIR.mkdir(mode=0o700, parents=True, exist_ok=True)
            # bin/push-notify names the session from this file
            name = STATE_DIR / f"{session}.name"
            if title and (not name.exists() or name.read_text().strip() != title):
                name.write_text(title + "\n")
        except OSError:
            pass

    cwd = (state.get("workspace") or {}).get("current_dir") or state.get("cwd")
    detail = [workspace(cwd)] if cwd else []
    shown = title or session[:8]
    if shown:
        detail.append(shown if len(shown) <= 18 else shown[:17] + "…")
    agent = state.get("agent_state")
    if agent and agent != "idle":
        detail.append(f"{RED if agent == 'error' else YELLOW}{agent.replace('_', ' ')}{RESET}")

    model = state.get("model") or {}
    label = model.get("display_name") or "agy"
    effort = model.get("effort")
    if effort and effort.lower() not in label.lower():
        label += " " + effort
    stats = [f"{DIM}{label}{RESET}"]

    context = state.get("context_window") or {}
    pct = context.get("used_percentage")
    if pct is not None:
        pct = int(pct)
        filled = min(10, max(0, pct // 10))
        color = RED if pct >= 90 else YELLOW if pct >= 70 else GREEN
        stats[0] += f" {color}{'#' * filled}{'-' * (10 - filled)}{RESET} {pct}%"

    for bucket_id, bucket in sorted((state.get("quota") or {}).items()):
        if isinstance(bucket, dict) and not bucket.get("disabled"):
            shown = quota(bucket_id, bucket)
            if shown:
                stats.append(shown)

    spend = []
    cost = (state.get("cost") or {}).get("total_usd")
    if cost is not None:
        spend.append(f"${cost:.2f}")
    if context.get("total_input_tokens") or context.get("total_output_tokens"):
        spend.append("↑" + tokens(context.get("total_input_tokens") or 0))
        spend.append("↓" + tokens(context.get("total_output_tokens") or 0))
    if spend:
        stats.append(f"{DIM}{' '.join(spend)}{RESET}")
    if session:
        stats.append(f"{DIM}{uptime(session, now)}{RESET}")

    lines = []
    if state.get("tool_confirmation_pending"):
        width = state.get("terminal_width") or 85
        lines.append(f"\033[97;41m{' ● needs you'.ljust(max(1, width - 1))[: width - 1]}{RESET}")
    if detail:
        lines.append(" · ".join(detail))
    lines.append(" | ".join(stats))
    return "\n".join(lines)


def main():
    try:
        state = json.load(sys.stdin)
    except ValueError:
        state = {}
    print(render(state if isinstance(state, dict) else {}))


if __name__ == "__main__":
    main()
