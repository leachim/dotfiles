#!/usr/bin/env python3
"""friend_sync: two-way sync between Apple Notes (one note per friend) and Apple Reminders.

macOS only. Python 3.9+, standard library only. Notes and Reminders are reached through
`osascript` (JavaScript for Automation); all sync logic is plain Python.

Use from your own code:
    import friend_sync
    friend_sync.sync()                      # or sync(dry_run=True)

Or from the command line:
    python3 friend_sync.py [--dry-run] [--force] [--notes-folder PRM] [--list People]

Note format (title = friend's name; the lines can be anywhere in the note, other lines are ignored):
    Last contacted: 16/12/2026  most date styles are read (see parse_date); empty or missing = due today
    Frequency: 6 months         days / weeks / months / years, "6w", "every 2 months", "monthly"

Each friend gets one reminder titled "Get in touch with <first name>" (full name when two
tracked friends share a first name), due at Last contacted + Frequency.

Rules, per friend:
  * Completing the reminder sets "Last contacted" in the note to the completion date, written as
    DD/MM/YYYY, and reopens the same reminder with the next due date.
  * Editing Last contacted or Frequency in the note moves the due date.
  * Changing the due date in Reminders (snooze) is kept until the note changes again.
  * A note without a Frequency line (or with an empty one) is not tracked; its reminder is deleted.
  * When the sync can't be sure what a note says (locked, unreadable date or frequency, edited in
    the last few minutes), that friend's reminder is left exactly as it is.
A note in the folder that doesn't contain ⟦people⟧ gets it as its last line; an existing one is
left where it is. A note is only written when it must change, and then only the changed part:
see "note HTML" below.
Problems that need you are shown as a macOS notification, once each, and written to the log.
"""

from __future__ import annotations

import argparse
import calendar
import html
import json
import os
import re
import subprocess
import sys
import tempfile
from collections import Counter
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Callable, Dict, List, Optional, Tuple
from urllib.parse import parse_qs, quote, urlsplit

# ---------------------------------------------------------------- config

@dataclass
class Config:
    notes_folder: str = "PRM"
    reminders_list: str = "People"
    title: str = "Get in touch with {first}"  # {first} = first word of the note title, {name} = full title
    remind_hour: int = 9            # reminder time of day, local
    date_format: str = "%d/%m/%Y"   # how Last contacted is written back into the note
    log_history: bool = False       # also append "DD/MM/YYYY – contacted" to the note on completion
    link_shortcut: Optional[str] = "Open PRM note"  # Shortcut the reminder's link runs with the
                                    # note title as input; None = no link
    delete_orphans: bool = True     # delete reminders whose note is gone or has no Frequency
    quiet_minutes: int = 10         # leave a note alone while it was edited this recently
    max_delete: int = 3             # deleting more than this many reminders, and more than half of
                                    # them, in one run needs --force
    state_path: Path = field(default_factory=lambda: Path.home()
                             / "Library/Application Support/friend-sync/state.json")


# A reminder is tied to its note by the note's ID: in the link's id parameter, or, without a link,
# in a line "internal-sync:<id>". friend-sync:<id> lines are read too and rewritten.
TAG = "internal-sync:"
TAG_RE = re.compile(r"(?:internal|friend)-sync:(\S+)")
LINK_PREFIX = "shortcuts://run-shortcut?"


def note_link(cfg: "Config", name: str, fid: str) -> Optional[str]:
    """Link that runs cfg.link_shortcut with the note title as text input. The Shortcut ignores
    the id parameter, which ties the reminder to its note."""
    if not cfg.link_shortcut:
        return None
    return (f"{LINK_PREFIX}name={quote(cfg.link_shortcut, safe='')}"
            f"&input=text&text={quote(name, safe='')}&id={quote(fid, safe='')}")


def _query(line: str) -> dict:
    return parse_qs(urlsplit(line.strip()).query) if line.startswith(LINK_PREFIX) else {}


def reminder_key(body: str) -> Optional[str]:
    """The note ID a reminder's notes tie it to, if any."""
    for line in (body or "").splitlines():
        m = TAG_RE.search(line)
        ids = _query(line).get("id")
        if m or ids:
            return m.group(1) if m else ids[0]
    return None


def reminder_body(old: str, fid: str, link: Optional[str], shortcut: Optional[str] = None) -> str:
    """The reminder's notes: your own lines unchanged, then the link (or, without one, the tag line).
    Lines the sync wrote before (tag lines, links with an id or to `shortcut`) are replaced."""
    def ours(line: str) -> bool:
        q = _query(line)
        return bool(TAG_RE.search(line) or "id" in q or (shortcut and q.get("name") == [shortcut]))
    keep = [l for l in (old or "").splitlines() if not ours(l)]
    return "\n".join(keep + [link or TAG + fid])


