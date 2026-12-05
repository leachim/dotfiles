"""A Codex statusline provider using newline-delimited MCP over stdio."""

import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import time


URI = "ui://dotfiles/footer"
TOOL = {
    "name": "statusline",
    "title": "Claude-style footer",
    "description": "Show the current Codex workspace and usage.",
    "inputSchema": {"type": "object", "properties": {}},
    "_meta": {
        "openai/ui": {"entrypoints": [{"type": "statusline", "resourceUri": URI}]}
    },
}


FOOTER = Path(__file__).resolve().parents[1] / "bin" / "claude-footer"
last_workspace = (None, 0, "")
session = (None, 0)  # (thread id, first render): a resumed thread restarts at 0
last_goal = (None, 0, False)  # (thread id, checked, active)


def workspace(cwd):
    """Share Claude's compact path and Git HEAD formatting; refresh every 5s."""
    global last_workspace
    previous, refreshed, label = last_workspace
    now = time.monotonic()
    if cwd != previous or now - refreshed >= 5:
        try:
            raw = subprocess.check_output([str(FOOTER), cwd], timeout=0.25)
            label = raw.decode("utf-8", errors="replace").strip()
        except (OSError, subprocess.SubprocessError, ValueError):
            if cwd != previous:
                label = os.path.basename(cwd) or cwd
        last_workspace = (cwd, now, label)
    return " ".join(label.split())[:100]


def goal_active(thread_id):
    """Whether the thread has an active /goal; codex keeps goals in sqlite.

    CODEX_SQLITE_HOME (set per login node in hosts/hostnames/*.sh), else codex's
    default, CODEX_HOME. Read-only, refreshed every 5s.
    """
    global last_goal
    previous, checked, active = last_goal
    now = time.monotonic()
    if thread_id == previous and now - checked < 5:
        return active
    home = os.environ.get("CODEX_SQLITE_HOME") or os.environ.get(
        "CODEX_HOME"
    ) or os.path.expanduser("~/.codex")
    active = False
    try:
        db = sqlite3.connect(
            "file:" + os.path.join(home, "goals_1.sqlite") + "?mode=ro",
            uri=True,
            timeout=0.1,
        )
        try:
            row = db.execute(
                "SELECT status FROM thread_goals WHERE thread_id = ?", (thread_id,)
            ).fetchone()
            active = row is not None and row[0] == "active"
        finally:
            db.close()
    except sqlite3.Error:
        pass
    last_goal = (thread_id, now, active)
    return active


def styled(value, color):
    return {"type": "text", "props": {"color": color}, "children": [value]}


def tokens(n):
    if n >= 1000000:
        return f"{n / 1000000:.1f}M"
    return f"{n // 1000}k" if n >= 1000 else str(n)


def duration(minutes):
    if minutes >= 1440:
        return f"{minutes // 1440}d{minutes % 1440 // 60}h"
    if minutes >= 60:
        return f"{minutes // 60}h{minutes % 60:02d}m"
    return f"{minutes}m"


def rate_limit(window, default_minutes, now):
    minutes = window.get("window_minutes") or default_minutes
    left = max(0, min(100, 100 - int(window["used_percent"])))
    color = "green"
    reset = window.get("resets_at")
    remaining = max(0, reset - now) if reset is not None else None
    label = duration(minutes).replace("h00m", "h").replace("d0h", "d")
    value = f"{label} {left}%"
    if minutes == 10080 and remaining is not None:
        week_left = min(100, int(100 * remaining / (minutes * 60)))
        value += f" ◷ {week_left}%"
        if left < week_left - 5:
            color = "yellow"
    else:
        if remaining is not None:
            value += f" ◷ {duration(remaining // 60)}"
        if left <= 30:
            color = "yellow"
    if left <= 20:
        color = "red" if left <= 10 else "#ff8700"
    return styled(value, color)


