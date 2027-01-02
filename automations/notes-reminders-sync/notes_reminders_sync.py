#!/usr/bin/env python3
"""
Mac side of the Apple Notes <-> Reminders sync.

The iPhone Shortcut creates/updates reminders from note lines.
This script (run hourly by launchd) works on every note containing MARKER (⟦todo⟧)
and does everything that needs to write into Notes, plus cleanup:

  1. Stamp IDs:  a reminder whose key has no ID yet, ⟦|hhhhhhhhhh⟧ (hhhhhhhhhh = first 10 hex
                 of MD5(title)), gets an ID like ⟦de3fa1b2⟧ (month code + 6 random hex): the ID is
                 appended to the matching note line, and the reminder's key becomes
                 ⟦de3fa1b2|hhhhhhhhhh⟧. Keeping the hash lets the iPhone still find the reminder
                 by title until the stamped note has synced back.
  2. Completed:  a reminder and its line get the same state. A checklist line is ticked, any other
                 line gets a ✅ in front. When they differ, the one that changed since the last run wins.
  3. Deleted:    reminder whose line no longer exists -> mark reminder completed
  4. Duplicates: a token that appears on two lines (copy/paste) is stripped from
                 the second line, which then becomes a new reminder.

A note is written by clearing it below its title and appending it again as Markdown (notes_markdown.py)
through a Shortcut (notes_shortcut.py), since AppleScript turns checklists into plain bullets.
Its content is saved in PENDING_DIR until the result has been read back and compared.

Usage:
  python3 notes_reminders_sync.py --dry-run   # show what would happen, change nothing
  python3 notes_reminders_sync.py             # do it
  python3 notes_reminders_sync.py --print-regex

No third-party dependencies; talks to Notes/Reminders via osascript (JXA) and shortcuts.
"""
import hashlib
import html
import json
import os
import re
import secrets
import subprocess
import sys
import time
import unicodedata
from datetime import datetime, timedelta, timezone

import notes_markdown as nm
import notes_shortcut as ns
from notes_shortcut import ShortcutError

# ---------------------------------------------------------------- config ----
MARKER = "⟦todo⟧"          # plain-text marker in a note = sync this note (must match the Shortcut)
# Real Notes tags (#todo) are invisible to AppleScript, so both sides select notes by this marker.
REMINDER_LIST = "Todo"     # only reminders in this Reminders list are touched
HASH_LEN = 10              # title hash length in reminder keys (first N hex of MD5); must match the Shortcut
# Folder names of "Recently Deleted" (localized); notes in there are ignored.
DELETED_FOLDERS = {"Recently Deleted", "Zuletzt gelöscht", "Supprimés récemment",
                   "Eliminati di recente", "Eliminados recientemente"}
QUIET_MINUTES = 10         # don't write to a note edited in the last N minutes
AWAKE_MINUTES = 30         # don't run until the Mac has been awake this long, so that iCloud can deliver other devices' edits
GRACE_MINUTES = 15         # don't clean up reminders created in the last N minutes
MAX_CLEANUP_RATIO = 0.5    # refuse to complete more than this share of open synced reminders...
CLEANUP_RATIO_MIN = 3      # ...once more than this many would be completed in one run
# ----------------------------------------------------------------------------

SUPPORT_DIR = os.path.expanduser("~/Library/Application Support/notes-reminders-sync")
PENDING_DIR = "pending"    # in SUPPORT_DIR: notes being written; a file left here is a write that failed
VERSIONS_DIR = "versions"  # in SUPPORT_DIR: each note as it was before a write
KEEP_DAYS = 30             # how long files in VERSIONS_DIR are kept
STATE_FILE = "state.json"  # in SUPPORT_DIR: {ID: done} as of the last run

DRY_RUN = "--dry-run" in sys.argv

S = r"[ \t\u00a0]"
MONTH = (r"(?:jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|june?|july?"
         r"|aug(?:ust)?|sep(?:t(?:ember)?)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)")
