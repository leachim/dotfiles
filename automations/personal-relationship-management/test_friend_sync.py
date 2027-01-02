"""Tests for friend_sync with a fake Notes/Reminders backend. Runs anywhere:
    python3 -m unittest test_friend_sync.py
"""

import re
import tempfile
import unittest
from datetime import date, datetime, timezone
from pathlib import Path
from unittest import mock

import friend_sync as fs
import notes_markdown as nm


class FakeBackend:
    def __init__(self):
        self.notes = {}       # id -> {"name", "body"}
        self.reminders = {}   # id -> {"name", "body", "completed", "due", "completedAt"}
        self.notifications = []
        self.fail_notes = {}  # note id -> error returned when writing it
        self.problems = []    # what recover() reports
        self.list_count = 1
        self._n = 0

    def add_note(self, nid, name, *lines):
        # The HTML Notes produces: one <div> per line, ending in <br>, lines separated by "\n".
        self.notes[nid] = {"name": name, "body": "\n".join(
            [f"<div><h1>{name}</h1></div>"] + [f"<div>{l}<br></div>" if l else "<div><br></div>" for l in lines])}

    @staticmethod
    def _plain(html):
        return re.sub(r"<[^>]+>", "", html.replace("\n", "").replace("</div>", "\n")).replace("&nbsp;", " ")

    @staticmethod
    def _iso(d):
        return datetime(d[0], d[1], d[2], d[3], tzinfo=timezone.utc).isoformat()

    def read(self, cfg):
        return {"folderCount": 1,
                "notes": [{"id": k, "name": v["name"], "locked": v.get("locked", False),
                           "modified": v.get("modified", "2026-01-01T00:00:00Z"),
                           "text": None if v.get("locked") else self._plain(v["body"])}
                          for k, v in self.notes.items()],
                "listCount": self.list_count,
                "reminders": [{"id": k, **v} for k, v in self.reminders.items()]
                if self.list_count else []}

    def notify(self, message):
        self.notifications.append(message)

    def recover(self, cfg):
        return self.problems

    def write_notes(self, cfg, actions):
        out = []
        for a in actions:
            n = self.notes[a["noteId"]]
            if a["noteId"] in self.fail_notes:
                out.append({"ok": False, "error": self.fail_notes[a["noteId"]]})
                continue
            old, _ = nm.settle(nm.read(n["body"], self._plain(n["body"]).split("\n", 1)[1], "")[1])
            n["body"] = "\n".join([n["body"].split("\n")[0]] + [f"<div>{nm.txt(l)}<br></div>" for l in fs.edit_lines(old, a)])
            out.append({"ok": True})
        return out

    def apply(self, cfg, actions):
        out = []
        for a in actions:
            op = a["op"]
            if op == "create_reminder":
                self._n += 1
                self.reminders[f"r{self._n}"] = {"name": a["name"], "body": a["body"], "completed": False,
                                                 "due": self._iso(a["due"]), "completedAt": None}
            elif op == "set_due":
                self.reminders[a["id"]]["due"] = self._iso(a["due"])
            elif op == "rename":
                self.reminders[a["id"]]["name"] = a["name"]
            elif op == "reopen":
                self.reminders[a["id"]].update(completed=False, completedAt=None, due=self._iso(a["due"]))
            elif op == "set_body":
                assert self.reminders[a["id"]]["body"] == a["expected"]
                self.reminders[a["id"]]["body"] = a["body"]
            elif op == "delete_reminder":
                del self.reminders[a["id"]]
            out.append({"ok": True})
        return out

    def open_for(self, first):
        return [r for r in self.reminders.values()
                if r["name"] == f"Get in touch with {first}" and not r["completed"]]

    def complete(self, first, iso):
        (r,) = self.open_for(first)
        r.update(completed=True, completedAt=iso)