def uptime(thread_id, now):
    global session
    if thread_id != session[0]:
        session = (thread_id, now)
    return "up " + duration((now - session[1]) // 60)


def render(state):
    thread = state.get("thread", {})
    now = int(time.time())
    cwd = thread.get("workspace", {}).get("cwd")
    detail = [styled(workspace(cwd), "status-path")] if cwd else []
    name = " ".join((thread.get("name") or thread.get("id", "")[:8]).split())
    if name:
        detail.append(styled(name if len(name) <= 18 else name[:17] + "…", "status-thread"))
    agent = thread.get("agent", {}).get("state")
    if agent and agent != "ready":
        detail.append(styled(agent, "yellow" if agent == "waiting" else "status-state"))

    model = thread.get("model", {})
    model_label = model.get("display_name") or "Codex"
    if model.get("reasoning_level"):
        model_label += " " + model["reasoning_level"]
    stats = [styled(model_label, "status-model")]
    usage = thread.get("usage", {})
    pct = usage.get("context", {}).get("used_percentage")
    if pct is not None:
        filled = min(10, max(0, pct // 10))
        bar = "#" * filled + "-" * (10 - filled)
        color = "red" if pct >= 90 else "yellow" if pct >= 70 else "green"
        stats.extend([" ", styled(f"{bar} {pct}%", color)])

    for limit in state.get("account", {}).get("rate_limits", []):
        if limit.get("limit_id") == "codex":
            for key, minutes in (("primary_limit", 300), ("secondary_limit", 10080)):
                if limit.get(key):
                    stats.extend([" | ", rate_limit(limit[key], minutes, now)])

    spend = []
    cost = usage.get("cost", {}).get("total_cost_usd")
    if cost is not None:
        spend.append(f"${cost:.2f}")
    total = usage.get("total")
    if total:
        uncached = total["total_input_tokens"] - total["cache_read_input_tokens"]
        spend.extend(["↑" + tokens(uncached), "↓" + tokens(total["output_tokens"])])
    if spend:
        stats.extend([" | ", styled(" ".join(spend), "status-usage")])
    stats.extend([" | ", styled(uptime(thread.get("id"), now), "status-usage")])

    children = []
    for item in detail:
        if children:
            children.append(" · ")
        children.append(item)
    if children:
        children.append("\n")
    children += stats
    # ⚡ at the far left of the first line while a /goal is active.
    if thread.get("id") and goal_active(thread["id"]):
        children.insert(0, styled("⚡ ", "yellow"))
    return {"type": "text", "children": children}


def respond(method, params):
    if method == "initialize":
        return {
            "protocolVersion": "2025-06-18",
            "capabilities": {"tools": {}, "resources": {}},
            "serverInfo": {"name": "dotfiles-footer", "version": "1.0"},
        }
    if method == "ping":
        return {}
    if method == "tools/list":
        return {"tools": [TOOL]}
    if method == "tools/call":
        if params.get("name") != TOOL["name"]:
            raise ValueError("Unknown tool name")
        return {
            "content": [{"type": "text", "text": f"The statusline resource is {URI}."}]
        }
    if method == "resources/list":
        return {
            "resources": [
                {"name": "footer", "uri": URI, "mimeType": "application/json"}
            ]
        }
    if method == "resources/templates/list":
        return {"resourceTemplates": []}
    if method == "resources/read":
        if params.get("uri") != URI:
            raise ValueError("Unknown resource URI")
        state = params.get("_meta", {}).get("com.openai/codex-statusline-state", {})
        return {
            "contents": [
                {
                    "uri": URI,
                    "mimeType": "application/json",
                    "text": json.dumps(render(state), ensure_ascii=False),
                }
            ]
        }
    raise KeyError(method)


def main():
    for line in sys.stdin.buffer:
        reply = {"jsonrpc": "2.0", "id": None}
        try:
            request = json.loads(line)
            if not isinstance(request, dict) or not isinstance(
                request.get("method"), str
            ):
                reply["error"] = {"code": -32600, "message": "Invalid request"}
            elif "id" not in request:
                continue
            else:
                reply["id"] = request["id"]
                reply["result"] = respond(request["method"], request.get("params", {}))
        except json.JSONDecodeError:
            reply["error"] = {"code": -32700, "message": "Parse error"}
        except KeyError:
            reply["error"] = {"code": -32601, "message": "Method not found"}
        except (TypeError, ValueError, AttributeError):
            reply["error"] = {"code": -32602, "message": "Invalid parameters"}
        print(json.dumps(reply), flush=True)


if __name__ == "__main__":
    main()