_S = r"[ \t\u00a0]"
FREQ_LINE_RE = re.compile(rf"^{_S}*(?:contact{_S}+)?frequency{_S}*:(.*)$", re.I | re.M)
LAST_RE = re.compile(rf"^{_S}*last{_S}+contact(?:ed)?{_S}*:(.*)$", re.I | re.M)
MARKER = "⟦people⟧"   # added at the bottom of a note in the folder that doesn't contain it

# ---------------------------------------------------------------- note HTML
# Notes' HTML has one line per <div> (or <li>), lines separated by "\n", most ending in <br>.
# A note is only written when something in it must change, and then only that part is changed.
# Before writing, the whole body gets the same clean-up as in notes-reminders-sync, which undoes
# what Notes would otherwise change on a round trip (see plain_brackets and trim_items).

_SP = r"(?:\s|&nbsp;|\u00a0)"
_BLOCK = r"(?:div|p|br|li|ul|ol|h\d)"
# Group 1: start of a line plus inline tags and spaces; group 2: the "Last contacted:" label;
# group 3: the rest of the line up to the next block tag, inline tags included.
LAST_HTML_RE = re.compile(
    rf"((?:^|<(?:div|li|p)\b[^>]*>|<br\s*/?>|\n)(?:<(?!/?{_BLOCK}\b)[^>]*>|[ \t]|&nbsp;)*)"
    rf"(last(?:[ \t]|&nbsp;)+contact(?:ed)?(?:[ \t]|&nbsp;)*:)"
    rf"((?:(?!</?{_BLOCK}\b)[^\n])*)", re.I)
INLINE = r"</?(?:b|i|u|tt|font|span)\b[^>]*>"
ITEM_RE = re.compile(r"(<li\b[^>]*>)((?:(?!</?li\b).)*)(</li>)", re.I | re.S)
ITEM_TAIL_RE = re.compile(rf"(?:<[^>]+>|{_SP})*$")
BR_RE = re.compile(r"<br\s*/?>", re.I)
# Notes exports ⟦ and ⟧ in a fallback-font run; written back, that run gets a fixed font and size.
SYMBOL_RUN_RE = re.compile(
    r'<font face="AppleSymbols">(?:<span style="font-size: \d+px">)?([^<]*)(?:</span>)?</font>', re.I)
EMPTY_TAIL_RE = re.compile(rf"(?:\s*<div\b[^>]*>(?:{_SP}|<br\s*/?>|{INLINE})*</div>)*\s*$", re.I)


def text_of(content: str) -> str:
    return html.unescape(re.sub(r"<[^>]+>", "", content)).strip("\n")


def set_last_contacted(body: str, date_text: str, append: bool = True) -> str:
    """Put date_text where the old date was on the Last contacted line, in the old date's
    formatting; the label and every tag on the line stay as they are. Without such a line, add one
    at the end if `append`, else raise ValueError."""
    m = LAST_HTML_RE.search(body)
    if not m:
        if not append:
            raise ValueError("can't find the Last contacted line in the note's formatting; retype that line")
        return EMPTY_TAIL_RE.sub("", body) + f"\n<div>Last contacted: {date_text}<br></div>"
    parts = re.split(r"(<[^>]*>)", m.group(3))           # text, tag, text, tag, ...
    texts = [i for i in range(0, len(parts), 2) if re.sub(_SP, "", parts[i])]
    if texts:
        i = texts[0]
        lead = re.match(rf"{_SP}*", parts[i]).group(0)
        spaced = lead or any(re.match(rf"{_SP}", parts[j]) for j in range(0, i, 2))
        parts[i] = (lead if lead else "" if spaced else " ") + date_text
        for j in texts[1:]:
            parts[j] = ""
    else:
        spaced = re.search(rf"{_SP}$", m.group(3))
        parts.append(("" if spaced else " ") + date_text)
    return body[:m.start(3)] + "".join(parts) + body[m.end(3):]


def add_line(body: str, text: str) -> str:
    return EMPTY_TAIL_RE.sub("", body) + f"\n<div>{text}<br></div>"


def plain_brackets(body: str) -> str:
    """Unwrap the font runs Notes puts around ⟦ and ⟧, so they take the size of the text around them."""
    return SYMBOL_RUN_RE.sub(r"\1", body)


def trim_items(body: str) -> str:
    """Drop line breaks at the end of list items that have text: Notes shows `text<br></li>`
    as the text followed by an empty line once it is written back."""
    def trim(m):
        content = m.group(2)
        if not text_of(content).strip(" \t\r\n\u00a0"):
            return m.group(0)
        tail = ITEM_TAIL_RE.search(content).start()
        return m.group(1) + content[:tail] + BR_RE.sub("", content[tail:]) + m.group(3)
    return ITEM_RE.sub(trim, body)


