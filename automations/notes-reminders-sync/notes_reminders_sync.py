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
  2. Completed:  reminder completed in Reminders  -> prefix the line with ✅
                 reminder un-completed             -> remove the ✅
  3. Deleted:    reminder whose line no longer exists -> mark reminder completed
  4. Duplicates: a token that appears on two lines (copy/paste) is stripped from
                 the second line, which then becomes a new reminder.

Usage:
  python3 notes_reminders_sync.py --dry-run   # show what would happen, change nothing
  python3 notes_reminders_sync.py             # do it
  python3 notes_reminders_sync.py --print-regex

No third-party dependencies; talks to Notes/Reminders via osascript (JXA).
"""
import hashlib
import html
import json
import re
import secrets
import subprocess
import sys
import unicodedata
from datetime import datetime, timedelta, timezone

# ---------------------------------------------------------------- config ----
MARKER = "⟦todo⟧"          # plain-text marker in a note = sync this note (must match the Shortcut)
# Real Notes tags (#todo) are invisible to scripts and lost when a script rewrites a note,
# so both sides select notes by this marker; the Shortcut re-adds the #todo tag.
REMINDER_LIST = "Todo"     # only reminders in this Reminders list are touched
HASH_LEN = 10              # title hash length in reminder keys (first N hex of MD5); must match the Shortcut
# Folder names of "Recently Deleted" (localized); notes in there are ignored.
DELETED_FOLDERS = {"Recently Deleted", "Zuletzt gelöscht", "Supprimés récemment",
                   "Eliminati di recente", "Eliminados recientemente"}
QUIET_MINUTES = 10         # don't write to a note edited in the last N minutes
GRACE_MINUTES = 15         # don't clean up reminders created in the last N minutes
MAX_CLEANUP_RATIO = 0.5    # refuse to complete more than this share of open synced reminders...
CLEANUP_RATIO_MIN = 3      # ...once more than this many would be completed in one run
# ----------------------------------------------------------------------------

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
SP = r"(?:\s|&nbsp;|\u00a0)"
LEAD_RE = re.compile(r"(?:<[^>]+>|&[#\w]+;|[^\w✅<&])*")
# Notes wraps the brackets of an ID in their own <font> runs, so tags may sit between the parts.
TAGS = r"(?:<[^>]+>)*"
TOKEN_HTML_RE = re.compile(
    rf"{SP}*{TAGS}(?:⟦|&#10214;|&#x27e6;){TAGS}{ID}{TAGS}(?:⟧|&#10215;|&#x27e7;)(?:</[^>]+>)*", re.I)
CHECK_HTML_RE = re.compile(rf"✅{SP}*")
# A <div> without nested divs, and a run of empty ones (only breaks, spaces, inline tags) at the end.
DIV_RE = re.compile(r"<div\b[^>]*>((?:(?!</?div\b).)*)</div>", re.I | re.S)
INLINE = r"</?(?:b|i|u|tt|font|span)\b[^>]*>"
ITEM_RE = re.compile(r"(<li\b[^>]*>)((?:(?!</?li\b).)*)(</li>)", re.I | re.S)
ITEM_TAIL_RE = re.compile(rf"(?:<[^>]+>|{SP})*$")
BR_RE = re.compile(r"<br\s*/?>", re.I)
# Notes exports ⟦ and ⟧ in a fallback-font run; written back, that run gets a fixed font and size.
SYMBOL_RUN_RE = re.compile(
    r'<font face="AppleSymbols">(?:<span style="font-size: \d+px">)?([^<]*)(?:</span>)?</font>', re.I)
EMPTY_TAIL_RE = re.compile(rf"(?:\s*<div\b[^>]*>(?:{SP}|<br\s*/?>|{INLINE})*</div>)*\s*$", re.I)


# ------------------------------------------------------------ osascript ----
def jxa(script: str):
    p = subprocess.run(["osascript", "-l", "JavaScript"], input=script,
                       capture_output=True, text=True)
    if p.returncode != 0:
        raise RuntimeError(f"osascript failed: {p.stderr.strip()}")
    out = p.stdout.strip()
    return json.loads(out) if out else None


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


def write_notes(writes):
    """writes: [{id, expected, body}] -> {id: 'ok' | reason}"""
    return jxa(f"""
