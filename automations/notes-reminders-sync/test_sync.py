#!/usr/bin/env python3
"""Tests for the planning step: /usr/bin/python3 automations/notes-reminders-sync/test_sync.py"""
import copy
import hashlib
import re
import unittest
from datetime import datetime, timedelta, timezone

import notes_reminders_sync as nrs

NOW = datetime(2026, 12, 4, 12, 0, tzinfo=timezone.utc)
OLD = (NOW - timedelta(days=1)).isoformat()

nrs.notify = lambda msg: None


def h(title):
    return hashlib.md5(title.encode()).hexdigest()[:nrs.HASH_LEN]


def note(nid, *lines, modified=OLD):
    body = "<div>Tasks</div>" + "".join(f"<div>{l}</div>" for l in lines) + f"<div>{nrs.MARKER}</div>"
    return {"id": nid, "name": nid, "folder": "Notes", "protected": False, "modified": modified,
            "body": body, "attachments": 0}


def rem(rid, title, token="", details="", completed=False, created=OLD):
    body = (details + "\n" if details else "") + f"⟦{token}|{h(title)}⟧"
    return {"id": rid, "name": title, "body": body, "completed": completed, "created": created}


def run(notes, rems, now=NOW):
    """Plan on copies, apply the plan to notes/rems in place, return the plan."""
    writes, bodies, complete, log = nrs.sync(copy.deepcopy(notes), copy.deepcopy(rems), now)
    by_id = {r["id"]: r for r in rems}
    for w in writes:
        n = next(n for n in notes if n["id"] == w["id"])
        n["body"] = w["body"]
        for rid, b in bodies.get(w["id"], {}).items():
            by_id[rid]["body"] = b
    for rid in complete:
        by_id[rid]["completed"] = True
    return writes, bodies, complete