def finish_body(body: str) -> str:
    """Clean-up applied to every body before it is written."""
    return trim_items(plain_brackets(body))

# ---------------------------------------------------------------- model

@dataclass
class Freq:
    n: int
    unit: str  # d, w, m, y


@dataclass
class Friend:
    id: str
    name: str
    freq: Optional[Freq] = None
    last: Optional[date] = None
    last_raw: Optional[str] = None   # text after "Last contacted:", None if missing or empty
    freq_raw: Optional[str] = None   # text after "Frequency:", None if missing or empty
    has_last_line: bool = False
    modified: Optional[str] = None   # note's modification date, ISO
    body: str = ""                   # note's HTML
    has_marker: bool = True
    hold: Optional[str] = None       # reason the note can't be trusted this run (locked, unreadable)
    busy: bool = False               # edited within quiet_minutes

    @property
    def first(self) -> str:
        return self.name.split()[0] if self.name.split() else self.name

    @property
    def last_unreadable(self) -> bool:
        return self.last is None and bool(self.last_raw)

    @property
    def freq_unreadable(self) -> bool:
        return self.freq is None and bool(self.freq_raw)

    def title(self, cfg: Config, unique: bool = True) -> str:
        return cfg.title.format(first=self.first if unique else self.name, name=self.name)


@dataclass
class Reminder:
    id: str
    name: str
    note_id: Optional[str]
    completed: bool
    due: Optional[date]
    completed_at: Optional[date]
    body: str = ""


_FREQ_WORDS = {"daily": (1, "d"), "weekly": (1, "w"), "fortnightly": (2, "w"), "biweekly": (2, "w"),
               "monthly": (1, "m"), "quarterly": (3, "m"), "yearly": (1, "y"), "annually": (1, "y"),
               "täglich": (1, "d"), "wöchentlich": (1, "w"), "monatlich": (1, "m"),
               "jährlich": (1, "y")}
_FREQ_RE = re.compile(
    r"(?:every|alle)?\s*(\d+)?\s*"
    r"(d|days?|tage?n?|w|wks?|weeks?|wochen?|m|mos?|mon|months?|monate?n?|y|yrs?|years?|jahre?n?)\b")


def parse_freq_value(text: str) -> Optional[Freq]:
    """"6 months", "6m", "every 2 weeks", "every month", "monthly", "3 Monate" -> Freq, else None."""
    s = (text or "").strip().lower()
    if s.split() and s.split()[0].strip(".,;") in _FREQ_WORDS:
        return Freq(*_FREQ_WORDS[s.split()[0].strip(".,;")])
    m = _FREQ_RE.match(s)
    if not m or (m.group(1) is None and not s.startswith(("every", "alle"))):
        return None
    n = int(m.group(1) or 1)
    unit = {"t": "d", "j": "y"}.get(m.group(2)[0], m.group(2)[0])
    return Freq(n, unit) if n > 0 else None


def parse_freq_line(text: str) -> Tuple[Optional[Freq], Optional[str]]:
    """(Freq, raw text) of the Frequency line. raw is None when the line is missing or empty;
    a non-empty raw with Freq None means the text couldn't be read."""
    m = FREQ_LINE_RE.search(text or "")
    if not m or not m.group(1).strip():
        return None, None
    raw = m.group(1).strip()
    return parse_freq_value(raw), raw


def parse_freq(text: str) -> Optional[Freq]:
    return parse_freq_line(text)[0]


_MONTHS = {"jan": 1, "feb": 2, "mar": 3, "mär": 3, "mae": 3, "apr": 4, "may": 5, "mai": 5, "jun": 6,
           "jul": 7, "aug": 8, "sep": 9, "oct": 10, "okt": 10, "nov": 11, "dec": 12, "dez": 12}


def _month(token: str) -> Optional[int]:
    return _MONTHS.get(token[:3]) if len(token) >= 3 and token.isalpha() else None


def _year(y: int) -> int:
    return 2000 + y if y < 100 else y