# A title starts at the first letter or digit: anything before it on the line
# (dashes, bullets, odd spaces, symbols) is dropped. ✅ is kept as group 1.
LEAD = r"(?:\[[xX]\]|[^\w✅\n\r\u2028\u2029])*"   # also drops checklist boxes "[ ]" / "[x]"
DATE = rf"{MONTH}\.?{S}+\d{{1,2}}(?:st|nd|rd|th)?(?:,?{S}+(?:\d{{4}}|\d{{2}}))?\b"
NODATE = r"re(?:mind)?\b"
# Every group always participates (empty when absent): Shortcuts' "Get Group at Index"
# errors on groups that didn't take part in the match.
# IDs: two-letter month code + 6 random hex characters (e.g. de3fa1b2).
MONTH_CODES = ["ja", "fe", "mr", "ap", "my", "jn", "jl", "au", "se", "oc", "no", "de"]
ID = rf"(?:{'|'.join(MONTH_CODES)})[0-9a-f]{{6}}"
# groups: 1 "✅" or "", 2 title, 3 date text or "", 4 details, 5 "⟦<id>⟧" or ""
LINE_PATTERN = (
    rf"^{LEAD}(✅?){LEAD}(\w.*?){S}+@(?={DATE}|{NODATE})"
    rf"((?:{DATE})?)(?:{NODATE})?"
    rf"{S}*(.*?){S}*((?:⟦{ID}⟧)?){S}*$"
)
LINE_RE = re.compile(LINE_PATTERN, re.I)

# Key in a reminder's notes: ⟦<id>|<hash>⟧, or ⟦|<hash>⟧ before the Mac has stamped an ID.
KEY_RE = re.compile(rf"⟦({ID})?\|([0-9a-f]{{{HASH_LEN}}})⟧", re.I)

# One "line" in Notes HTML = the content of a <div> or <li>, up to the next block tag.
ELEM_RE = re.compile(
    r"<(?:div|li)\b[^>]*>((?:(?!<(?:div|li|ul|ol)\b|</(?:div|li)>).)*)", re.I | re.S)
TOKEN_RE = re.compile(rf"[ \u00a0]*⟦{ID}⟧", re.I)
LEAD_RE = re.compile(r"[^\w✅]*")


# ------------------------------------------------------------ osascript ----
def jxa(script: str):
    p = subprocess.run(["osascript", "-l", "JavaScript"], input=script,
                       capture_output=True, text=True)
    if p.returncode != 0:
        raise RuntimeError(f"osascript failed: {p.stderr.strip()}")
    out = p.stdout.strip()
    return json.loads(out) if out else None


def awake_since(log, boot):
    """When the Mac last woke fully, from the lines of `pmset -g log`; None while it sleeps or is in a background wake."""
    since = boot
    for line in log:
        m = re.match(r"(\S+ \S+ [+-]\d{4}) (Sleep|DarkWake|Wake)\s*\t", line)
        if m:
            at = datetime.strptime(m.group(1), "%Y-%m-%d %H:%M:%S %z")
            if at >= boot:
                since = at if m.group(2) == "Wake" else None
    return since


def awake_long_enough():
    now = datetime.now(timezone.utc)
    boot = now - timedelta(seconds=time.clock_gettime(time.CLOCK_MONOTONIC_RAW))
    log = subprocess.run(["/usr/bin/pmset", "-g", "log"], capture_output=True, text=True, errors="replace", check=True).stdout
    since = awake_since(log.splitlines(), boot)
    if since and now - since >= timedelta(minutes=AWAKE_MINUTES):
        return True
    print(f"{datetime.now():%Y-%m-%d %H:%M:%S} skipped: the Mac hasn't been awake for {AWAKE_MINUTES} minutes")
    return False


