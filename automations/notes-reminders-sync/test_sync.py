#!/usr/bin/env python3
"""Tests without Notes or Reminders: /usr/bin/python3 automations/notes-reminders-sync/test_sync.py"""
import copy
import hashlib
import html
import os
import re
import tempfile
import unittest
from datetime import datetime, timedelta, timezone

import notes_markdown as nm
import notes_reminders_sync as nrs

NOW = datetime(2026, 12, 4, 12, 0, tzinfo=timezone.utc)
OLD = (NOW - timedelta(days=1)).isoformat()
MARKS = {"[ ] ": "◦", "[x] ": "✓", "- ": "⁃"}

nrs.notify = lambda msg: None
nrs.time.sleep = lambda s: None


def h(title):
    return hashlib.md5(title.encode()).hexdigest()[:nrs.HASH_LEN]


def content(lines):
    """(HTML below the title, Body) as Notes gives them; "[ ] x" is a checklist line, "- x" a dashed one."""
    out, body = "", []
    for l in lines:
        mark = next((k for k in MARKS if l.startswith(k)), None)
        text = l[len(mark):] if mark else l
        esc = html.escape(text, quote=False).replace(";", "") or "<br>"
        out += f"<ul>\n<li>{esc}</li>\n</ul>\n" if mark else f"<div>{esc}</div>\n"
        body.append(f"\t{MARKS[mark]}\t{text}" if mark else text)
    return out, "\n".join(body)


def note(nid, *lines, modified=OLD):
    out, body = content([*lines, nrs.MARKER])
    return {"id": nid, "name": nid, "folder": "Notes", "protected": False, "modified": modified,
            "body": f"<h1>{nid}</h1>\n" + out, "attachments": 0, "bridge": (body, "")}


def rem(rid, title, token="", details="", completed=False, created=OLD):
    body = (details + "\n" if details else "") + f"⟦{token}|{h(title)}⟧"
    return {"id": rid, "name": title, "body": body, "completed": completed, "created": created}


def shown(w):
    """The lines a write puts into the note, in the notation of note()."""
    out = []
    for kind, depth, mark, runs in w["want"]:
        out.append({"◦": "[ ] ", "✓": "[x] ", "⁃": "- "}.get(mark, "") + "".join(t for t, f, u in runs))
    return out


def run(notes, rems, state=None, now=NOW):
    """Plan on copies, apply the plan to notes/rems/state in place, return the plan."""
    state = {} if state is None else state
    p = nrs.sync(copy.deepcopy(notes), copy.deepcopy(rems), dict(state), now)
    by_id = {r["id"]: r for r in rems}
    state.clear()
    state.update(p["state"])
    for w in p["writes"]:
        n = next(n for n in notes if n["id"] == w["id"])
        out, body = content(shown(w))
        n["body"], n["bridge"] = w["head"] + "\n" + out, (body, "")
        for rid, b in p["bodies"].get(w["id"], {}).items():
            by_id[rid]["body"] = b
        state.update(p["note_state"].get(w["id"], {}))
    for rid, done in p["completed"].items():
        by_id[rid]["completed"] = done
    return p