class ParseTest(unittest.TestCase):
    T = date(2026, 12, 16)

    def check(self, text, expected):
        self.assertEqual(fs.parse_date(text, self.T), expected, text)

    def test_dates(self):
        d = date(2026, 12, 16)
        for t in ["16/12/2026", "16.12.2026", "16-12-2026", "16.12.26", "16 12 2026", "2026-12-16",
                  "2026-12-16T09:30", "20261216", "16 Dec 2026", "16 december 2026", "16th of December 2026",
                  "December 16, 2026", "Dec 16th 2026", "16. Dezember 2026", "16 dez 26", "Wed 16 Dec 2026",
                  "12/16/2026", "<b>16/12/2026</b>", "  16/12/2026  "]:
            self.check(t, d)
        self.check("3/2/2026", date(2026, 2, 3))            # day-first by default
        self.check("1 März 2026", date(2026, 3, 1))
        self.check("Dec 2026", date(2026, 12, 1))
        self.check("12/2026", date(2026, 12, 1))
        self.check("16 Dec", date(2026, 12, 16))             # most recent, not future
        self.check("20 Dec", date(2025, 12, 20))
        self.check("16/12", date(2026, 12, 16))
        self.check("16.12.", date(2026, 12, 16))
        self.check("12/26", date(2026, 12, 1))
        for t in ["", "soon", "31/02/2026", "last summer", "16"]:
            self.check(t, None)

    def test_other_parsing(self):
        self.assertEqual(fs.parse_freq("Frequency: 6 months").__dict__, {"n": 6, "unit": "m"})
        self.assertEqual(fs.parse_freq("contact frequency: every 2 weeks").__dict__, {"n": 2, "unit": "w"})
        self.assertIsNone(fs.parse_freq("Frequency: 3 hours"))
        for text, expected in [("6m", (6, "m")), ("6w", (6, "w")), ("every month", (1, "m")),
                               ("monthly", (1, "m")), ("Quarterly", (3, "m")), ("3 Monate", (3, "m")),
                               ("2 Wochen", (2, "w")), ("1 year", (1, "y")), ("10 days", (10, "d")),
                               ("6 months, roughly", (6, "m"))]:
            self.assertEqual(fs.parse_freq_value(text).__dict__, {"n": expected[0], "unit": expected[1]}, text)
        for text in ["often", "3 hours", "1.5 months", "0 weeks", "6"]:
            self.assertIsNone(fs.parse_freq_value(text), text)
        self.assertEqual(fs.parse_freq_line("Frequency:  \nx"), (None, None))
        self.assertEqual(fs.parse_freq_line("Frequency: often")[1], "often")
        self.assertEqual(fs.add_interval(date(2026, 1, 31), fs.Freq(1, "m")), date(2026, 2, 28))
        self.assertEqual(fs.parse_last("Last contacted: 16 Dec 2026", self.T), (date(2026, 12, 16), "16 Dec 2026"))
        self.assertEqual(fs.parse_last("Last contacted:\nFrequency: 6 months", self.T), (None, None))
        self.assertEqual(fs.parse_last("Last contacted: soon", self.T), (None, "soon"))

    def edited(self, *lines, add=(), append=True):
        """The runs of each line after recording a completion; a line is a text or a list of (text, format)."""
        ls = [{"kind": "p", "depth": 0, "mark": "", "runs": [(t, frozenset(f), None) for t, f in ([(l, "")] if isinstance(l, str) else l)]}
              for l in lines]
        return [[(t, "".join(sorted(f))) for t, f, _ in l["runs"]]
                for l in fs.edit_lines(ls, {"date": "10/12/2026", "append": append, "add": list(add)})]

    def test_set_last_contacted(self):
        plain = [("Last contacted: 10/12/2026", "")]
        for before in ("Last contacted: 1/12/2026", "Last contacted:", "Last contacted: ", "Last contacted: around xmas",
                       "Last contacted:1 Dec", [("Last contacted:1 ", ""), ("Dec", "i"), (" 2026", "")]):
            self.assertEqual(self.edited(before, "Frequency: 6 months"), [plain, [("Frequency: 6 months", "")]], before)
        # The date keeps its own formatting, and so does the label.
        self.assertEqual(self.edited([("Last\u00a0contacted: ", ""), ("16 Dec 2026", "b")]),
                         [[("Last\u00a0contacted: ", ""), ("10/12/2026", "b")]])
        self.assertEqual(self.edited([("Last contacted", "b"), (": 1 Dec", "")]), [[("Last contacted", "b"), (": 10/12/2026", "")]])
        # Only a label that starts a line counts, as in the plain text.
        self.assertEqual(self.edited("Note: last contacted: at the wedding", "Last contacted: 1 Dec"),
                         [[("Note: last contacted: at the wedding", "")], plain])
        self.assertEqual(self.edited("x", add=[fs.MARKER]), [[("x", "")], plain, [(fs.MARKER, "")]])
        with self.assertRaises(ValueError):
            self.edited("x", append=False)

    def test_other_lines_are_not_touched(self):
        ls = [{"kind": "li", "depth": 0, "mark": "✓", "runs": [("tea", frozenset(), None)]},
              {"kind": "table", "depth": 0, "mark": "", "runs": [], "rows": [[[]]]}]
        self.assertEqual(fs.edit_lines(ls, {"add": [fs.MARKER]})[:2], ls)