def load_notes():
    """Notes containing MARKER, outside Recently Deleted."""
    found = jxa("""
const N = Application('Notes');
const ns = N.notes.whose({plaintext: {_contains: '__MARKER__'}});
const ids = ns.id(), names = ns.name(), prot = ns.passwordProtected(), mod = ns.modificationDate();
const out = [];
for (let i = 0; i < ids.length; i++) {
  const n = N.notes.byId(ids[i]);
  let folder = '';
  try { folder = n.container().name(); } catch (e) {}
  out.push({id: ids[i], name: names[i], folder: folder, protected: prot[i],
            modified: mod[i].toISOString(),
            body: prot[i] ? null : n.body(), attachments: prot[i] ? 0 : n.attachments.length});
}
JSON.stringify(out);
""".replace("__MARKER__", MARKER))
    return [n for n in found if n["folder"] not in DELETED_FOLDERS]


def load_reminders():
    """Synced reminders (notes contain ⟦) in REMINDER_LIST, or None if the list doesn't exist."""
    # Whole-list property reads; a `whose` filter makes Reminders several times slower.
    found = jxa(f"""
const R = Application('Reminders');
const lists = R.lists.whose({{name: {json.dumps(REMINDER_LIST)}}})();
if (lists.length === 0) {{ JSON.stringify(null); }} else {{
  const out = [];
  for (const l of lists) {{
    const rs = l.reminders;
    const ids = rs.id(), names = rs.name(), bodies = rs.body(), comp = rs.completed(), cr = rs.creationDate();
    for (let i = 0; i < ids.length; i++)
      out.push({{id: ids[i], name: names[i], body: bodies[i] || '', completed: comp[i],
                 created: cr[i].toISOString()}});
  }}
  JSON.stringify(out);
}}
""")
    return None if found is None else [r for r in found if "⟦" in r["body"]]


def clear_note(nid, expected, html_head):
    """Reduce the note to its title. 'ok', or why not."""
    return jxa(f"""
const n = Application('Notes').notes.byId({json.dumps(nid)});
let res = 'ok';
if ({json.dumps(expected)} && n.modificationDate().toISOString() !== {json.dumps(expected)}) res = 'changed since read';
else n.body = {json.dumps(html_head)};
JSON.stringify(res);
""")


def note_html(nid):
    """The note's HTML, or None if it no longer exists."""
    return jxa(f"""
let b = null;
try {{ b = Application('Notes').notes.byId({json.dumps(nid)}).body(); }} catch (e) {{}}
JSON.stringify(b);
""")


def write_reminders(bodies, completed):
    """bodies: {id: new notes text}; completed: {id: true|false}"""
    return jxa(f"""
const R = Application('Reminders');
const res = {{}};
const bodies = {json.dumps(bodies)};
for (const id in bodies) {{
  try {{ R.reminders.byId(id).body = bodies[id]; res[id] = 'ok'; }} catch (e) {{ res[id] = 'error: ' + e; }}
}}
const completed = {json.dumps(completed)};
for (const id in completed) {{
  try {{ R.reminders.byId(id).completed = completed[id]; res[id] = 'ok'; }} catch (e) {{ res[id] = 'error: ' + e; }}
}}
JSON.stringify(res);
""")


def notify(msg):
    print("NOTIFY:", msg)
    if DRY_RUN:
        return
    try:
        jxa(f"""
const app = Application.currentApplication(); app.includeStandardAdditions = true;
app.displayNotification({json.dumps(msg)}, {{withTitle: 'Notes ↔ Reminders'}});
JSON.stringify(null);
""")
    except Exception:
        pass


# --------------------------------------------------------------- helpers ----
def parse_time(s):
    return datetime.fromisoformat(s.replace("Z", "+00:00"))


def text_of(content):
    return html.unescape(re.sub(r"<[^>]+>", "", content)).strip("\n")


def cut_runs(runs, start, end, insert=()):
    """The runs without the characters start..end, and with `insert` in their place."""
    before, after, pos = [], [], 0
    for t, f, h in runs:
        before.append((t[:max(0, start - pos)], f, h))
        after.append((t[max(0, end - pos):], f, h))
        pos += len(t)
    return nm.importable([r for r in (*before, *insert, *after) if r[0]])