def parse_date(text: str, today: Optional[date] = None) -> Optional[date]:
    """Read a date written by hand. Day-first, as in Europe, unless that's impossible.

    Accepts e.g. 16/12/2026, 16.12.26, 16-12-2026, 2026-12-16, 20261216, 16 Dec 2026,
    16th of December 2026, December 16, 2026, 16. Dezember 2026, Dec 2026 and 12/2026 (= 1 Dec),
    16 Dec and 16/12 (= most recent 16 Dec, not in the future). Returns None if no date can be read.
    """
    today = today or date.today()
    s = (text or "").strip().lower()
    if not s:
        return None
    s = re.sub(r"<[^>]*>|&nbsp;", " ", s)
    try:
        m = re.search(r"(?<!\d)(\d{4})-(\d{1,2})-(\d{1,2})(?!\d)", s)          # ISO, possibly with a time
        if m:
            return date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
        m = re.fullmatch(r"(\d{4})(\d{2})(\d{2})", s)                  # 20261216
        if m:
            return date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
        m = re.search(r"(?<!\d)(\d{1,4})[./\-\s]+(\d{1,2})[./\-\s]+(\d{1,4})(?!\d)", s)
        if m:                                                          # all-numeric
            a, b, c = (int(x) for x in m.groups())
            if len(m.group(1)) == 4:
                return date(a, b, c)                                   # Y M D
            if b > 12 and a <= 12:
                a, b = b, a                                            # US style M/D/Y
            return date(_year(c), b, a)
        m = re.search(r"(?<!\d)(\d{1,2})[./\-](\d{1,2}|\d{4})(?!\d)", s)
        if m:
            a, b = int(m.group(1)), int(m.group(2))
            if len(m.group(2)) == 4 or b > 12:                         # 12/2026, 12/26 = month/year
                return date(_year(b), a, 1)
            d = date(today.year, b, a)                                 # 16/12, 16.12. = day/month
            return d if d <= today else date(today.year - 1, b, a)
    except ValueError:
        return None

    tokens = re.findall(r"[a-zäöü]+|\d+", re.sub(r"(\d)(st|nd|rd|th)\b", r"\1", s))
    month = next((_month(t) for t in tokens if _month(t)), None)
    if not month:
        return None
    nums = [t for t in tokens if t.isdigit()]
    year = next((int(t) for t in nums if len(t) == 4), None)
    rest = [int(t) for t in nums if len(t) <= 2]
    day = rest[0] if rest else None
    if year is None and len(rest) >= 2:
        year = _year(rest[1])
    try:
        if day is None:
            return date(year, month, 1) if year else None
        if year is None:
            d = date(today.year, month, day)
            return d if d <= today else date(today.year - 1, month, day)
        return date(year, month, day)
    except ValueError:
        return None


def parse_last(text: str, today: Optional[date] = None) -> Tuple[Optional[date], Optional[str]]:
    """Return (date, raw text) of the Last contacted line. raw is None when the line is missing
    or empty; a non-empty raw with date None means the text couldn't be read as a date."""
    m = LAST_RE.search(text or "")
    if not m or not m.group(1).strip():
        return None, None
    raw = m.group(1).strip()
    return parse_date(raw, today), raw


def add_months(d: date, n: int) -> date:
    y, m = divmod(d.month - 1 + n, 12)
    y, m = d.year + y, m + 1
    return date(y, m, min(d.day, calendar.monthrange(y, m)[1]))


def add_interval(d: date, f: Freq) -> date:
    if f.unit == "d":
        return d + timedelta(days=f.n)
    if f.unit == "w":
        return d + timedelta(weeks=f.n)
    if f.unit == "m":
        return add_months(d, f.n)
    return add_months(d, 12 * f.n)


def _parse_iso(iso: str) -> datetime:
    return datetime.fromisoformat(iso.replace("Z", "+00:00"))


def _local_date(iso: Optional[str]) -> Optional[date]:
    return _parse_iso(iso).astimezone().date() if iso else None


def read_friend(note: dict, today: date, now: datetime, cfg: Config) -> Friend:
    fr = Friend(note["id"], note["name"], modified=note.get("modified"))
    if note.get("locked"):
        fr.hold = "note is locked"
        return fr
    if note.get("text") is None or note.get("body") is None:
        fr.hold = "could not read the note"
        return fr
    text, fr.body = note["text"], note["body"]
    fr.has_marker = MARKER in text
    fr.freq, fr.freq_raw = parse_freq_line(text)
    fr.last, fr.last_raw = parse_last(text, today)
    fr.has_last_line = LAST_RE.search(text) is not None
    if fr.modified and now - _parse_iso(fr.modified) < timedelta(minutes=cfg.quiet_minutes):
        fr.busy = True
    return fr

# ---------------------------------------------------------------- planning (pure)