class SyncTest(unittest.TestCase):
    def fixture(self):
        notes = [
            note("a",
                 "- New task @Dec 12 details",                 # stamped
                 "Done elsewhere @remind ⟦de00000a⟧",          # reminder completed -> ✅
                 "✅ Reopened @remind ⟦de00000b⟧",             # reminder reopened -> un-✅
                 "Copied @remind ⟦de00000c⟧",
                 "Copied again @remind ⟦de00000c⟧",            # duplicate ID stripped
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
            {"id": "r8", "name": "Not synced", "body": "⟦something else⟧", "completed": False, "created": OLD},
        ]
        return notes, rems

    def test_first_run_acts(self):
        notes, rems = self.fixture()
        writes, bodies, complete = run(notes, rems)
        self.assertEqual([w["id"] for w in writes], ["a"])
        self.assertEqual(list(bodies["a"]), ["r1"])
        self.assertEqual(complete, ["r5"])
        body = notes[0]["body"]
        m = re.search(r"New task @Dec 12 details ⟦(de[0-9a-f]{6})⟧</div>", body)   # NOW is in December
        self.assertTrue(m)
        self.assertEqual(rems[0]["body"], f"details\n⟦{m.group(1)}|{h('New task')}⟧")
        self.assertIn("<div>✅ Done elsewhere", body)
        self.assertIn("<div>Reopened", body)
        self.assertEqual(body.count("⟦de00000c⟧"), 1)

    def test_second_run_changes_nothing(self):
        notes, rems = self.fixture()
        run(notes, rems)
        self.assertEqual(run(notes, rems), ([], {}, []))

    def test_time_passing_makes_pending_work_eligible(self):
        notes, rems = self.fixture()
        run(notes, rems)
        later = NOW + timedelta(hours=1)
        writes, bodies, complete = run(notes, rems, later)
        self.assertEqual([w["id"] for w in writes], ["b"])     # quiet period over
        self.assertEqual(list(bodies["b"]), ["r6"])
        self.assertEqual(complete, ["r7"])                     # grace period over, no line
        self.assertEqual(run(notes, rems, later), ([], {}, []))

    def test_open_reminder_wins_over_completed_one_with_same_title(self):
        notes = [note("a", "Pay rent @remind")]
        rems = [rem("old", "Pay rent", completed=True), rem("new", "Pay rent")]
        _, bodies, complete = run(notes, rems)
        self.assertEqual(list(bodies["a"]), ["new"])
        self.assertEqual(complete, [])
        self.assertNotIn("✅", notes[0]["body"])

    def test_marker_goes_to_the_end_with_two_empty_lines_above(self):
        head = '<div><b><span style="font-size: 24px">T</span></b><br></div>\n<ul class="Apple-dash-list">\n<li>a @remind</li>\n</ul>'
        tail = "\n<div><br></div>\n<div><br></div>\n<div>⟦todo⟧<br></div>"
        messy = (head + "\n<div><br></div>\n<div>⟦todo⟧<br></div>\n<div>below</div>\n<div><br><br></div>"
                 "\n<div><font face=\"Courier\"><tt>&nbsp;<br></tt></font></div>\n<div><br></div>\n")
        self.assertEqual(nrs.place_marker(messy), head + "\n<div><br></div>\n<div>below</div>" + tail)
        self.assertEqual(nrs.place_marker(head + "<div>⟦todo⟧<br></div>"), head + tail)
        self.assertEqual(nrs.place_marker(head + tail), head + tail)
        inline = head + "<div>notes ⟦todo⟧</div>\n<div><br></div>"
        self.assertEqual(nrs.place_marker(inline), inline)

    def test_layout_alone_is_not_rewritten(self):
        notes = [note("a", "Task @remind ⟦de00000a⟧", "", "")]
        self.assertEqual(run(notes, [rem("r", "Task", "de00000a")]), ([], {}, []))

    def test_duplicate_id_is_stripped_when_notes_split_it_into_font_runs(self):
        tok = '<font face="AppleSymbols">⟦</font>de00000c<font face="AppleSymbols">⟧</font><br>'
        notes = [note("a", "Copied @remind " + tok, "Copied again @remind " + tok)]
        rems = [rem("r", "Copied", "de00000c")]
        writes, _, _ = run(notes, rems)
        self.assertEqual(len(writes), 1)
        self.assertEqual(nrs.text_of(notes[0]["body"]).count("⟦de00000c⟧"), 1)
        self.assertIn("<div>Copied again @remind<br></div>", notes[0]["body"])

    def test_trailing_breaks_in_list_items_are_dropped(self):
        f = '<font face="AppleSymbols">'
        body = ('<ul>\n<li>a @remind ' + f + '⟦</font>de00000a' + f + '⟧</font><br></li>\n'
                '<li>soft<br>break<span><br></span><br></li>\n<li><br></li>\n</ul>\n<div>para<br></div>')
        self.assertEqual(nrs.trim_items(body),
                         '<ul>\n<li>a @remind ' + f + '⟦</font>de00000a' + f + '⟧</font></li>\n'
                         '<li>soft<br>break<span></span></li>\n<li><br></li>\n</ul>\n<div>para<br></div>')

    def test_bracket_font_runs_are_unwrapped(self):
        body = ('<li>a @remind <font face="AppleSymbols"><span style="font-size: 12px">⟦</span></font>de00000a'
                '<font face="AppleSymbols">⟧</font><br></li><div><font face="Courier"><tt>x</tt></font></div>')
        self.assertEqual(nrs.plain_brackets(body),
                         '<li>a @remind ⟦de00000a⟧<br></li><div><font face="Courier"><tt>x</tt></font></div>')

    def test_id_goes_into_the_style_run_of_the_text(self):
        mono = ('<font face="Courier"><tt>- Task @remind</tt></font>'
                '<font face="Courier"><span style="font-size: 13px"><tt><br></tt></span></font>')
        self.assertEqual(nrs.add_token(mono, "de00000a"),
                         '<font face="Courier"><tt>- Task @remind ⟦de00000a⟧</tt></font>'
                         '<font face="Courier"><span style="font-size: 13px"><tt><br></tt></span></font>')
        self.assertEqual(nrs.add_token("Task @remind <br>", "de00000a"), "Task @remind ⟦de00000a⟧ <br>")

    def test_blocked_note_says_why_a_tick_is_pending(self):
        n = note("a", "Task @remind ⟦de00000a⟧")
        n["attachments"] = 1
        writes, _, _, log = nrs.sync([n], [rem("r", "Task", "de00000a", completed=True)], NOW)
        self.assertEqual(writes, [])
        self.assertEqual(log, ["wait: 'a' has an attachment, will ✅ 'Task' later"])

    def test_title_hash_matches_the_shortcut(self):
        self.assertIn("a89eb2cc3c", nrs.title_hashes("Test task"))     # the value the README has you check


if __name__ == "__main__":
    unittest.main()
