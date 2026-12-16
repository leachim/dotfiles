# friend_sync

Two-way sync between your **PRM** folder in Apple Notes (one note per friend) and the **People** list in Apple Reminders. It runs hourly from launchd, needs Python 3.9 or later on macOS, and uses only the standard library.

## Note format

Each note in PRM is one friend, and the note title is their name. The script reads two lines and ignores everything else (`---`, `Birthday:`, your own notes):

```
Katha Pfeiffer nee Hackl
---
Last contacted: 16/12/2026
Frequency: 6 months
Birthday:
---
```

**Last contacted** accepts most ways of writing a date:
- `16/12/2026`, `16.12.26`, `2026-12-16`
- `16 Dec 2026`, `16th of December 2026`, `December 16, 2026`, `16. Dezember 2026`
- `Dec 2026` or `12/2026`, read as the 1st of that month
- `16/12` or `16 Dec`, read as the most recent 16 December

Notes on Last contacted:
- Numeric dates are read day-first.
- An empty line means the friend is due today.
- If a date can't be read (e.g. "around xmas"), you get a notification and that friend's reminder is left untouched until you fix the line or complete the reminder.
- A date in the future is flagged in a notification as a possible typo.

**Frequency** is a number plus a unit, or a word: `6 months`, `6w`, `every 3 weeks`, `every month`, `monthly`, `quarterly`, `3 Monate`. A note with no Frequency line, or an empty one, is not tracked. If the Frequency can't be read (`every so often`), that friend's reminder is left as it is and you get a notification.

## What happens

Each friend has **exactly one** reminder in People, titled **"Get in touch with \<first name\>"** (first word of the note title; the full name when two tracked friends share a first name), and due at Last contacted + Frequency, at 9:00.

| You do | Result |
|---|---|
| Add a Frequency line to a note | Their reminder is created (or, if you already have one with that exact title, it's linked instead) |
| Complete the reminder (any device) | Last contacted in the note is set to that day, as DD/MM/YYYY. The same reminder reopens with the next due date. |
| Edit Last contacted or Frequency in the note | The reminder moves to the new due date, even if you had snoozed it |
| Change the due date in Reminders (snooze) | Your date is kept until the note changes |
| Rename the note | The reminder title follows |
| Delete the note, or its Frequency line or value | Their reminder is deleted |

A completion is only written to the note if it's later than the date already there. If you've typed a more recent date by hand, your date stays.

A note in PRM that doesn't contain `⟦people⟧` gets it as its last line. Notes tags can't be read or set by a script, so this marker identifies these notes as people notes. An existing `⟦people⟧` is never moved or changed.

The reminder's notes field ends with a link the script maintains:

```
shortcuts://run-shortcut?name=Open%20PRM%20note&input=text&text=Katha%20Pfeiffer%20nee%20Hackl&id=x-coredata%3A%2F%2F…
```

- **Tapping it opens the note.** It runs the Shortcut "Open PRM note" (see Setup) with the note title. When you rename a note, the next run updates the link. If two notes in PRM have the same title, the link opens the first.
- **The `id` part ties the reminder to its note.** The Shortcut ignores it. It holds Notes' internal ID of the note, which stays the same when you rename it. Don't edit the link.
- **Without a link** (`link_shortcut=None`), the line is `internal-sync:x-coredata://…` instead.

Anything else you write in the reminder's notes is kept. Other reminders in People are never touched.

## Setup

The script runs from this repo with `/usr/bin/python3`; nothing is copied elsewhere. The People list in Reminders must exist: the script never creates it.

1. **Dry run** (shows what it would do, changes nothing):
   ```
   /usr/bin/python3 ~/.dotfiles/automations/personal-relationship-management/friend_sync.py --dry-run
   ```
   Allow the terminal to control Notes and Reminders if asked.
2. **Real run:** the same command without `--dry-run`.
   - **Create the Shortcut the link runs**, in the Shortcuts app. It syncs to your iPhone through iCloud:
     - Name it exactly `Open PRM note`.
     - Action *Find Notes*: filter *Folder is PRM* and *Name is Shortcut Input*, limit 1.
     - Action *Open Note*, with the found notes.
   - Shortcuts briefly appears before the note opens.
   - To leave the link out, set `link_shortcut=None` in `Config`.
   The dry run lists notes that would get `⟦people⟧` (`adding ⟦people⟧`).
3. **Run it hourly in the background**, at three minutes to the hour. `automations/install.sh` (run by `script/install` on a Mac) loads every automation, this one included. To load only this one, run
   ```
   ~/.dotfiles/automations/personal-relationship-management/install.sh
   ```
   That writes and loads `~/Library/LaunchAgents/local.personal-relationship-management.plist`. If the log shows `-1743` or "Not authorized to send Apple events", turn on Notes and Reminders for python3 in System Settings › Privacy & Security › Automation.

```
cat ~/Library/Logs/personal-relationship-management.log                         # what it did
launchctl kickstart -k gui/$(id -u)/local.personal-relationship-management       # run now
launchctl bootout gui/$(id -u)/local.personal-relationship-management            # stop it
```

Other options: `--notes-folder`, `--list`, `--title "Call {first}"` (`{name}` = full note title), `--log-history` (also append a dated line to the note on each completion). From Python: `friend_sync.sync(friend_sync.Config(...), dry_run=True)`.

## Safety

- **When the script can't be sure what a note says, it leaves that friend's reminder as it is.** This covers a locked note, a Frequency or Last contacted it can't read, and a note edited in the last 10 minutes.
- **A note is only written when it must change:** a completion to record, or a missing `⟦people⟧`. Only that part changes. The new date goes where the old one was and keeps its formatting; the label and the rest of the note stay as they were. Before writing, the same clean-up as in notes-reminders-sync undoes what Notes would otherwise change in the formatting: the font runs around `⟦⟧` (written back, they'd get a fixed font and size) and a trailing break in list items.
- **Before writing, it checks the note.** It refuses if the note changed since it was read, is locked, has an attachment or a table (writing would drop them), or if the Last contacted label has formatting inside it. A completion that can't be written leaves the reminder completed; the write is retried every run.
- **It deletes at most 3 reminders, or half of them, in one run.** An empty PRM folder deletes nothing. If you really removed many friends at once, check with `--dry-run`, then run once with `--force`.
- **It never creates the People list or the PRM folder.** If either is missing, the run is skipped.
- **Problems that need you are shown as a macOS notification once, when they first appear, and logged.** A failing run is logged every hour; it is notified again only when the error changes. `--dry-run` lists every current problem.
- **A reminder update that fails is retried on the next run.**

## Tests

`/usr/bin/python3 -m unittest test_friend_sync.py`, run in this folder, tests the date and frequency parsers and the sync logic against a fake Notes/Reminders backend. It works on any OS.

## Caveats

- **The sync only runs while the Mac is on, awake and logged in.** A reminder you complete on your iPhone reopens, with the note updated, on the next run after iCloud syncs.
- **Writes go through AppleScript, which sets the whole note body.** Checklists in a note that gets written turn into plain bullets.
- Due dates are remembered in `~/Library/Application Support/friend-sync/state.json`, along with the problems already notified. Deleting that file is safe: on the next run the notes win, and current problems are notified again.