def plan_notes(friends: Dict[str, Friend], reminders: List[Reminder], today: date, cfg: Config
               ) -> Tuple[List[dict], set, List[str], List[str]]:
    """Note edits: Last contacted from completed reminders (only if later than what the note has),
    and MARKER at the bottom of notes that don't have it.

    Returns (actions, blocked, log, warnings). An action carries the whole new body and the note's
    modification date as read; one that records a completion also carries "date" and "iso".
    `blocked` = friends whose completion can't be written this run.
    """
    actions, log, warnings, blocked = [], [], [], set()
    latest: Dict[str, date] = {}
    for r in reminders:
        fr = friends.get(r.note_id) if r.note_id else None
        if r.completed and fr:
            when = r.completed_at or today
            latest[fr.id] = max(latest.get(fr.id, when), when)

    for fid, fr in friends.items():
        if fr.hold or fr.busy:
            if fid in latest:
                blocked.add(fid)
            continue
        body, did, a = fr.body, [], {"op": "write_note", "noteId": fid, "expected": fr.modified}
        when = latest.get(fid)
        if when and (fr.last is None or when > fr.last):
            text = when.strftime(cfg.date_format)
            try:
                body = set_last_contacted(body, text, append=not fr.has_last_line)
                if cfg.log_history:
                    body = add_line(body, f"{text} – contacted")
                a.update(date=text, iso=when.isoformat())
                did.append(f"reminder completed -> Last contacted {text}")
            except ValueError as e:
                blocked.add(fid)
                warnings.append(f"{fr.name}: could not write Last contacted ({e}). "
                                f"The reminder stays completed until this is fixed.")
        if not fr.has_marker:
            body = add_line(body, MARKER)
            did.append(f"adding {MARKER}")
        if not did:
            continue
        if re.search(r"<table\b", body, re.I):
            if "iso" in a:
                blocked.add(fid)
            warnings.append(f"{fr.name}: the note has a table, which writing to it would drop, "
                            f"so it is not changed ({', '.join(did)})")
            continue
        a["body"] = finish_body(body)
        actions.append(a)
        log.append(f"{fr.name}: " + ", ".join(did))
    return actions, blocked, log, warnings


def _due(d: date, cfg: Config) -> List[int]:
    return [d.year, d.month, d.day, cfg.remind_hour]


def plan_reminders(friends: Dict[str, Friend], reminders: List[Reminder], st_friends: Dict[str, dict],
                   today: date, cfg: Config, blocked: Optional[set] = None
                   ) -> Tuple[List[dict], Dict[str, dict], List[str], List[str]]:
    """Notes -> exactly one reminder per friend, due at Last contacted + Frequency.

    A completed reminder is reopened with the next due date rather than replaced, so each friend
    keeps one reminder. `blocked` = friends whose note update failed this run; their completed
    reminder is left completed so the completion is retried next run.
    Returns (actions, new friend state, log, warnings). Every action carries the friend's note id
    as "fid"; deletions of reminders whose note is gone carry "orphan": True.
    """
    blocked = blocked or set()
    actions, log, warnings, new_state = [], [], [], {}
    tagged: Dict[str, List[Reminder]] = {}
    untagged: Dict[str, List[Reminder]] = {}
    for r in reminders:
        if r.note_id:
            tagged.setdefault(r.note_id, []).append(r)
        else:
            untagged.setdefault(r.name, []).append(r)
    firsts = Counter(fr.first for fr in friends.values() if fr.freq)

    def act(fid: str, **a) -> None:
        actions.append({**a, "fid": fid})

    for fid, fr in friends.items():
        reason = (fr.hold
                  or (f'can\'t read Frequency "{fr.freq_raw}"' if fr.freq_unreadable else None)
                  or (f'can\'t read Last contacted "{fr.last_raw}"' if fr.freq and fr.last_unreadable else None))
        if not reason and not fr.busy and not fr.freq:
            continue  # not tracked; a reminder it still has is deleted below
        rs = tagged.pop(fid, [])
        if reason or fr.busy:
            # Don't guess: leave this friend's reminder exactly as it is until the note can be read.
            if reason:
                warnings.append(f"{fr.name}: {reason}, so the reminder is left as it is")
            else:
                log.append(f"{fr.name}: note edited in the last {cfg.quiet_minutes} minutes, syncing it next run")
            if fid in st_friends:
                new_state[fid] = st_friends[fid]
            continue

        title = fr.title(cfg, unique=firsts[fr.first] == 1)
        if not rs and untagged.get(title):
            # A matching reminder you made yourself: take it over instead of adding a second one.
            r0 = sorted(untagged.pop(title), key=lambda r: r.completed)[0]
            log.append(f'{fr.name}: linking existing reminder "{r0.name}"')
            rs = [r0]

        if fr.last and fr.last > today:
            warnings.append(f"{fr.name}: Last contacted {fr.last:%d/%m/%Y} is in the future, typo?")
        derived = add_interval(fr.last, fr.freq) if fr.last else today
        ds = derived.isoformat()
        st = st_friends.get(fid, {})

        if not rs:
            log.append(f"{fr.name}: creating reminder due {ds}")
            act(fid, op="create_reminder", name=title, body=reminder_body("", fid, note_link(cfg, fr.name, fid)),
                due=_due(derived, cfg))
            new_state[fid] = {"derived": ds, "set": ds}
            continue

        # Keep one: an open one if any, else the most recently completed. Delete the rest.
        rs.sort(key=lambda r: (r.completed, -(r.completed_at or date.min).toordinal()))
        r, extras = rs[0], rs[1:]
        for x in extras:
            log.append(f'{fr.name}: deleting extra reminder "{x.name}"')
            act(fid, op="delete_reminder", id=x.id)

        if r.completed:
            if fid in blocked:
                if st:
                    new_state[fid] = st
                continue
            log.append(f"{fr.name}: reopening reminder, next due {ds}")
            act(fid, op="reopen", id=r.id, due=_due(derived, cfg))
            new_state[fid] = {"derived": ds, "set": ds}
        else:
            cur = r.due.isoformat() if r.due else None
            if st.get("derived") != ds:
                # Note changed (Last contacted / Frequency edited, or a completion applied): note wins.
                if cur != ds:
                    log.append(f"{fr.name}: due date -> {ds}")
                    act(fid, op="set_due", id=r.id, due=_due(derived, cfg))
                new_state[fid] = {"derived": ds, "set": ds}
            elif cur != st.get("set"):
                # Note unchanged, due date edited in Reminders (snooze): keep it.
                log.append(f"{fr.name}: due date changed in Reminders to {cur}, keeping it")
                new_state[fid] = {"derived": ds, "set": cur}
            else:
                new_state[fid] = st
        if r.name != title:
            log.append(f'{fr.name}: reminder renamed "{r.name}" -> "{title}"')
            act(fid, op="rename", id=r.id, name=title)
        body = reminder_body(r.body, fid, note_link(cfg, fr.name, fid), cfg.link_shortcut)
        if [l.rstrip() for l in body.splitlines()] != [l.rstrip() for l in r.body.splitlines()]:
            log.append(f"{fr.name}: updating the reminder's link")
            act(fid, op="set_body", id=r.id, body=body, expected=r.body)

    if cfg.delete_orphans:
        for fid, rs in tagged.items():
            for r in rs:
                log.append(f'"{r.name}": no matching note with a Frequency line -> deleting reminder')
                act(fid, op="delete_reminder", id=r.id, orphan=True)
    return actions, new_state, log, warnings