def add_token(line, tok):
    text = nm.txt(line)
    end = len(text.rstrip())
    fmt = next((f - {"m", "#", "t"} for t, f, h in reversed(line["runs"]) if t.strip() and not h), frozenset())
    line["runs"] = cut_runs(line["runs"], end, len(text), [(f" ⟦{tok}⟧", fmt, None)])


def strip_token(line):
    for m in reversed(list(TOKEN_RE.finditer(nm.txt(line)))):
        line["runs"] = cut_runs(line["runs"], m.start(), m.end())


def set_done(line, done):
    text = nm.txt(line)
    if not done:
        m = re.search("✅\\s*", text)
        if m:
            line["runs"] = cut_runs(line["runs"], m.start(), m.end())
    if line["mark"] in ("◦", "✓"):
        line["mark"] = "✓" if done else "◦"
    elif done:
        i = LEAD_RE.match(text).end()
        line["runs"] = cut_runs(line["runs"], i, i, [("✅ ", frozenset(), None)])


def place_marker(lines):
    """Move the line holding only MARKER to the end: two empty lines above it, nothing below."""
    def is_marker(l):
        return "".join(t for t, f, h in l["runs"] if "#" not in f).strip(" \t\u00a0") == MARKER
    marks = [l for l in lines if is_marker(l)]
    if not marks:
        return lines
    rest = [l for l in lines if not is_marker(l)]
    while rest and rest[-1]["kind"] == "p" and not nm.txt(rest[-1]).strip():
        rest.pop()
    empty = {"kind": "p", "depth": 0, "mark": "", "runs": []}
    return rest + ([dict(empty), dict(empty)] if rest else []) + [marks[0]]


def new_token(taken, now=None):
    """Month code of the current month + 6 random hex characters."""
    code = MONTH_CODES[(now or datetime.now()).month - 1]
    while True:
        h = secrets.token_hex(3)
        if code + h not in taken:
            taken.add(code + h)
            return code + h


def title_hashes(title):
    """First HASH_LEN hex of MD5(title). Both Unicode forms, since accented letters can be stored
    precomposed (é) or decomposed (e + ´) and the iPhone may hash either."""
    return {hashlib.md5(unicodedata.normalize(f, title).encode("utf-8")).hexdigest()[:HASH_LEN]
            for f in ("NFC", "NFD")}


def has_attachment(note):
    """Notes counts tables as attachments; those can be written."""
    return note["attachments"] > (note["body"] or "").lower().count("<table")


def read_bridge(note):
    """Add what only Shortcuts can tell: ticks, tag names, quotes."""
    if note["protected"] or has_attachment(note):
        return
    try:
        note["bridge"] = ns.read_note(note["name"])
    except ShortcutError as e:
        note["bridge_error"] = str(e)


def task(note, text, line=None):
    m = LINE_RE.match(text)
    if not m:
        return None
    tick = line["mark"] == "✓" if line and line["mark"] in ("◦", "✓") else None
    return {"note": note, "line": line, "done": bool(m.group(1)) or bool(tick), "tick": tick,
            "title": m.group(2).strip().replace("\u200b", ""), "token": m.group(5)[1:-1].lower() or None}


def parse_note(note):
    """The note's tasks. Without the Shortcut's data (note["lines"] is None) ticks are unknown and nothing can be written."""
    note["lines"] = None
    html_body = note["body"] or ""
    if "bridge" in note:
        try:
            parsed = nm.parse_html(html_body)
            if parsed and "\n" in nm.txt(parsed[0]):
                raise nm.Unsupported("a tag or line break in the title")
            note["first"], note["lines"] = nm.read(html_body, *note["bridge"])
            head = [task(note, nm.txt(parsed[0]))] if parsed else []
            return [t for t in head + [task(note, nm.txt(l), l) for l in note["lines"]] if t]
        except (nm.Unsupported, IndexError, ValueError) as e:
            note["lines"], note["bridge_error"] = None, f"can't be converted ({e})"
    html_body = re.sub(r"<table\b.*?</table>", "", html_body, flags=re.S | re.I)
    return [t for t in (task(note, text_of(m.group(1))) for m in ELEM_RE.finditer(html_body)) if t]