const N = Application('Notes');
const res = {{}};
for (const w of {json.dumps(writes)}) {{
  try {{
    const n = N.notes.byId(w.id);
    if (n.modificationDate().toISOString() !== w.expected) {{ res[w.id] = 'changed since read'; continue; }}
    n.body = w.body; res[w.id] = 'ok';
  }} catch (e) {{ res[w.id] = 'error: ' + e; }}
}}
JSON.stringify(res);
""")


def write_reminders(bodies, complete_ids):
    """bodies: {id: new notes text}; complete_ids: [id]"""
    return jxa(f"""
const R = Application('Reminders');
const res = {{}};
const bodies = {json.dumps(bodies)};
for (const id in bodies) {{
  try {{ R.reminders.byId(id).body = bodies[id]; res[id] = 'ok'; }} catch (e) {{ res[id] = 'error: ' + e; }}
}}
for (const id of {json.dumps(complete_ids)}) {{
  try {{ R.reminders.byId(id).completed = true; res[id] = 'ok'; }} catch (e) {{ res[id] = 'error: ' + e; }}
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


def add_token(content, tok):
    i = ITEM_TAIL_RE.search(content).start()      # right after the text, inside its own style run
    return content[:i] + f" ⟦{tok}⟧" + content[i:]


def strip_token(content):
    return TOKEN_HTML_RE.sub("", content)


def add_check(content):
    i = LEAD_RE.match(content).end()
    return content[:i] + "✅ " + content[i:]


def remove_check(content):
    return CHECK_HTML_RE.sub("", content, count=1)


def plain_brackets(body):
    """Unwrap the font runs Notes puts around ⟦ and ⟧, so they take the size of the text around them."""
    return SYMBOL_RUN_RE.sub(r"\1", body)


def trim_items(body):
    """Drop line breaks at the end of list items that have text: Notes shows `text<br></li>`
    as the text followed by an empty line once it is written back."""
    def trim(m):
        content = m.group(2)
        if not text_of(content).strip(" \t\r\n\u00a0"):
            return m.group(0)
        tail = ITEM_TAIL_RE.search(content).start()
        return m.group(1) + content[:tail] + BR_RE.sub("", content[tail:]) + m.group(3)
    return ITEM_RE.sub(trim, body)


def place_marker(body):
    """Move the line holding only MARKER to the end: two empty lines above it, nothing below."""
    marks = [m for m in DIV_RE.finditer(body) if text_of(m.group(1)).strip(" \t\r\n\u00a0") == MARKER]
    if not marks:
        return body
    rest = body
    for m in reversed(marks):
        rest = rest[:m.start()] + rest[m.end():].removeprefix("\n")
    rest = EMPTY_TAIL_RE.sub("", rest)
    if not rest:
        return body
    return rest + "\n<div><br></div>\n<div><br></div>\n" + marks[0].group(0)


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


def parse_note(note):
    lines = []
    for m in ELEM_RE.finditer(note["body"] or ""):
        lm = LINE_RE.match(text_of(m.group(1)))
        if not lm:
            continue
        lines.append({
            "note": note, "start": m.start(1), "end": m.end(1),
            "content": m.group(1), "new": m.group(1),
            "done": bool(lm.group(1)), "title": lm.group(2).strip(), "token": lm.group(5)[1:-1].lower() or None,
        })
    return lines


# ------------------------------------------------------------------ sync ----
def sync(notes, rems, now=None):
    """Pure planning step. Returns (note_writes, reminder_bodies_by_note, complete_ids, log)."""
    now = now or datetime.now(timezone.utc)
    quiet, grace = timedelta(minutes=QUIET_MINUTES), timedelta(minutes=GRACE_MINUTES)
    log = []

    for n in notes:
        n["blocked"] = ("is locked" if n["protected"]
                        else "has an attachment" if n["attachments"]
                        else "has a table" if "<table" in (n["body"] or "").lower()
                        else f"was edited in the last {QUIET_MINUTES} minutes"
                        if now - parse_time(n["modified"]) < quiet else None)
        n["editable"] = not n["blocked"]

    for r in rems:
        k = KEY_RE.search(r["body"])
        tok = k.group(1) if k else None
        r["token"] = tok.lower() if tok else None
        r["temp"] = k.group(2).lower() if k and not k.group(1) else None   # hash, only while unstamped
        r["key_raw"] = k.group(0) if k else None
        r["created_dt"] = parse_time(r["created"])

    lines = [l for n in notes for l in parse_note(n)]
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
            l["new"] = strip_token(l["new"])
            l["token"] = None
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
                     and not l["token"] and not l["done"] and not l.get("claimed")), None)
        if not cand:
            continue
        cand["claimed"] = True
        matched_temp.add(r["id"])
        if not cand["note"]["editable"]:
            log.append(f"wait: '{cand['note']['name']}' {cand['note']['blocked']}, will stamp '{cand['title']}' later")
            continue
        tok = new_token(taken, now)
        cand["new"] = add_token(cand["new"], tok)
        if r["completed"]:
            cand["new"] = add_check(cand["new"])
            cand["done"] = True
        cand["token"] = tok
        seen[tok] = cand
        rem_bodies.setdefault(cand["note"]["id"], {})[r["id"]] = \
            r["body"].replace(r["key_raw"], f"⟦{tok}|{h}⟧", 1)
        log.append(f"stamp {tok} -> '{cand['title']}' in '{cand['note']['name']}'")

    # 2. completion state Reminders -> Notes
    rem_by_token = {r["token"]: r for r in rems if r["token"]}
    for tok, l in seen.items():
        r = rem_by_token.get(tok)
        if not r or r["completed"] == l["done"]:
            continue
        if not l["note"]["editable"]:
            log.append(f"wait: '{l['note']['name']}' {l['note']['blocked']}, "
                       f"will {'✅' if r['completed'] else 'un-✅'} '{l['title']}' later")
            continue
        if r["completed"] and not l["done"]:
            l["new"] = add_check(l["new"]); l["done"] = True
            log.append(f"✅ '{l['title']}' in '{l['note']['name']}'")
        elif not r["completed"] and l["done"]:
            l["new"] = remove_check(l["new"]); l["done"] = False
            log.append(f"un-✅ '{l['title']}' in '{l['note']['name']}'")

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
    note_writes = []
    for n in notes:
        changed = [l for l in lines if l["note"] is n and l["new"] != l["content"]]
        if not changed or not n["editable"]:
            continue
        body = n["body"]
        for l in sorted(changed, key=lambda l: l["start"], reverse=True):
            body = body[:l["start"]] + l["new"] + body[l["end"]:]
        note_writes.append({"id": n["id"], "expected": n["modified"], "body": place_marker(trim_items(plain_brackets(body)))})

    return note_writes, rem_bodies, [r["id"] for r in complete], log


def main():
    if "--print-regex" in sys.argv:
        print("(?im)" + LINE_PATTERN)
        return
    notes = load_notes()
    if not notes:
        notify(f"No notes containing {MARKER} found. Skipping this run.")
        return
    rems = load_reminders()
    if rems is None:
        notify(f"Reminders list '{REMINDER_LIST}' not found. Skipping this run.")
        return
    note_writes, rem_bodies, complete_ids, log = sync(notes, rems)
    for entry in log:
        print(("[dry-run] " if DRY_RUN else "") + entry)
    if DRY_RUN:
        return

    ok_notes = set()
    if note_writes:
        res = write_notes(note_writes)
        for nid, status in res.items():
            if status == "ok":
                ok_notes.add(nid)
            else:
                print(f"note {nid}: {status}")
    bodies = {rid: b for nid, d in rem_bodies.items() if nid in ok_notes for rid, b in d.items()}
    if bodies or complete_ids:
        res = write_reminders(bodies, complete_ids)
        for rid, status in res.items():
            if status != "ok":
                print(f"reminder {rid}: {status}")


if __name__ == "__main__":
    main()