# ---------------------------------------------------------------- Apple backend (osascript / JXA)

_READ_JS = r"""
function run(argv) {
  const cfg = JSON.parse(argv[0]);
  const Notes = Application('Notes'), Rem = Application('Reminders');
  const out = { folderCount: 0, notes: [], listCount: 0, reminders: [] };
  const folders = Notes.folders.whose({ name: cfg.notesFolder })();
  out.folderCount = folders.length;
  if (folders.length) {
    const ns = folders[0].notes;
    const ids = ns.id(), names = ns.name(), locked = ns.passwordProtected(), mod = ns.modificationDate();
    // Whole-folder reads fail as a whole if one note can't be read; then read note by note.
    let texts = null, bodies = null;
    try { texts = ns.plaintext(); bodies = ns.body(); } catch (e) { texts = bodies = null; }
    for (let i = 0; i < ids.length; i++) {
      const n = { id: ids[i], name: names[i], locked: !!locked[i],
                  modified: mod[i] ? mod[i].toISOString() : null, text: null, body: null };
      if (!n.locked) {
        if (texts) { n.text = texts[i] || ''; n.body = bodies[i] || ''; }
        else try { const x = Notes.notes.byId(ids[i]); n.text = x.plaintext() || ''; n.body = x.body() || ''; } catch (e) {}
      }
      out.notes.push(n);
    }
  }
  const lists = Rem.lists.whose({ name: cfg.remindersList })();
  out.listCount = lists.length;
  if (lists.length) {
    const rs = lists[0].reminders;
    const ids = rs.id(), names = rs.name(), bodies = rs.body(), done = rs.completed(),
          due = rs.dueDate(), cd = rs.completionDate();
    for (let i = 0; i < ids.length; i++) out.reminders.push({
      id: ids[i], name: names[i], body: bodies[i] || '', completed: !!done[i],
      due: due[i] ? due[i].toISOString() : null, completedAt: cd[i] ? cd[i].toISOString() : null });
  }
  return JSON.stringify(out);
}
"""