class SyncTest(unittest.TestCase):
    def fixture(self):
        notes = [
            note("a",
                 "[ ] New task @Dec 12 details",               # stamped
                 "[ ] Done elsewhere @remind ⟦de00000a⟧",      # reminder completed -> ticked
                 "✅ Reopened @remind ⟦de00000b⟧",             # reminder open, nothing known -> un-✅
                 "Copied @remind ⟦de00000c⟧",
                 "Copied again @remind ⟦de00000c⟧",            # duplicate ID stripped
                 "Plain done @remind ⟦de00000f⟧",              # reminder completed -> ✅
                 "Not a task"),
            note("b", "Fresh @remind", modified=NOW.isoformat()),   # inside the quiet period
        ]
        rems = [
            rem("r1", "New task", details="details"),
            rem("r2", "Done elsewhere", "de00000a", completed=True),
            rem("r3", "Reopened", "de00000b"),
            rem("r4", "Copied", "de00000c"),
            rem("r5", "Line deleted", "de00000d"),
            rem("r6", "Fresh"),
            rem("r7", "Too young", created=NOW.isoformat()),
            rem("r9", "Plain done", "de00000f", completed=True),
            {"id": "r8", "name": "Not synced", "body": "⟦something else⟧", "completed": False, "created": OLD},
        ]
        return notes, rems, {}

    def test_first_run_acts(self):
        notes, rems, state = self.fixture()
        p = run(notes, rems, state)
        self.assertEqual([w["id"] for w in p["writes"]], ["a"])
        self.assertEqual(list(p["bodies"]["a"]), ["r1"])
        self.assertEqual(p["completed"], {"r5": True})
        lines = shown(p["writes"][0])
        m = re.fullmatch(r"\[ \] New task @Dec 12 details ⟦(de[0-9a-f]{6})⟧", lines[0])
        self.assertTrue(m)
        self.assertEqual(rems[0]["body"], f"details\n⟦{m.group(1)}|{h('New task')}⟧")
        self.assertEqual(lines[1:], ["[x] Done elsewhere @remind ⟦de00000a⟧", "Reopened @remind ⟦de00000b⟧",
                                     "Copied @remind ⟦de00000c⟧", "Copied again @remind",
                                     "✅ Plain done @remind ⟦de00000f⟧", "Not a task", "", "", "⟦todo⟧"])

    def test_second_run_changes_nothing(self):
        notes, rems, state = self.fixture()
        run(notes, rems, state)
        p = run(notes, rems, state)
        self.assertEqual((p["writes"], p["bodies"], p["completed"]), ([], {}, {}))

    def test_time_passing_makes_pending_work_eligible(self):
        notes, rems, state = self.fixture()
        run(notes, rems, state)
        p = run(notes, rems, state, NOW + timedelta(hours=1))
        self.assertEqual([w["id"] for w in p["writes"]], ["b"])
        self.assertEqual(list(p["bodies"]["b"]), ["r6"])
        self.assertEqual(p["completed"], {"r7": True})

    def test_whichever_side_changed_last_wins(self):
        for line, completed, known, want_completed, want_line in (
                ("[x] T @re ⟦de00000a⟧", False, None, True, None),           # ticked in the note
                ("[x] T @re ⟦de00000a⟧", False, False, True, None),
                ("[x] T @re ⟦de00000a⟧", False, True, None, "[ ] T @re ⟦de00000a⟧"),   # reopened in Reminders
                ("[ ] T @re ⟦de00000a⟧", True, None, None, "[x] T @re ⟦de00000a⟧"),
                ("[ ] T @re ⟦de00000a⟧", True, False, None, "[x] T @re ⟦de00000a⟧"),
                ("[ ] T @re ⟦de00000a⟧", True, True, False, None)):          # unticked in the note
            with self.subTest(line=line, completed=completed, known=known):
                notes, rems = [note("a", line)], [rem("r", "T", "de00000a", completed=completed)]
                state = {} if known is None else {"de00000a": known}
                p = run(notes, rems, state)
                self.assertEqual(p["completed"], {} if want_completed is None else {"r": want_completed})
                self.assertEqual([shown(w)[0] for w in p["writes"]], [want_line] if want_line else [])
                p = run(notes, rems, state)
                self.assertEqual((p["writes"], p["completed"]), ([], {}))

    def test_new_line_already_ticked_is_stamped_and_completed(self):
        notes, rems = [note("a", "[x] T @re")], [rem("r", "T")]
        p = run(notes, rems)
        self.assertRegex(shown(p["writes"][0])[0], r"^\[x\] T @re ⟦de[0-9a-f]{6}⟧$")
        self.assertEqual(p["completed"], {"r": True})

    def test_unreadable_note_is_left_alone_and_completes_nothing(self):
        n = note("a", "[ ] T @re ⟦de00000a⟧", "[x] U @re ⟦de00000b⟧", "New @re")
        del n["bridge"]
        n["bridge_error"] = "gave no answer"
        rems = [rem("r", "T", "de00000a", completed=True), rem("u", "U", "de00000b"), rem("n", "New")]
        state = {"de00000b": True}
        p = run([n], rems, state)
        self.assertEqual((p["writes"], p["completed"], state), ([], {}, {"de00000b": True}))
        self.assertIn("wait: 'a' gave no answer, will ✅ 'T' later", p["log"])

    def test_empty_lines_above_a_tag_do_not_pile_up(self):
        n = note("a", "[ ] T @re ⟦de00000a⟧", "", "")
        n["body"] += "<div><br></div>\n<div><br></div>\n<div><br></div>\n"
        n["bridge"] = (n["bridge"][0] + "\n\n\n#todo", "")
        w = nrs.sync([n], [rem("r", "T", "de00000a", completed=True)], {}, NOW)["writes"][0]
        self.assertEqual((shown(w), w["tags"]), (["[x] T @re ⟦de00000a⟧", "", "", "⟦todo⟧"], ["#todo"]))

    def test_open_reminder_wins_over_completed_one_with_same_title(self):
        p = run([note("a", "[ ] Pay rent @remind")], [rem("old", "Pay rent", completed=True), rem("new", "Pay rent")])
        self.assertEqual(list(p["bodies"]["a"]), ["new"])
        self.assertEqual(p["completed"], {})
        self.assertTrue(shown(p["writes"][0])[0].startswith("[ ] "))

    def test_blocked_note_says_why_a_tick_is_pending(self):
        n = note("a", "Task @remind ⟦de00000a⟧")
        n["attachments"] = 1
        del n["bridge"]
        p = nrs.sync([n], [rem("r", "Task", "de00000a", completed=True)], {}, NOW)
        self.assertEqual(p["writes"], [])
        self.assertEqual(p["log"], ["wait: 'a' has an attachment, will ✅ 'Task' later"])

    def test_tables_do_not_count_as_attachments(self):
        table = "<div><object><table><tbody><tr><td><div>c</div></td></tr></tbody></table></object><br></div>\n"
        for attachments, writes in ((1, 1), (2, 0)):
            n = note("a", "[ ] Task @remind")
            n["body"] = n["body"].replace("<ul>", table + "<ul>", 1)
            n["bridge"], n["attachments"] = ("c\n" + n["bridge"][0], ""), attachments
            self.assertEqual(len(nrs.sync([n], [rem("r", "Task")], {}, NOW)["writes"]), writes)

    def test_title_hash_matches_the_shortcut(self):
        self.assertIn("a89eb2cc3c", nrs.title_hashes("Test task"))     # the value the README has you check