def plan_write(note, new, tags, old):
    """What write_note needs to change the note's settled lines from `old` to `new`; None if it has no title line."""
    title = re.match(r"\s*<(h[1-6]|div)\b[^>]*>.*?</\1>", note["body"], re.S | re.I)
    if not title:
        return None
    (top, blocks), (old_top, old_blocks) = nm.top_and_blocks(new, note["first"]), nm.top_and_blocks(old, note["first"])
    return {"id": note["id"], "name": note["name"], "expected": note["modified"], "tags": tags,
            "source": [note["body"], *note["bridge"]],
            "head": title.group(0) + top, "blocks": blocks, "want": nm.canon(new),
            "old_head": title.group(0) + old_top, "old_blocks": old_blocks, "old_want": nm.canon(old)}


# ------------------------------------------------------------------ sync ----
def sync(notes, rems, state=None, now=None):
    """Pure planning step. Returns a dict:
    writes           [{id, name, expected, head, tags, blocks, want, old_blocks, old_want}]
    bodies           {note id: {reminder id: notes text}}, valid once that note is written
    completed        {reminder id: true|false}
    state            {ID: done} to remember; note_state: {note id: {ID: done}}, valid once that note is written
    log
    """
    now = now or datetime.now(timezone.utc)
    state = state or {}
    quiet, grace = timedelta(minutes=QUIET_MINUTES), timedelta(minutes=GRACE_MINUTES)
    log = []

    lines = [l for n in notes for l in parse_note(n)]
    for n in notes:
        n["blocked"] = ("is locked" if n["protected"]
                        else f"was edited in the last {QUIET_MINUTES} minutes"
                        if now - parse_time(n["modified"]) < quiet
                        else "has an attachment" if has_attachment(n)
                        else n.get("bridge_error") or "wasn't read by the Shortcut" if n["lines"] is None else None)
        if n["lines"] is not None:
            n["old"] = [dict(l) for l in n["lines"]]
        n["editable"] = not n["blocked"]

    for r in rems:
        k = KEY_RE.search(r["body"])
        tok = k.group(1) if k else None
        r["token"] = tok.lower() if tok else None
        r["temp"] = k.group(2).lower() if k and not k.group(1) else None   # hash, only while unstamped
        r["key_raw"] = k.group(0) if k else None
        r["created_dt"] = parse_time(r["created"])

    for l in lines:
        l["hashes"] = title_hashes(l["title"])
    taken = {r["token"] for r in rems if r["token"]} | {l["token"] for l in lines if l["token"]}

    # 4. duplicate tokens (first occurrence wins)
    seen = {}
    for l in lines:
        if not l["token"]:
            continue
        if l["token"] in seen:
            log.append(f"duplicate token {l['token']} in '{l['note']['name']}': stripping from '{l['title']}'")
            l["token"] = None
            if l["line"]:
                strip_token(l["line"])
                l["note"]["changed"] = True
        else:
            seen[l["token"]] = l

    # 1. stamp IDs onto lines whose reminder only has a temporary key
    rem_bodies = {}          # note_id -> {reminder_id: body}; applied only if that note write succeeds
    matched_temp = set()
    for r in sorted(rems, key=lambda r: r["completed"]):   # open reminders claim a line first
        if r["token"] or not r["temp"]:
            continue
        h = r["temp"]
        cand = next((l for l in lines if h in l["hashes"]
                     and not l["token"] and (l["tick"] or not l["done"]) and not l.get("claimed")), None)
        if not cand:
            continue
        cand["claimed"] = True
        matched_temp.add(r["id"])
        if not cand["note"]["editable"] or not cand["line"]:
            log.append(f"wait: '{cand['note']['name']}' {cand['note']['blocked'] or 'has a task as its title'}, will stamp '{cand['title']}' later")
            continue
        tok = new_token(taken, now)
        add_token(cand["line"], tok)
        cand["note"]["changed"] = True
        cand["token"] = r["token"] = tok
        seen[tok] = cand
        rem_bodies.setdefault(cand["note"]["id"], {})[r["id"]] = \
            r["body"].replace(r["key_raw"], f"⟦{tok}|{h}⟧", 1)
        log.append(f"stamp {tok} -> '{cand['title']}' in '{cand['note']['name']}'")

    # 2. completion state, both ways
    rem_by_token = {r["token"]: r for r in rems if r["token"]}
    completed, new_state, note_state = {}, {}, {}
    for tok, l in seen.items():
        r = rem_by_token.get(tok)
        if not r:
            continue
        n, known = l["note"], state.get(tok)
        if n["lines"] is None:                          # ticks can't be seen: leave everything as it was
            if known is not None:
                new_state[tok] = known
            if r["completed"] and not l["done"] and not known:
                log.append(f"wait: '{n['name']}' {n['blocked']}, will ✅ '{l['title']}' later")
            continue
        if r["completed"] == l["done"]:
            new_state[tok] = l["done"]
            continue
        if known is not None:
            new_state[tok] = known                      # until the change below has been made
        # Without a known state a tick is news from the note; otherwise the reminder decides.
        if known is None and l["tick"] or known is not None and l["done"] != known:
            if n["blocked"]:
                log.append(f"wait: '{n['name']}' {n['blocked']}, will {'complete' if l['done'] else 'reopen'} '{l['title']}' later")
                continue
            completed[r["id"]] = r["completed"] = l["done"]
            new_state[tok] = l["done"]
            log.append(f"{'complete' if l['done'] else 'reopen'} reminder '{r['name']}' (changed in '{n['name']}')")
            continue
        if not n["editable"] or not l["line"]:
            log.append(f"wait: '{n['name']}' {n['blocked'] or 'has a task as its title'}, "
                       f"will {'✅' if r['completed'] else 'un-✅'} '{l['title']}' later")
            continue
        l["done"] = r["completed"]
        set_done(l["line"], l["done"])
        n["changed"] = True
        note_state.setdefault(n["id"], {})[tok] = l["done"]
        log.append(f"{'✅' if l['done'] else 'un-✅'} '{l['title']}' in '{n['name']}'")

    # 3. lines deleted -> complete reminder
    complete = []
    for r in rems:
        if r["completed"] or now - r["created_dt"] < grace:
            continue
        if r["token"]:
            if r["token"] not in seen:
                complete.append(r)
        elif r["temp"] and r["id"] not in matched_temp:
            complete.append(r)
    open_synced = sum(1 for r in rems if not r["completed"])
    if complete:
        if not lines and open_synced:
            notify(f"No task lines found in notes marked {MARKER}; skipped completing {len(complete)} reminders.")
            complete = []
        elif len(complete) > CLEANUP_RATIO_MIN and len(complete) > MAX_CLEANUP_RATIO * open_synced:
            notify(f"Would complete {len(complete)}/{open_synced} reminders at once; skipped. "
                   f"Run with --dry-run to inspect.")
            complete = []
    for r in complete:
        log.append(f"complete reminder '{r['name']}' (line deleted)")

    # build note writes
    writes = []
    for n in notes:
        if not n.get("changed") or not n["editable"]:
            continue
        new, tags = nm.settle(n["lines"])
        new, (old, _) = place_marker(new), nm.settle(n["old"])
        w = plan_write(n, new, tags, old)
        if not w:
            log.append(f"wait: '{n['name']}' has no title line")
            notify(f"'{n['name']}' isn't written: it has no title line")
            rem_bodies.pop(n["id"], None)
            note_state.pop(n["id"], None)
            continue
        writes.append(w)

    completed.update({r["id"]: True for r in complete})
    return {"writes": writes, "bodies": rem_bodies, "completed": completed, "state": new_state,
            "note_state": note_state, "log": log}