_APPLY_JS = r"""
function run(argv) {
  const p = JSON.parse(argv[0]);
  const Notes = Application('Notes'), Rem = Application('Reminders');
  const mk = c => new Date(c[0], c[1] - 1, c[2], c[3], 0, 0);
  let list = null;
  const getList = () => {
    if (!list) {
      const ls = Rem.lists.whose({ name: p.remindersList })();
      if (!ls.length) throw new Error('list ' + p.remindersList + ' not found');
      list = ls[0];
    }
    return list;
  };
  const results = [];
  for (const a of p.actions) {
    try {
      if (a.op === 'write_note') {
        const n = Notes.notes.byId(a.noteId);
        // Writing the body drops attachments, and would overwrite an edit made since the read.
        if (a.expected && n.modificationDate().toISOString() !== a.expected) throw new Error('the note changed during the sync');
        if (n.passwordProtected()) throw new Error('the note is locked');
        if (n.attachments.length) throw new Error('the note has an attachment, which writing to it would drop');
        n.body = a.body;
      } else if (a.op === 'create_reminder') {
        getList().reminders.push(Rem.Reminder({ name: a.name, body: a.body, dueDate: mk(a.due) }));
      } else if (a.op === 'set_due') {
        getList().reminders.byId(a.id).dueDate = mk(a.due);
      } else if (a.op === 'reopen') {
        const r = getList().reminders.byId(a.id);
        r.completed = false;
        r.dueDate = mk(a.due);
      } else if (a.op === 'set_body') {
        const r = getList().reminders.byId(a.id);
        if ((r.body() || '') !== a.expected) throw new Error('the reminder changed during the sync');
        r.body = a.body;
      } else if (a.op === 'rename') {
        getList().reminders.byId(a.id).name = a.name;
      } else if (a.op === 'delete_reminder') {
        Rem.delete(getList().reminders.byId(a.id));
      }
      results.push({ ok: true });
    } catch (e) {
      results.push({ ok: false, error: String(e) });
    }
  }
  return JSON.stringify(results);
}
"""

_NOTIFY_JS = r"""
function run(argv) {
  const app = Application.currentApplication();
  app.includeStandardAdditions = true;
  app.displayNotification(argv[0], { withTitle: 'Friend sync' });
  return 'null';
}
"""


class AppleBackend:
    """Talks to Notes and Reminders via osascript. Swap for a fake in tests."""

    def __init__(self, timeout: int = 300):
        self.timeout = timeout

    def _jxa(self, script: str, arg: str):
        with tempfile.NamedTemporaryFile("w", suffix=".js", delete=False) as f:
            f.write(script)
            path = f.name
        try:
            proc = subprocess.run(["osascript", "-l", "JavaScript", path, arg],
                                  capture_output=True, text=True, timeout=self.timeout)
        finally:
            os.unlink(path)
        if proc.returncode != 0:
            raise RuntimeError(f"osascript failed: {proc.stderr.strip()}")
        return json.loads(proc.stdout)

    def read(self, cfg: Config) -> dict:
        return self._jxa(_READ_JS, json.dumps({"notesFolder": cfg.notes_folder,
                                               "remindersList": cfg.reminders_list}))

    def apply(self, cfg: Config, actions: List[dict]) -> List[dict]:
        if not actions:
            return []
        results = self._jxa(_APPLY_JS, json.dumps({
            "remindersList": cfg.reminders_list, "actions": actions}))
        if len(results) != len(actions):
            raise RuntimeError(f"osascript returned {len(results)} results for {len(actions)} actions")
        return results

    def notify(self, message: str) -> None:
        try:
            self._jxa(_NOTIFY_JS, message)
        except Exception:
            pass

# ---------------------------------------------------------------- state

def load_state(path: Path) -> dict:
    try:
        s = json.loads(path.read_text())
    except (OSError, ValueError):
        s = {}
    if not isinstance(s, dict):
        s = {}
    s.setdefault("friends", {})
    s.setdefault("warnings", [])
    s.setdefault("error", None)
    return s


def save_state(path: Path, state: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(state, indent=2))
    tmp.replace(path)

# ---------------------------------------------------------------- sync

def sync(cfg: Optional[Config] = None, dry_run: bool = False, backend=None,
         log: Optional[Callable[[str], None]] = None, today: Optional[date] = None,
         now: Optional[datetime] = None, force: bool = False) -> List[str]:
    """Run one sync pass. Returns the log lines (also passed to `log` as they happen).

    Warnings (things that need you) are logged and shown as a notification once, when they first
    appear; a dry run logs all current warnings. An error is logged every run and notified when it
    differs from the previous run's, then re-raised.
    """
    cfg = cfg or Config()
    backend = backend or AppleBackend()
    now = now or datetime.now(timezone.utc)
    today = today or date.today()
    lines: List[str] = []
    prefix = "[dry-run] " if dry_run else ""

    def emit(msg: str) -> None:
        line = f"{datetime.now():%Y-%m-%d %H:%M:%S} {prefix}{msg}"
        lines.append(line)
        (log or print)(line)

    state = load_state(cfg.state_path)
    warnings: List[str] = []
    friends_state = state["friends"]
    error = None
    try:
        friends_state = _sync(cfg, backend, state["friends"], today, now, dry_run, force,
                              emit, warnings.append)
    except Exception as e:
        error = str(e) or type(e).__name__
        emit(f"error: {error}")
        raise
    finally:
        old = set(state["warnings"])
        for w in dict.fromkeys(warnings):
            if dry_run or w not in old:
                emit(f"warning: {w}")
                if not dry_run:
                    backend.notify(w)
        if error and error != state["error"] and not dry_run:
            backend.notify(f"Sync failed: {error}")
        if not dry_run:
            save_state(cfg.state_path, {"friends": friends_state, "warnings": list(dict.fromkeys(warnings)),
                                        "error": error})
    return lines