class FakeNotes:
    """One note; append() succeeds, fails, or garbles, in the given order."""
    def __init__(self, n, outcomes):
        self.n, self.outcomes = n, list(outcomes)

    def clear_note(self, nid, expected, head):
        if expected and expected != self.n["modified"]:
            return "changed since read"
        self.n["body"], self.n["bridge"] = head, ("", "")
        return "ok"

    def append(self, title, blocks):
        o = self.outcomes.pop(0)
        if o == "fail":
            raise nrs.ShortcutError("no answer")
        lines = [re.sub(r"\\(.)", r"\1", l.rstrip()) for b in blocks for l in b.split("\n")]
        out, body = content([l[2:] if l.startswith("- [") else l for l in (lines if o == "ok" else lines[1:])])
        self.n["body"] += "\n" + out
        self.n["bridge"] = (body, "")


class AwakeTest(unittest.TestCase):
    BOOT = datetime(2027, 1, 1, 8, 0, tzinfo=timezone.utc)

    def since(self, *events):
        log = "".join(f"2027-01-01 {t}:00 +0000 {kind:<20}\t{why}\n" for t, kind, why in events)
        got = nrs.awake_since(log.splitlines(), self.BOOT)
        return got and f"{got:%H:%M}"

    def test_a_background_wake_does_not_count(self):
        self.assertIsNone(self.since(("22:00", "Wake", ""), ("23:37", "Sleep", ""), ("23:53", "DarkWake", "")))

    def test_a_full_wake_counts_from_its_own_time(self):
        self.assertEqual(self.since(("07:00", "Sleep", ""), ("09:15", "DarkWake", ""), ("10:10", "Wake", "DarkWake to FullWake"),
                                    ("10:11", "Wake Requests", "x"), ("10:12", "Kernel Client Acks", "Sleep")), "10:10")

    def test_falling_back_to_a_background_wake_ends_it(self):
        self.assertIsNone(self.since(("10:55", "Wake", ""), ("10:56", "Sleep", "Entering DarkWake state")))

    def test_without_sleep_since_the_start_it_counts_from_there(self):
        self.assertEqual(self.since(), "08:00")
        self.assertEqual(self.since(("07:00", "Sleep", "")), "08:00")

    def test_nothing_is_read_or_written_too_soon(self):
        saved = nrs.awake_long_enough, nrs.recover, nrs.load_notes
        nrs.awake_long_enough = lambda: False
        nrs.recover = nrs.load_notes = lambda: self.fail("touched Notes")
        try:
            nrs.main()
        finally:
            nrs.awake_long_enough, nrs.recover, nrs.load_notes = saved