class WriteTest(unittest.TestCase):
    """AppleBackend's note writing, with Notes and the Shortcut replaced."""
    HTML = "<h1>Anna</h1>\n<ul>\n<li>tea</li>\n<li>cake</li>\n</ul>\n<div>Last contacted: 1/12/2026</div>\n<div>Frequency: 2 weeks</div>"
    BODY = "\t✓\ttea\n\t◦\tcake\nLast contacted: 1/12/2026\nFrequency: 2 weeks"
    ACTION = {"noteId": "n1", "expected": "m1", "date": "10/12/2026", "append": False, "add": [fs.MARKER]}

    def write(self, status="ok", installed=True, **note):
        b, written = fs.AppleBackend(), []
        b._jxa = lambda script, arg: {"id": "n1", "name": "Anna", "protected": False, "modified": "m1",
                                      "body": self.HTML, "attachments": 0, **note}
        with mock.patch.object(fs.nrs.ns, "installed", lambda: installed), \
                mock.patch.object(fs.nrs.ns, "read_note", lambda title: (self.BODY, "")), \
                mock.patch.object(fs.nrs, "write_note", lambda w: written.append(w) or status), \
                mock.patch.object(fs.nrs, "SUPPORT_DIR", ""), mock.patch.object(fs.nrs, "notify", None):
            return b.write_notes(fs.Config(), [self.ACTION])[0], written

    def test_ticks_are_kept(self):
        res, (w,) = self.write()
        self.assertEqual(res, {"ok": True})
        self.assertEqual(w["blocks"], ["- [x] tea  \n- [ ] cake  ",
                                       "Last contacted\\: 10\\/12\\/2026  \nFrequency\\: 2 weeks  \n⟦people⟧  "])
        self.assertEqual(w["old_blocks"][0], w["blocks"][0])

    def test_what_blocks_a_write(self):
        for kw, why in (({"modified": "m2"}, "changed"), ({"protected": True}, "locked"), ({"attachments": 1}, "attachment"),
                        ({"installed": False}, "missing"), ({"body": self.HTML + "\n<ul>\n<li>x</li>\n</ul>"}, "can't be converted")):
            with self.subTest(why):
                res, written = self.write(**kw)
                self.assertIn(why, res["error"])
                self.assertEqual(written, [])
        self.assertEqual(self.write(status="restored, not updated: x")[0], {"ok": False, "error": "restored, not updated: x"})


class SyncTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.cfg = fs.Config(state_path=Path(self.tmp.name) / "state.json")
        self.b = FakeBackend()
        self.today = date(2026, 12, 16)

    def tearDown(self):
        self.tmp.cleanup()

    def run_sync(self, **kw):
        return fs.sync(self.cfg, backend=self.b, log=lambda s: None, today=self.today, **kw)

    def due(self, first):
        (r,) = self.b.open_for(first)
        return r["due"][:10]

    def test_defaults(self):
        self.assertEqual(fs.Config().notes_folder, "PRM")
        self.assertEqual(fs.Config().reminders_list, "People")

    def test_full_cycle(self):
        b = self.b
        b.add_note("n1", "Anna Meier", "---", "Last contacted: 1 Dec 2026", "Frequency: 2 weeks", "Birthday:", "---")
        b.add_note("n2", "Ben Huber", "---", "Last contacted: ", "Frequency: 1 month", "Birthday:", "---")
        b.add_note("n3", "Cleo", "just notes")

        self.run_sync()
        self.assertEqual(self.due("Anna"), "2026-12-15")
        self.assertEqual(self.due("Ben"), "2026-12-16")
        self.assertEqual(b.open_for("Cleo"), [])

        before = {k: dict(v) for k, v in b.reminders.items()}
        self.assertEqual(self.run_sync(), [])                 # idempotent
        self.assertEqual(b.reminders, before)

        b.complete("Anna", "2026-12-15T18:00:00+00:00")       # completion -> note, DD/MM/YYYY
        self.run_sync()
        self.assertIn("Last contacted: 15/12/2026<br></div>", b.notes["n1"]["body"])
        self.assertEqual(self.due("Anna"), "2026-12-29")
        self.assertEqual(self.run_sync(), [])

        (ben,) = b.open_for("Ben")                            # snooze in Reminders -> kept
        ben["due"] = "2026-12-30T09:00:00+00:00"
        self.run_sync()
        self.assertEqual(self.due("Ben"), "2026-12-30")

        b.notes["n2"]["body"] = b.notes["n2"]["body"].replace("Last contacted: ", "Last contacted: 10.12.26")
        self.run_sync()                                       # manual edit, any format -> note wins
        self.assertEqual(self.due("Ben"), "2027-01-10")

        b.notes["n2"]["name"] = "Benjamin Huber"              # rename -> reminder title follows
        self.run_sync()
        self.assertEqual(len(b.open_for("Benjamin")), 1)

        b.notes["n1"]["body"] = b.notes["n1"]["body"].replace("Frequency: 2 weeks", "")
        self.run_sync()                                       # no Frequency -> reminder removed
        self.assertEqual(b.open_for("Anna"), [])
        self.assertEqual(len(b.reminders), 1)                 # only Benjamin's

    def test_always_one_reminder_per_person(self):
        b = self.b
        b.add_note("n1", "Anna", "Last contacted: 01/12/2026", "Frequency: 2 weeks")
        self.run_sync()
        (rid,) = b.reminders
        for day in ("16", "17", "18"):                        # several completions
            b.complete("Anna", f"2026-12-{day}T10:00:00+00:00")
            self.run_sync()
            self.assertEqual(list(b.reminders), [rid])        # same reminder, reopened
        self.assertEqual(self.due("Anna"), "2027-01-01")
        self.assertIn("Last contacted: 18/12/2026", b.notes["n1"]["body"])
        # A stray duplicate (e.g. from a copy) is removed.
        b.reminders["dup"] = dict(b.reminders[rid])
        self.run_sync()
        self.assertEqual(list(b.reminders), [rid])

    def test_links_existing_reminder_with_same_title(self):
        b = self.b
        b.reminders["mine"] = {"name": "Get in touch with Anna", "body": "", "completed": False,
                               "due": "2026-12-20T09:00:00+00:00", "completedAt": None}
        b.reminders["other"] = {"name": "Buy milk", "body": "", "completed": False, "due": None, "completedAt": None}
        b.add_note("n1", "Anna", "Last contacted: 01/12/2026", "Frequency: 2 weeks")
        self.run_sync()
        self.assertEqual(sorted(b.reminders), ["mine", "other"])
        self.assertEqual(self.due("Anna"), "2026-12-15")
        self.assertEqual(b.reminders["other"]["body"], "")    # untouched
        self.assertTrue(b.reminders["mine"]["body"].endswith("&id=n1"))

    def test_edit_last_contacted_updates_reminder(self):
        b = self.b
        b.add_note("n1", "Anna", "Last contacted: 01/12/2026", "Frequency: 2 weeks")
        self.run_sync()
        (r,) = b.open_for("Anna")
        r["due"] = "2026-12-31T09:00:00+00:00"                # snoozed in Reminders
        self.run_sync()
        b.notes["n1"]["body"] = b.notes["n1"]["body"].replace("01/12/2026", "Dec 10")
        self.run_sync()                                       # note edit overrides the snooze
        self.assertEqual(self.due("Anna"), "2026-12-24")

    def test_your_note_format(self):
        b = self.b
        b.add_note("n1", "Katha Pfeiffer nee Hackl", "---", "Last contacted:", "Frequency: 6 months",
                   "Birthday:", "---")
        self.run_sync()
        self.assertEqual(self.due("Katha"), "2026-12-16")
        b.complete("Katha", "2026-12-16T10:00:00+00:00")
        self.run_sync()
        self.assertIn("<div>Last contacted: 16/12/2026<br></div>\n<div>Frequency: 6 months<br></div>",
                      b.notes["n1"]["body"])
        self.assertEqual(self.due("Katha"), "2027-06-16")

    def test_unreadable_date_leaves_reminder_alone(self):
        b = self.b
        b.add_note("n1", "Anna", "Last contacted: 01/12/2026", "Frequency: 2 weeks")
        self.run_sync()
        b.notes["n1"]["body"] = b.notes["n1"]["body"].replace("01/12/2026", "around xmas")
        lines = self.run_sync()
        self.assertTrue(any("can't read" in l for l in lines))
        self.assertEqual(self.due("Anna"), "2026-12-15")      # not deleted, not moved
        b.complete("Anna", "2026-12-16T10:00:00+00:00")       # completing fixes the line
        self.run_sync()
        self.assertIn("Last contacted: 16/12/2026<br></div>", b.notes["n1"]["body"])
        self.assertEqual(self.due("Anna"), "2026-12-30")

    def test_completion_older_than_manual_edit_is_ignored(self):
        b = self.b
        b.add_note("n1", "Anna", "Last contacted: 01/12/2026", "Frequency: 2 weeks")
        self.run_sync()
        b.notes["n1"]["body"] = b.notes["n1"]["body"].replace("01/12/2026", "14 Dec 2026")
        b.complete("Anna", "2026-12-10T12:00:00+00:00")
        self.run_sync()
        self.assertIn("Last contacted: 14 Dec 2026", b.notes["n1"]["body"])
        self.assertEqual(self.due("Anna"), "2026-12-28")

    def test_dry_run_changes_nothing(self):
        self.b.add_note("n1", "Anna", "Frequency: 2 weeks")
        lines = self.run_sync(dry_run=True)
        self.assertTrue(any("creating reminder" in l for l in lines))
        self.assertEqual(self.b.reminders, {})
        self.assertFalse(self.cfg.state_path.exists())

    def test_locked_or_unreadable_note_keeps_reminder(self):
        b = self.b
        b.add_note("n1", "Anna", "Last contacted: 01/12/2026", "Frequency: 2 weeks")
        b.add_note("n2", "Ben", "Last contacted: 01/12/2026", "Frequency: 2 weeks")
        self.run_sync()
        b.notes["n1"]["locked"] = True
        b.notes["n2"]["body"] = b.notes["n2"]["body"].replace("2 weeks", "every so often")
        self.run_sync()
        self.assertEqual(self.due("Anna"), "2026-12-15")      # neither deleted nor moved
        self.assertEqual(self.due("Ben"), "2026-12-15")
        self.assertEqual(len(b.notifications), 2)
        self.run_sync()
        self.assertEqual(len(b.notifications), 4)             # each problem is notified every run

    def test_empty_frequency_stops_tracking(self):
        b = self.b
        b.add_note("n1", "Anna", "Last contacted: 01/12/2026", "Frequency: 2 weeks")
        b.add_note("n2", "Ben", "Frequency: 1 month")
        self.run_sync()
        b.notes["n1"]["body"] = b.notes["n1"]["body"].replace("2 weeks", "")
        self.run_sync()
        self.assertEqual(b.open_for("Anna"), [])

    def test_recently_edited_note_waits(self):
        b = self.b
        b.add_note("n1", "Anna", "Last contacted: 01/12/2026", "Frequency: 2 weeks")
        self.run_sync()
        b.complete("Anna", "2026-12-16T10:00:00+00:00")
        b.notes["n1"]["modified"] = "2026-12-16T11:55:00+00:00"
        now = fs.datetime(2026, 12, 16, 12, 0, tzinfo=timezone.utc)
        self.run_sync(now=now)
        self.assertIn("01/12/2026", b.notes["n1"]["body"])    # not written while being edited
        self.assertEqual(b.open_for("Anna"), [])               # reminder stays completed
        self.run_sync()                                        # later: applied
        self.assertIn("Last contacted: 16/12/2026", b.notes["n1"]["body"])
        self.assertEqual(self.due("Anna"), "2026-12-30")

    def test_note_write_failure_keeps_completion_pending(self):
        b = self.b
        b.add_note("n1", "Anna", "Last contacted: 01/12/2026", "Frequency: 2 weeks")
        self.run_sync()
        b.complete("Anna", "2026-12-16T10:00:00+00:00")
        b.fail_notes["n1"] = "the note has an attachment"
        self.run_sync()
        self.assertEqual(b.open_for("Anna"), [])
        self.assertEqual(len(b.notifications), 1)
        del b.fail_notes["n1"]
        self.run_sync()
        self.assertEqual(self.due("Anna"), "2026-12-30")

    def test_damaged_note_stops_the_sync(self):
        b = self.b
        b.add_note("n1", "Anna", "Last contacted: 01/12/2026", "Frequency: 2 weeks")
        self.run_sync()
        b.notes["n1"]["body"] = "<div><h1>Anna</h1></div>"      # emptied by a write that failed
        b.problems = ["'Anna' needs a look"]
        self.run_sync()
        self.run_sync()
        self.assertEqual(len(b.open_for("Anna")), 1)           # not taken for untracked
        self.assertEqual(b.notifications, ["'Anna' needs a look"] * 2)

    def test_failed_reminder_update_is_retried(self):
        b = self.b
        b.add_note("n1", "Anna", "Last contacted: 01/12/2026", "Frequency: 2 weeks")
        self.run_sync()
        real_apply = b.apply
        b.apply = lambda cfg, actions: [{"ok": False, "error": "busy"} for _ in actions]
        b.notes["n1"]["body"] = b.notes["n1"]["body"].replace("01/12/2026", "05/12/2026")
        self.run_sync()
        b.apply = real_apply
        self.run_sync()
        self.assertEqual(self.due("Anna"), "2026-12-19")       # not mistaken for a snooze

    def test_mass_delete_needs_force(self):
        b = self.b
        for i in range(5):
            b.add_note(f"n{i}", f"P{i}", "Frequency: 2 weeks")
        self.run_sync()
        for i in range(4):
            del b.notes[f"n{i}"]
        self.run_sync()
        self.assertEqual(len(b.reminders), 5)
        self.assertEqual(len(b.notifications), 1)
        self.run_sync(force=True)
        self.assertEqual(len(b.reminders), 1)

    def test_empty_folder_deletes_nothing(self):
        b = self.b
        b.add_note("n1", "Anna", "Frequency: 2 weeks")
        self.run_sync()
        b.notes.clear()
        self.run_sync()
        self.assertEqual(len(b.reminders), 1)

    def test_missing_list_is_not_created(self):
        self.b.add_note("n1", "Anna", "Frequency: 2 weeks")
        self.b.list_count = 0
        self.run_sync()
        self.assertEqual(self.b.reminders, {})
        self.assertEqual(len(self.b.notifications), 1)

    def test_shared_first_name_uses_full_name(self):
        b = self.b
        b.add_note("n1", "Anna Meier", "Frequency: 2 weeks")
        b.add_note("n2", "Anna Huber", "Frequency: 2 weeks")
        b.add_note("n3", "Anna Koch", "no frequency")
        self.run_sync()
        names = sorted(r["name"] for r in b.reminders.values())
        self.assertEqual(names, ["Get in touch with Anna Huber", "Get in touch with Anna Meier"])

    def test_error_is_notified_every_run(self):
        def boom(cfg):
            raise RuntimeError("Not authorized to send Apple events")
        self.b.read = boom
        for _ in range(2):
            with self.assertRaises(RuntimeError):
                self.run_sync()
        self.assertEqual(self.b.notifications, ["Sync failed: Not authorized to send Apple events"] * 2)

    def test_marker_added_once(self):
        b = self.b
        b.add_note("n1", "Anna", "Last contacted: 01/12/2026", "Frequency: 2 weeks", "", "")
        b.add_note("n2", "Cleo", "just notes")
        lines = self.run_sync()
        self.assertEqual(sum("adding ⟦people⟧" in l for l in lines), 2)
        self.assertEqual(b.notes["n1"]["body"].split("\n")[-2:],
                         ["<div>Frequency: 2 weeks<br></div>", "<div>⟦people⟧<br></div>"])
        written = {k: v["body"] for k, v in b.notes.items()}
        self.assertEqual(self.run_sync(), [])
        self.assertEqual({k: v["body"] for k, v in b.notes.items()}, written)

    def test_existing_marker_stays_where_it_is(self):
        b = self.b
        b.add_note("n1", "Anna", "⟦people⟧", "Last contacted: 01/12/2026", "Frequency: 2 weeks", "", "notes")
        self.run_sync()
        b.complete("Anna", "2026-12-16T10:00:00+00:00")
        self.run_sync()
        self.assertEqual(b.notes["n1"]["body"].split("\n"),
                         ["<div><h1>Anna</h1></div>", "<div>⟦people⟧<br></div>",
                          "<div>Last contacted: 16/12/2026<br></div>", "<div>Frequency: 2 weeks<br></div>",
                          "<div><br></div>", "<div>notes<br></div>"])

    def test_note_with_marker_is_not_rewritten(self):
        b = self.b
        body = ('<div><h1>Anna</h1></div>\n<div>Frequency: 2 weeks<br></div>\n<ul>\n<li>likes tea<br></li>\n</ul>'
                '\n<div>seen at <font face="AppleSymbols">⟦</font>people<font face="AppleSymbols">⟧</font> '
                'party<br></div>')
        b.notes["n1"] = {"name": "Anna", "body": body}
        self.run_sync()
        self.assertEqual(b.notes["n1"]["body"], body)          # marker inline counts; no clean-up without a change
        self.assertEqual(len(b.open_for("Anna")), 1)

    def test_attachment_blocks_writes_but_not_reminders(self):
        b = self.b
        b.add_note("n1", "Anna", "Frequency: 2 weeks")
        b.fail_notes["n1"] = "the note has an attachment, which writing to it would drop"
        body = b.notes["n1"]["body"]
        self.run_sync()
        self.assertEqual(b.notes["n1"]["body"], body)
        self.assertEqual(len(b.open_for("Anna")), 1)
        self.assertEqual(len(b.notifications), 1)
        self.run_sync()
        self.assertEqual(len(b.notifications), 2)

    LINK = "shortcuts://run-shortcut?name=Open%20PRM%20note&input=text&text="

    def test_reminder_links_to_note(self):
        b = self.b
        b.add_note("n1", "Katha Pfeiffer nee Hackl", "Frequency: 6 months")
        self.run_sync()
        (r,) = b.reminders.values()
        self.assertEqual(r["body"], self.LINK + "Katha%20Pfeiffer%20nee%20Hackl&id=n1")
        r["body"] = "call about the move  \n\n" + r["body"]     # your own text in the reminder
        self.assertEqual(self.run_sync(), [])
        b.notes["n1"]["name"] = "Katha Hackl"                     # rename -> link follows, your text stays
        self.run_sync()
        self.assertEqual(r["body"].splitlines(), ["call about the move  ", "", self.LINK + "Katha%20Hackl&id=n1"])
        self.assertEqual(len(b.reminders), 1)
        self.assertEqual(self.run_sync(), [])
        self.cfg.link_shortcut = None                             # no link: the tag line ties it instead
        self.run_sync()
        self.assertEqual(r["body"].splitlines(), ["call about the move  ", "", "internal-sync:n1"])
        self.cfg.link_shortcut = "Open PRM note"
        self.run_sync()
        self.assertEqual(r["body"].splitlines(), ["call about the move  ", "", self.LINK + "Katha%20Hackl&id=n1"])

    def test_link_encodes_name_and_id(self):
        link = fs.note_link(fs.Config(), "Jörg & Anna/Ben", "x-coredata://AB-1/ICNote/p12")
        self.assertEqual(link, self.LINK + "J%C3%B6rg%20%26%20Anna%2FBen&id=x-coredata%3A%2F%2FAB-1%2FICNote%2Fp12")
        self.assertEqual(fs.reminder_key("notes\n" + link), "x-coredata://AB-1/ICNote/p12")
        self.assertIsNone(fs.reminder_key("shortcuts://run-shortcut?name=Other&input=text&text=x"))

    def test_older_bodies_are_rewritten(self):
        b = self.b
        b.add_note("n1", "Anna", "Frequency: 2 weeks")
        other = "shortcuts://run-shortcut?name=Other&input=text&text=x"
        b.reminders["r"] = {"name": "Get in touch with Anna", "completed": False,
                            "body": "mine\n" + other + "\n" + self.LINK + "Anna\nfriend-sync:n1",
                            "due": "2026-12-16T09:00:00+00:00", "completedAt": None}
        self.run_sync()
        self.assertEqual(list(b.reminders), ["r"])
        self.assertEqual(b.reminders["r"]["body"].splitlines(), ["mine", other, self.LINK + "Anna&id=n1"])


class AwakeTest(unittest.TestCase):
    def test_nothing_is_synced_too_soon_after_waking_except_in_a_dry_run(self):
        for args, awake, runs in (([], False, 0), ([], True, 1), (["--dry-run"], False, 1)):
            with self.subTest(args=args, awake=awake), mock.patch.object(fs.nrs, "awake_long_enough", lambda: awake), \
                    mock.patch.object(fs, "sync") as sync:
                self.assertEqual(fs.main(args), 0)
                self.assertEqual(sync.call_count, runs)


if __name__ == "__main__":
    unittest.main()