# --------------------------------------------------------------- writing ----
def path(*parts):
    return os.path.join(SUPPORT_DIR, *parts)


def save_json(file, data):
    os.makedirs(os.path.dirname(file), exist_ok=True)
    with open(file + ".tmp", "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=1)
    os.replace(file + ".tmp", file)


def load_json(file, default):
    try:
        with open(file, encoding="utf-8") as f:
            return json.load(f)
    except FileNotFoundError:
        return default


def save_version(name, html_body, body="", md=""):
    """Keep a note's content as Notes gives it. Raises if it can't be saved."""
    folder, now = path(VERSIONS_DIR), datetime.now()
    os.makedirs(folder, exist_ok=True)
    title = re.sub(r"\W+", "_", name)[:60]
    with open(os.path.join(folder, f"{now:%Y-%m-%d_%H-%M-%S-%f}_{title}.txt"), "x", encoding="utf-8") as f:
        f.write(f"=== NAME\n{name}\n=== BODY\n{body}\n=== MARKDOWN\n{md}\n=== HTML\n{html_body}\n")
        f.flush()
        os.fsync(f.fileno())
    for old in os.listdir(folder):
        file = os.path.join(folder, old)
        if old.endswith(".txt") and os.path.getmtime(file) < now.timestamp() - KEEP_DAYS * 86400:
            os.remove(file)


def save_current(w):
    """save_version() of the note as it is now, with its ticks if Shortcuts can read it."""
    try:
        bridge = ns.read_note(w["name"])
    except ShortcutError:
        bridge = ()
    save_version(w["name"], note_html(w["id"]) or "", *bridge)


def plain(want):
    """Tuples as lists, as they come back from a file."""
    return json.loads(json.dumps(want))


def current(w):
    """(lines, tags) of the note now."""
    lines, tags = nm.settle(nm.read(note_html(w["id"]) or "", *ns.read_note(w["name"]))[1])
    return nm.canon(lines), tags


def differs(w, want):
    """'' if the note's content is `want`, else what isn't. Notes takes a moment to show what was appended."""
    why = ""
    for wait in (0, 1, 2, 4):
        time.sleep(wait)
        try:
            got = current(w)[0]
        except (nm.Unsupported, ShortcutError, IndexError, ValueError) as e:
            why = str(e)
            continue
        if plain(got) == plain(want):
            return ""
        why = next((f"{a!r} became {b!r}" for a, b in zip(want, got) if plain(a) != plain(b)),
                   f"{len(want)} lines became {len(got)}")
    return why


def refill(w, blocks, want):
    """Append to the cleared note and compare. '' or what went wrong. A missing tag is only logged."""
    try:
        ns.append(w["name"], blocks)
    except ShortcutError as e:
        return str(e)
    wrong = differs(w, want)
    if w["tags"] and not wrong:
        restore_tags(w)
    return wrong


def restore_tags(w):
    missing = w["tags"]
    for how in ("add", "remove, add", "wait, add"):
        try:
            if how == "remove, add":
                ns.tag(w["name"], missing, remove=True)
            elif how == "wait, add":
                time.sleep(10)
            ns.tag(w["name"], missing)
            time.sleep(1)
            there = {t.lower() for t in current(w)[1]}
        except (nm.Unsupported, ShortcutError) as e:
            print(f"tags of '{w['name']}' ({how}): {e}")
            continue
        missing = [t for t in missing if t.lower() not in there]
        if not missing:
            print(f"tags of '{w['name']}' are back ({how})")
            return
    lost = f"tags of '{w['name']}' could not be added back: {' '.join(missing)}"
    print(lost)
    notify(lost)


def write_note(w):
    """Returns 'ok' or what went wrong. A note that can't be put back stays in PENDING_DIR.
    Notes can't replace a note's content in one step, so the old content is saved before the note is cleared."""
    save_version(w["name"], *w["source"])
    file = path(PENDING_DIR, re.sub(r"\W+", "_", w["id"]) + ".json")
    save_json(file, w)
    status = clear_note(w["id"], w["expected"], w["head"])
    if status != "ok":
        os.remove(file)
        return status
    wrong = refill(w, w["blocks"], w["want"])
    if not wrong:
        os.remove(file)
        return "ok"
    save_current(w)
    clear_note(w["id"], None, w["old_head"])
    again = refill(w, w["old_blocks"], w["old_want"])
    if not again:
        os.remove(file)
        notify(f"Could not update '{w['name']}'; its previous content is back. {wrong}")
        return f"restored, not updated: {wrong}"
    notify(f"'{w['name']}' may be damaged. Its content is saved in {file}")
    return f"NOT RESTORED: {wrong}; then: {again}"


def recover():
    """Finish writes that a crash or a failure left behind. Returns whether all notes are intact."""
    folder, intact = path(PENDING_DIR), True
    for name in sorted(os.listdir(folder)) if os.path.isdir(folder) else []:
        if not name.endswith(".json"):
            continue
        file = os.path.join(folder, name)
        w = load_json(file, None)
        body = note_html(w["id"])
        if body is None:
            os.remove(file)                             # the note was deleted
            continue
        empty = not any(l["kind"] == "table" or nm.txt(l).strip() for l in nm.parse_html(body)[1:])
        if empty:
            save_current(w)
            clear_note(w["id"], None, w["old_head"])
        wrong = refill(w, w["old_blocks"], w["old_want"]) if empty else \
            "" if not differs(w, w["want"]) or not differs(w, w["old_want"]) else "its content is neither the old nor the new one"
        if wrong:
            intact = False
            notify(f"'{w['name']}' needs a look ({wrong}). Its saved content is in {file}; delete that file when the note is right.")
        else:
            os.remove(file)
            print(f"recovered '{w['name']}'")
    return intact


def warn(notes, shortcut_missing=False):
    """Notify, on every run, about each problem that keeps a note from being written."""
    if shortcut_missing:
        notify(f"The Shortcut '{ns.NAME}' is missing, so notes aren't written. Run notes_shortcut.py install.")
        return
    for n in notes:
        if n["blocked"] and n["blocked"] in (n.get("bridge_error"), "has an attachment", "is locked"):
            notify(f"'{n['name']}' isn't written: it {n['blocked']}")


def main():
    if "--print-regex" in sys.argv:
        print("(?im)" + LINE_PATTERN)
        return
    if not DRY_RUN and not awake_long_enough():
        return
    if not DRY_RUN and not recover():
        return                                          # a note may lack lines: nothing may be completed because of it
    notes = load_notes()
    if not notes:
        notify(f"No notes containing {MARKER} found. Skipping this run.")
        return
    rems = load_reminders()
    if rems is None:
        notify(f"Reminders list '{REMINDER_LIST}' not found. Skipping this run.")
        return
    missing = not ns.installed()
    if missing:
        for n in notes:
            n["bridge_error"] = "needs the Shortcut"
    else:
        for n in notes:
            read_bridge(n)
    plan = sync(notes, rems, load_json(path(STATE_FILE), {}))
    warn(notes, missing)
    for entry in plan["log"]:
        print(("[dry-run] " if DRY_RUN else "") + entry)
    if DRY_RUN:
        for n in notes:
            tasks = parse_note(n)
            print(f"[dry-run] note '{n['name']}': {len(tasks)} tasks, " +
                  (f"not writable now: it {n['blocked']}" if n["blocked"] else "can be written"))
        print(f"[dry-run] {len(notes)} notes, {len(rems)} synced reminders, {len(plan['writes'])} notes and "
              f"{len(plan['completed'])} reminders would change")
        return

    bodies, state = {}, plan["state"]
    for w in plan["writes"]:
        status = write_note(w)
        if status == "ok":
            bodies.update(plan["bodies"].get(w["id"], {}))
            state.update(plan["note_state"].get(w["id"], {}))
        else:
            print(f"note '{w['name']}': {status}")
    if bodies or plan["completed"]:
        for rid, status in write_reminders(bodies, plan["completed"]).items():
            if status != "ok":
                print(f"reminder {rid}: {status}")
    if state != load_json(path(STATE_FILE), {}):
        save_json(path(STATE_FILE), state)


if __name__ == "__main__":
    try:
        main()
    except Exception as e:
        notify(f"Sync failed: {str(e) or type(e).__name__}")
        raise