class WarnTest(unittest.TestCase):
    def setUp(self):
        self.sent = []
        self.notify, nrs.notify = nrs.notify, self.sent.append

    def tearDown(self):
        nrs.notify = self.notify

    def warned(self, n, missing=False):
        """The notifications of one run."""
        self.sent.clear()
        nrs.sync([n], [], {}, NOW)
        nrs.warn([n], missing)
        return list(self.sent)

    def broken(self, **kw):
        n = note("a", "[ ] T @re", **kw)
        del n["bridge"]
        return {**n, "bridge_error": "shares its title with other notes (2)"}

    def test_same_title_on_every_run(self):
        for _ in range(2):
            self.assertEqual(self.warned(self.broken()), ["'a' isn't written: it shares its title with other notes (2)"])
        self.assertEqual(self.warned(self.broken(modified=NOW.isoformat())), [])    # still being edited
        self.assertEqual(self.warned(note("a", "[ ] T @re")), [])

    def test_attachment_on_every_run(self):
        for _ in range(2):
            n = {**note("a", "[ ] T @re"), "attachments": 1}
            self.assertEqual(self.warned(n), ["'a' isn't written: it has an attachment"])
        self.assertEqual(self.warned({**n, "modified": NOW.isoformat()}), [])       # still being edited

    def test_locked_and_untitled(self):
        for _ in range(2):
            self.assertEqual(self.warned({**note("a", "[ ] T @re"), "protected": True, "body": None}), ["'a' isn't written: it is locked"])
        self.sent.clear()
        n = note("a", "[ ] T @re")
        n["body"] = n["body"].replace("<h1>a</h1>", "<ul>\n<li>a</li>\n</ul>")
        self.assertEqual(nrs.sync([n], [rem("r", "T")], {}, NOW)["writes"], [])
        self.assertEqual(self.sent, ["'a' isn't written: it has no title line"])

    def test_content_that_cannot_be_converted(self):
        def with_html(old, new, body=None):
            n = note("a", "[ ] T @re", "x")
            self.assertIn(old, n["body"])
            n["body"] = n["body"].replace(old, new, 1)
            n["bridge"] = (body or n["bridge"][0], "")
            return n
        cell = "<div><object><table><tbody><tr><td>{}</td></tr></tbody></table></object><br></div>".format
        for n, why in ((with_html("<h1>a", "<h1>a <br>b"), "in the title"),
                       (with_html("<div>x</div>", "<div>x<br>y</div>"), "Shift-Return in 'x / y'"),
                       (with_html("<div>x</div>", "<div>x<br>y</div>", "\t◦\tT @re\nx\ny\n" + nrs.MARKER), "Shift-Return in 'x / y'"),
                       (with_html("<div>x</div>", "<div>x\u2028y</div>", "\t◦\tT @re\nx\u2028y\n" + nrs.MARKER), "Shift-Return in 'x / y'"),
                       (with_html("<div>x</div>", cell("<ul><li>x</li></ul>")), "a list, heading or line in a table"),
                       (with_html("<div>x</div>", cell("<div>x <br> y</div>")), "a tag or line break in a table")):
            with self.subTest(why):
                sent = self.warned(n)
                self.assertEqual(len(sent), 1)
                self.assertIn(why, sent[0])

    def test_missing_shortcut_is_one_warning(self):
        n = {**self.broken(), "bridge_error": "needs the Shortcut"}
        self.assertEqual(len(self.warned(n, missing=True)), 1)


class WriteTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        nrs.SUPPORT_DIR = self.dir.name
        self.n = note("a", "[ ] T @re ⟦de00000a⟧", "[x] Other")
        self.before = self.n["bridge"][0]
        self.w = nrs.sync([copy.deepcopy(self.n)], [rem("r", "T", "de00000a", completed=True)], {}, NOW)["writes"][0]

    def tearDown(self):
        self.dir.cleanup()

    def use(self, *outcomes):
        f = FakeNotes(self.n, outcomes)
        nrs.clear_note, nrs.note_html = f.clear_note, lambda nid: self.n["body"]
        nrs.ns.append, nrs.ns.read_note = f.append, lambda title: self.n["bridge"]

    def pending(self):
        d = nrs.path(nrs.PENDING_DIR)
        return os.listdir(d) if os.path.isdir(d) else []

    def test_write(self):
        self.use("ok")
        self.assertEqual(nrs.write_note(self.w), "ok")
        self.assertIn("✓\tT @re", self.n["bridge"][0])
        self.assertEqual(self.pending(), [])

    def test_note_edited_meanwhile_is_not_touched(self):
        self.use()
        self.n["modified"] = NOW.isoformat()
        self.assertEqual(nrs.write_note(self.w), "changed since read")
        self.assertEqual((self.n["bridge"][0], self.pending()), (self.before, []))

    def test_wrong_result_is_rolled_back(self):
        for first in ("fail", "garble"):
            with self.subTest(first):
                self.tearDown()
                self.setUp()
                self.use(first, "ok")
                self.assertTrue(nrs.write_note(self.w).startswith("restored, not updated"))
                self.assertEqual((self.n["bridge"][0].split("\n")[:2], self.pending()), (self.before.split("\n")[:2], []))

    def test_failed_rollback_is_recovered_by_the_next_run(self):
        self.use("fail", "fail")
        self.assertTrue(nrs.write_note(self.w).startswith("NOT RESTORED"))
        self.assertEqual(len(self.pending()), 1)
        self.use("fail")
        self.assertFalse(nrs.recover())
        self.use("ok")
        self.assertTrue(nrs.recover())
        self.assertEqual((self.n["bridge"][0].split("\n")[:2], self.pending()), (self.before.split("\n")[:2], []))

    def test_recovery_does_not_take_a_note_with_only_a_table_for_empty(self):
        self.use("fail", "fail")
        nrs.write_note(self.w)
        self.n["body"] = "<h1>a</h1>\n<div><object><table><tbody><tr><td><div>c</div></td></tr></tbody></table></object><br></div>"
        self.n["bridge"] = ("c", "")
        self.use()                                      # any append would raise
        self.assertFalse(nrs.recover())

    def test_recovery_never_overwrites_other_content(self):
        self.use("fail", "fail")
        nrs.write_note(self.w)
        out, body = content(["typed since"])
        self.n["body"] += out
        self.n["bridge"] = (body, "")
        self.use()
        self.assertFalse(nrs.recover())
        self.assertEqual((self.n["bridge"][0], len(self.pending())), ("typed since", 1))

    def versions(self):
        d = nrs.path(nrs.VERSIONS_DIR)
        out = []
        for name in sorted(os.listdir(d)) if os.path.isdir(d) else []:
            with open(os.path.join(d, name), encoding="utf-8") as f:
                out.append(f.read())
        return out

    def test_the_previous_version_is_saved_before_the_note_is_cleared(self):
        self.use("ok")
        html_before, clear, seen = self.n["body"], nrs.clear_note, []
        nrs.clear_note = lambda *a: seen.append(self.versions()) or clear(*a)
        nrs.write_note(self.w)
        self.assertEqual(len(seen[0]), 1)
        self.assertIn(self.before, seen[0][0])
        self.assertIn(html_before, seen[0][0])

    def test_nothing_is_cleared_when_the_version_cannot_be_saved(self):
        self.use()
        with open(nrs.path(nrs.VERSIONS_DIR), "w"):
            pass                                        # a file where the folder belongs
        with self.assertRaises(OSError):
            nrs.write_note(self.w)
        self.assertEqual(self.n["bridge"][0], self.before)

    def test_what_a_rollback_replaces_is_saved_too(self):
        self.use("garble", "ok")
        nrs.write_note(self.w)
        self.assertEqual(len(self.versions()), 2)

    def test_old_versions_are_deleted_only_after_the_limit(self):
        self.assertGreaterEqual(nrs.KEEP_DAYS, 7)
        os.makedirs(nrs.path(nrs.VERSIONS_DIR))
        for name, days in (("recent", nrs.KEEP_DAYS - 1), ("old", nrs.KEEP_DAYS + 1)):
            file = nrs.path(nrs.VERSIONS_DIR, name + ".txt")
            with open(file, "w") as f:
                f.write(name)
            then = datetime.now().timestamp() - days * 86400
            os.utime(file, (then, then))
        self.use("ok")
        nrs.write_note(self.w)
        left = self.versions()
        self.assertIn("recent", left)
        self.assertNotIn("old", left)

    def test_a_tag_that_comes_back_without_its_name_is_reported(self):
        self.use()
        self.n["body"] = "<h1>a</h1>\n<div>x</div>\n<div><br></div>"
        self.n["bridge"] = ("x\n#…", "")
        sent, tag, notify = [], nrs.ns.tag, nrs.notify
        nrs.ns.tag, nrs.notify = lambda *a, **k: None, sent.append
        try:
            nrs.restore_tags({"id": "a", "name": "a", "tags": ["#todo"]})
        finally:
            nrs.ns.tag, nrs.notify = tag, notify
        self.assertEqual(len(sent), 1)
        self.assertIn("#todo", sent[0])