def _sync(cfg: Config, backend, st_friends: Dict[str, dict], today: date, now: datetime,
          dry_run: bool, force: bool, emit: Callable[[str], None], warn: Callable[[str], None]
          ) -> Dict[str, dict]:
    """One pass; returns the new friend state (the old one when nothing could be synced)."""
    snap = backend.read(cfg)
    if snap["folderCount"] == 0:
        warn(f'Notes folder "{cfg.notes_folder}" not found, nothing synced')
        return st_friends
    if snap["folderCount"] > 1:
        warn(f'{snap["folderCount"]} Notes folders are named "{cfg.notes_folder}", using the first')
    if snap["listCount"] == 0:
        warn(f'Reminders list "{cfg.reminders_list}" not found, nothing synced. Create it to start.')
        return st_friends
    if snap["listCount"] > 1:
        warn(f'{snap["listCount"]} Reminders lists are named "{cfg.reminders_list}", using the first')

    friends = {n["id"]: read_friend(n, today, now, cfg) for n in snap["notes"]}
    reminders = []
    for r in snap["reminders"]:
        reminders.append(Reminder(r["id"], r["name"], reminder_key(r["body"]), r["completed"],
                                  _local_date(r["due"]), _local_date(r["completedAt"]), r["body"] or ""))

    # Phase 1: completed reminders -> notes, and the marker.
    actions, blocked, msgs, warnings = plan_notes(friends, reminders, today, cfg)
    for w in warnings:
        warn(w)
    for m in msgs:
        emit(m)
    results = [{"ok": True}] * len(actions) if dry_run else backend.apply(cfg, actions)
    for a, res in zip(actions, results):
        fr = friends[a["noteId"]]
        if res.get("ok"):
            if "iso" in a:
                fr.last, fr.last_raw = date.fromisoformat(a["iso"]), a["date"]
        elif "iso" in a:
            blocked.add(fr.id)
            warn(f'{fr.name}: could not write Last contacted ({res.get("error")}). '
                 f'The reminder stays completed and is retried every run.')
        else:
            warn(f'{fr.name}: could not add {MARKER} ({res.get("error")}), retrying every run')

    # Phase 2: notes -> reminders.
    actions, new_state, msgs, warnings = plan_reminders(friends, reminders, st_friends, today, cfg, blocked)
    for w in warnings:
        warn(w)
    orphans = [a for a in actions if a.get("orphan")]
    tracked = sum(1 for r in reminders if r.note_id)
    if orphans and not force and (not friends or (len(orphans) > cfg.max_delete
                                                  and 2 * len(orphans) > tracked)):
        warn(f"would delete {len(orphans)} of {tracked} friend reminders at once, skipped. "
             f"Check with --dry-run, then run with --force if that's intended.")
        actions = [a for a in actions if not a.get("orphan")]
        msgs = [m for m in msgs if "no matching note" not in m]
    for m in msgs:
        emit(m)
    if dry_run:
        return st_friends
    for a, res in zip(actions, backend.apply(cfg, actions)):
        if not res.get("ok"):
            # Forget this friend's state, so the next run treats the note as changed and retries.
            new_state.pop(a["fid"], None)
            emit(f'{a["op"]} for "{friends[a["fid"]].name if a["fid"] in friends else a["fid"]}" '
                 f'failed ({res.get("error")}), retrying next run')
    return new_state


def main(argv: Optional[List[str]] = None) -> int:
    p = argparse.ArgumentParser(description="Sync friend notes in Apple Notes with Apple Reminders.")
    p.add_argument("--dry-run", action="store_true", help="show what would change, change nothing")
    p.add_argument("--force", action="store_true", help="allow deleting many reminders in one run")
    p.add_argument("--notes-folder", default=Config.notes_folder)
    p.add_argument("--list", dest="reminders_list", default=Config.reminders_list)
    p.add_argument("--title", default=Config.title, help='reminder title, e.g. "Get in touch with {first}"')
    p.add_argument("--state", type=Path, help="state file path")
    p.add_argument("--log-history", action="store_true", help="append a dated line to the note on completion")
    a = p.parse_args(argv)
    cfg = Config(notes_folder=a.notes_folder, reminders_list=a.reminders_list, title=a.title,
                 log_history=a.log_history)
    if a.state:
        cfg.state_path = a.state
    try:
        sync(cfg, dry_run=a.dry_run, force=a.force, log=lambda s: print(s, flush=True))
    except Exception:  # already logged by sync()
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