class MarkdownTest(unittest.TestCase):
    def md(self, html_body, body, md=""):
        lines, tags = nm.settle(nm.read("<div>T</div>\n" + html_body, body, md)[1])
        return nm.blocks(lines), tags

    def test_typed_symbols_are_escaped(self):
        self.assertEqual(self.md("<div># a *b* &ltc&gt &ampamp; ==d==</div>", "# a *b* <c> &amp; ==d=="),
                         (["\\# a \\*b\\* \\<c\\> \\&amp\\; \\=&#8203;\\=d\\=&#8203;\\=  "], []))

    def test_list_marks_ticks_and_nesting(self):
        self.assertEqual(self.md("<ul>\n<li>a<br></li>\n<ul>\n<li>b</li>\n</ul>\n<li>c</li>\n</ul>", "◦\ta\n\t✓\tb\n\t⁃\t\t⁃\tc"),
                         (["- [ ] a  \n    - [x] b  \n- c  "], []))

    def test_text_right_after_a_list_is_appended_separately(self):
        self.assertEqual(self.md("<ul>\n<li>a</li>\n</ul>\n<div>b</div>", "◦\ta\nb"), (["- [ ] a  ", "b  "], []))

    def test_items_indented_without_a_parent_move_left(self):
        def written(*items):
            lines = [{"kind": "li" if m else "p", "depth": d, "mark": m, "runs": [(t, frozenset(), None)] if t else []} for m, d, t in items]
            return nm.blocks(nm.settle(lines)[0])
        self.assertEqual(written(("⁃", 1, "a"), ("⁃", 2, "b"), ("•", 1, "c")), ["- a  \n    - b  \n* c  "])
        self.assertEqual(written(("", 0, "t"), ("⁃", 1, "a")), ["t  \n- a  "])
        self.assertEqual(written(("⁃", 0, "a"), ("", 0, "t"), ("", 0, ""), ("⁃", 1, "b")), ["- a  ", "t  \n  \n- b  "])
        self.assertEqual(written(("•", 0, "a"), ("•", 2, "b"), ("•", 2, "c"), ("•", 1, "d")), ["* a  \n    * b  \n    * c  \n    * d  "])
        self.assertEqual(written(("⁃", 0, "a"), ("", 0, ""), ("⁃", 1, "b")), ["- a  \n  \n    - b  "])     # an empty line keeps the parent

    def test_empty_list_items_are_kept(self):
        self.assertEqual(self.md("<div>t</div>\n<ul>\n<li><br></li>\n<li>b</li>\n<li><br></li>\n</ul>", "t\n\t⁃\t\n\t⁃\tb\n\t◦\t"),
                         (["t  \n- &nbsp;  \n- b  \n- [ ] &nbsp;  "], []))

    def test_quotes_come_from_the_export_and_a_typed_sign_does_not_count(self):
        self.assertEqual(self.md("<div>q</div>\n<div><br></div>\n<div>&gt t</div>", "q\n\n> t", "> q  \n  \n> t  "),
                         (["> q  \n  \n\\> t  "], []))

    def test_mail_addresses_become_links(self):
        self.assertEqual(self.md("<div>to a@b.de now</div>", "to a@b.de now"), (["to [a\\@b\\.de](mailto:a@b.de) now  "], []))

    def test_underline_and_colour_are_dropped_and_other_formats_kept(self):
        self.assertEqual(self.md('<div><u>a</u> <font color="#FF0000">b</font> <b>c</b> <i>d</i> <a href="https://e.de/f">g</a></div>', "a b c d g"),
                         (["a b **c** *d* [g](https://e.de/f)  "], []))

    def test_tags(self):
        self.assertEqual(self.md("<div>x <br> y</div>\n<div><br></div>\n<div>⟦todo⟧ <br></div>\n<div><b><br></b> </div>",
                                 "x #one y\n\n⟦todo⟧ #todo\n#two "),
                         (["x \\#one y  \n  \n⟦todo⟧  "], ["#one", "#todo", "#two"]))

    def test_first_line_with_only_a_tag(self):
        self.assertEqual(nm.read("<div>T</div><div><br></div><div><br></div><div>x</div>", "#one\nx", "")[0], 1)
        # A tag alone on a line that the HTML shows as empty.
        for gap, body in (("<div><br><br></div>", "a\n#one\n\nb"), ("<div><br><br></div>", "a\n\n#one\nb"), ("<div></div>", "a\n#one\nb")):
            self.assertEqual(self.md(f"<div>a</div>\n{gap}\n<div>b</div>", body)[1], ["#one"])
        with self.assertRaises(nm.Unsupported):
            self.md("<div>a</div>\n<div><br><br></div>\n<div>b</div>", "a\n#one more\n\nb")

    def test_dividers_made_in_notes_and_the_tag_below(self):
        gap = "<div><br></div>\n"
        html_body = "<div><br><br></div>\n<div>a</div>\n<div><br><br></div>\n" + gap * 2 + "<div>b</div>\n" + gap * 2
        want = (["\n---\n\na  \n\n---\n\n&nbsp;  \n  \nb  "], ["#x"])
        md = "---  \na  \n---  \n  \n  \nb  \n  \n#x  \n"
        for body in ("\na\n\n\n\nb\n\n", "a\n\n\n\nb"):
            self.assertEqual(self.md(html_body, body, md), want)
        # Without dividers in the export, two <br> are two empty lines.
        self.assertEqual(self.md("<div>a</div>\n<div><br><br></div>\n<div>b</div>", "a\n\n\nb", "a\n\n\nb"), (["a  \n  \n  \nb  "], []))

    def test_divider_below_the_title_is_not_appended(self):
        def line(kind, text=""):
            return {"kind": kind, "depth": 0, "mark": "", "runs": [(text, frozenset(), None)] if text else []}
        gap, rule = "\n<div><br></div>", "\n<div><hr></div>"
        self.assertEqual(nm.top_and_blocks([line("hr"), line("p"), line("p", "a")], 0), (rule, ["&nbsp;  \na  "]))
        self.assertEqual(nm.top_and_blocks([line("hr"), line("p", "a"), line("hr")], 1), (gap + rule, ["a  \n\n---\n\n&nbsp;  "]))
        self.assertEqual(nm.top_and_blocks([line("p", "a")], 1), (gap * 2, ["a  "]))
        self.assertEqual(nm.top_and_blocks([line("hr")], 0), (rule, []))

    def test_dividers_in_a_row_at_the_end_and_beside_tables(self):
        rule, gap, li = "<div><hr/></div>\n", "<div><br></div>\n", "<ul>\n<li>x</li>\n</ul>\n"
        self.assertEqual(self.md("<div>a</div>\n" + rule * 2 + "<div>b</div>", "a\n\n\nb"),
                         (["a  \n\n---\n\n&nbsp;  \n\n---\n\nb  "], []))
        self.assertEqual(self.md(li + rule, "\t◦\tx\n\n"), (["- [ ] x  \n\n---\n\n&nbsp;  "], []))
        t = "<div><object><table><tbody><tr><td><div>c</div></td></tr></tbody></table></object><br></div>\n"
        self.assertEqual(self.md(li + rule + t, "\t◦\tx\n\nc"), (["- [ ] x  \n\n---\n\n\n| c |\n| - |"], []))
        # On top, whether or not the body shows them.
        for body in ("\n\n\n\t◦\tx", "\n\t◦\tx", "\t◦\tx"):
            lines = nm.read("<div>T</div>\n" + rule * 2 + gap + li, body, "")[1]
            self.assertEqual([l["kind"] for l in nm.settle(lines)[0]], ["hr", "hr", "p", "li"])

    def test_tags_the_body_does_not_show(self):
        self.assertEqual(self.md("<div>x <br> y</div>\n<div>call #5 now</div>\n<div>z <br></div>\n<div>end</div>", "x  y\ncall #5 now\nz \nend",
                                 "x #one y  \ncall #5 now  \nz #two  \nend  \n#three"),
                         (["x \\#one y  \ncall \\#5 now  \nz \\#two  \nend  "], ["#one", "#two", "#three"]))
        with self.assertRaises(nm.Unsupported):         # never dropped silently
            self.md("<div>x</div>", "x", "other text #lost")

    def test_table_with_everything_a_cell_can_hold(self):
        cell = "<td><div>{}</div>\n</td>".format
        t = ("<div><object><table>\n<tbody>\n<tr>" + cell("<b>a|b</b>") + "<td><br></td></tr>\n<tr>" + cell("x</div>\n<div>y")
             + cell('<a href="https://e.com/p">z</a>') + "</tr>\n</tbody>\n</table></object><br></div>\n")
        self.assertEqual(self.md("<div>s</div>\n" + t + "<div>e</div>", "s\na|b\t\nx\ny\tz\ne"),
                         (["s  ", "\n| **a\\|b** | &nbsp; |\n| - | - |\n| x&#10;y | [z](https://e.com/p) |", "e  "], []))

    def test_empty_lines_beside_a_table_are_kept(self):
        t = "<div><object><table><tbody><tr><td><div>c</div></td></tr></tbody></table></object><br></div>\n"
        gap = "<div><br></div>\n"
        self.assertEqual(self.md("<div>s</div>\n" + gap * 2 + t + gap * 2 + "<div>e</div>", "s\n\n\nc\n\n\ne"),
                         (["s  \n  \n&nbsp;  \n\n| c |\n| - |", "&nbsp;  \n  \ne  "], []))

    def test_table_of_empty_cells_at_the_end(self):
        t = "<div><object><table><tbody><tr><td><br></td><td><br></td></tr></tbody></table></object><br></div>"
        self.assertEqual(self.md("<div>s</div>\n" + t, "s\n\t\n"), (["s  ", "\n| &nbsp; | &nbsp; |\n| - | - |"], []))

    def test_links_to_other_notes(self):
        url = "applenotes:note/5b93bf54-cc2f?ownerIdentifier=_87f5"
        self.assertEqual(self.md(f'<div>see <a href="{url}">My agenda</a></div>', "see My agenda"), ([f"see [My agenda]({url})  "], []))
        # Without a name of its own the link is missing in the HTML.
        for html_body, body, md, line in (
                ("<div>a</div>\n<div><br><br></div>\n<div><hr/></div>\n<div>b</div>", "a\nAgenda\n\nb", "a  \nAgenda\ufffc  \n\n---\n\ufffc  \nb  ", "Agenda"),
                ("<ol>\n<li>see <br> now</li>\n</ol>", "\t1.\tsee Agenda now", "1. see Agenda\ufffc now  ", "see Agenda now")):
            with self.assertRaisesRegex(nm.Unsupported, f"a link to another note in '{line}'"):
                self.md(html_body, body, md)
        with self.assertRaisesRegex(nm.Unsupported, "Shift-Return"):    # a tag elsewhere is no such link
            self.md("<div>x <br> y</div>\n<div>a<br>b</div>", "x #one y\na\nb", "x #one\ufffc y  \na  \nb  ")

    def test_text_that_only_the_export_shows_is_never_dropped(self):
        li = "<ul>\n<li><br></li>\n<li>b</li>\n</ul>"
        for html_body, body, md in (
                ("<div><br></div>\n<div>b</div>", "\nb", "Agenda\ufffc  \nb  "),
                ("<div>b</div>\n<div><br></div>", "b\n", "b  \nAgenda\ufffc  "),
                (li, "\t◦\t\n\t◦\tb", "- [ ] Agenda\ufffc  \n- [ ] b  ")):
            with self.subTest(md), self.assertRaisesRegex(nm.Unsupported, "Agenda"):
                self.md(html_body, body, md)
        with self.assertRaisesRegex(nm.Unsupported, "no readable text"):
            self.md(li, "\t◦\t\n\t◦\tb", "- [ ] \ufffc  \n- [ ] b  ")
        # Tags, typed or real, and dividers are no lost text.
        self.assertEqual(self.md("<div>x #one y <br></div>", "x #one y #two", "x #one y #two\ufffc  ")[1], ["#two"])
        self.assertEqual(self.md("<div>a</div>\n<div><hr/></div>\n<div>b</div>", "a\n\nb", "a  \n\n---\n\ufffc  \nb  ")[1], [])

    def test_a_tag_without_its_name_is_refused(self):
        for body, md in (("x\n#…", "x\n#…\ufffc"), ("x\n#…", ""), ("x\n", "x\n#…\ufffc")):
            with self.subTest(body=body, md=md), self.assertRaisesRegex(nm.Unsupported, "a tag without its name"):
                self.md("<div>x</div>\n<div><br></div>", body, md)

    def test_what_does_not_fit_together_is_refused(self):
        with self.assertRaises(nm.Unsupported):
            self.md("<div>a</div>", "b")
        with self.assertRaises(nm.Unsupported):
            self.md("<div>a</div><div>b</div>", "a")


if __name__ == "__main__":
    unittest.main()
