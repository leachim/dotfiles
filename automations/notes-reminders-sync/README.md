# Apple Notes ↔ Reminders sync

Write tasks as lines in Apple Notes; they become reminders in the Reminders list **Todo**. An iPhone Shortcut creates and updates reminders. A Mac script runs hourly, at five minutes to the hour: it writes IDs into the notes, keeps ticked circles (or ✅) and completed reminders the same on both sides, and completes reminders whose lines you deleted.

```
iPhone Shortcut (when Notes is closed)      Mac script (hourly, launchd)
──────────────────────────────────────      ─────────────────────────────────────
new line      → create reminder             stamp ID ⟦de3fa1b2⟧ into the line,
edited line   → update title/date/details     key ⟦de3fa1b2|a89eb2cc3c⟧ into the reminder
re-add #todo tag to marked notes            reminder completed ↔ circle ticked
                                              (✅ on lines that aren't checklists)
                                            line deleted → complete reminder
```

**Files**
- `notes_reminders_sync.py`: the Mac script, run from this folder
- `notes_markdown.py`: converts a note's content to Markdown
- `notes_shortcut.py`: builds and calls the Mac Shortcut **Notes Sync Bridge**, which reads ticks and writes Markdown
- `install.sh`: loads the launchd agent that runs it hourly
- `test_sync.py`: tests that need neither Notes nor Reminders
- The iPhone Shortcut you build by hand (section 3).

---

## 1. How to use it

### Which notes sync: the `⟦todo⟧` marker

- A note syncs if it contains the text **`⟦todo⟧`**, on a line of its own. Tip: set up a text replacement under Settings → General → Keyboard → Text Replacement, e.g. `[[todo` → `⟦todo⟧`.
- Why not the `#todo` tag: AppleScript can't see real Notes tags, so both sides select notes by the plain-text marker.
- **The Shortcut retags on every run:** *Add Tags to Notes* puts `#todo` back on every marked note, so they keep showing under Tags in Notes.
- **The Mac keeps the marker at the bottom.** Whenever it writes to a note, it also moves the `⟦todo⟧` line to the very end, with exactly two empty lines above it and nothing below.
- To **stop syncing** a note, remove `⟦todo⟧`. On the next Mac run, its open reminders are completed. Removing only the `#todo` tag does nothing, because the next Shortcut run adds it back.
- Moving a task line between marked notes keeps its reminder.
- Reminders live in the list **Todo**. Reminders in other lists are never touched. Don't move synced reminders out of Todo, or they'll be recreated.

### Line format

```
- Submit review @Dec 12 bring slides ⟦de3fa1b2⟧
  └── title ──┘ └date┘ └─ details ─┘ └── ID ──┘   (the Mac adds the ID)
Pay rent @remind                                  (no due date; @re works too)
```

- **Dates:** `@Dec 12`, `@DEC 12`, `@December 12`, `@dec. 12th`, `@Dec 12 2027`, `@Dec 12, 2027`, `@Dec 12 27`. A space between month and day is required (`@Dec12` is ignored).
- **No date:** `@remind` or `@re`, in any case.
- **Emails are safe:** the `@` needs a space before it, so `bob@dec.com` is ignored. A month without a day (`@May`) is ignored too, and so is the `⟦todo⟧` marker line.
- **Title** starts at the first letter or digit. Dashes, bullets, checklist boxes and other symbols before it are ignored.
- **Details** are everything after the date. They go into the reminder's notes, above the key.
- **Two-digit numbers right after the date are read as a year:** `@Dec 12 27 chairs` means 2027. Write `@Dec 12 buy 27 chairs` instead.
- **Give every open task its own title.** Until the Mac adds the ID, a reminder is matched by its title's hash, so two new lines with the same title share one reminder. Once a line has its ID, duplicate titles and renames are fine.
- **Don't edit or move the `⟦…⟧` parts** in either app. Keep `⟦todo⟧` on its own line: at the end of a task line it would become that task's details.
- **Done:** tick the circle of a checklist line, or put ✅ in front of any other line, and the Mac completes the reminder. Completing the reminder ticks the circle or adds the ✅. Undoing either one undoes the other. If both sides differ, the one that changed since the last run wins.
- **Done lines:** delete them whenever you like. That changes nothing in Reminders, since the reminder is already completed.

### IDs and keys

- **ID in the note line:** a two-letter month code (`ja fe mr ap my jn jl au se oc no de`, the month the Mac stamped it) plus 6 random hex characters, e.g. `⟦de3fa1b2⟧`.
- **Key in the reminder's notes:** one bracket, `⟦de3fa1b2|a89eb2cc3c⟧`. That's the ID, a `|`, then the first 10 characters of the MD5 hash of the title. Before the Mac has stamped an ID, the key is `⟦|a89eb2cc3c⟧`.
- **How the Shortcut finds the reminder:**
  - A line **with** an ID searches for `⟦de3fa1b2|`.
  - A line **without** an ID searches for `|a89eb2cc3c⟧`. That matches both key forms, so the iPhone still finds the reminder in the window after the Mac has stamped the ID but before the note has synced back.
- **Collisions:** with 10 hash characters and ~200 open tasks, the chance that a new line collides with an existing task is about 1 in 5 billion.

### What a synced note can contain

To write to a note, the Mac clears it below the title and fills it again from Markdown. It then reads the note back, compares it, and restores the old content if anything differs.

- **Kept:** checklists with their ticks, dashed, bulleted and numbered lists, nesting, headings, block quotes, links, bold, italic, strikethrough, highlights, tables, dividers, empty lines.
- **Lost:** underline and text colour. Email addresses become links. Two dividers in a row get an empty line in between. A list item indented without an item one level above it moves left.
- **Tags** move to the end of the note; a tag inside a sentence also stays there as plain text.
- **Tables:** text in a table is never a task.
- **Images, files, scans, drawings:** the Mac skips notes that contain them (no IDs or ticks get written there). The same goes for a list or tag inside a table, and for anything else the converter doesn't recognise.
- **Links to other notes** need a name of their own: press Cmd-K, pick the note, turn off **Use Note Title as Name** and type a name. The Mac skips a note with a link that shows the other note's title, because it can't see where that link goes.
- **Titles:** a synced note needs a title no other note has, or the Mac skips it.
- **Locked notes:** the Mac can't read them, so their lines look deleted and their reminders get completed.

---

## 2. Mac setup

The script runs from this repo (`~/.dotfiles/automations/notes-reminders-sync/`); nothing is copied elsewhere.

1. **Settings** at the top of the script:
   - `REMINDER_LIST` (default `Todo`)
   - `MARKER` (default `⟦todo⟧`)
   - `HASH_LEN` (default `10`; must match step 23 of the Shortcut)
   - `DELETED_FOLDERS`: add your language's name for the Recently Deleted folder if your Mac isn't in English, German, French, Italian or Spanish.

2. **Install the Mac Shortcut** and click **Add Shortcut** when it opens:
   ```
   /usr/bin/python3 ~/.dotfiles/automations/notes-reminders-sync/notes_shortcut.py install
   ```
   Keep its name, `Notes Sync Bridge`. Without it the Mac writes to no note. To install a changed version, delete the old one first.

3. **Dry run** (shows what it would do, changes nothing):
   ```
   /usr/bin/python3 ~/.dotfiles/automations/notes-reminders-sync/notes_reminders_sync.py --dry-run
   ```
   - Allow the terminal to control **Notes** and **Reminders** when asked.
   - Expect one `stamp de… -> '…' in '…'` line per new task. The ID starts with the current month's code.
   - Each note is listed with its number of tasks and `can be written`, or why not.
   - `wait: '…' was edited in the last 10 minutes, will … later`: wait and run it again.
   - `wait: '…' has an attachment` (or `is locked`, `shares its title with other notes`): the Mac won't write to that note until you change that.

4. **Real run.** Back up your task notes first (copy their text somewhere), then run the same command without `--dry-run`. Each task line should now end with an ID like `⟦de3fa1b2⟧`, and the reminder's notes should end with `⟦de3fa1b2|` followed by 10 hash characters and `⟧`.

5. **Run it hourly in the background:** answer `y` to "Notes ↔ Reminders sync" in `script/install`, or run the installer directly:
   ```
   ~/.dotfiles/automations/notes-reminders-sync/install.sh
   ```
   It writes `~/Library/LaunchAgents/local.notes-reminders-sync.plist` and loads it. The script then runs at five minutes to every hour; it does nothing until the Mac has been awake for 30 minutes. Running the installer again changes nothing unless the plist it writes differs from the installed one or the agent isn't loaded.

   On its first background run macOS asks for permission again, this time for **python3**. If the log shows `-1743` or "not authorized", go to System Settings → Privacy & Security → **Automation** and turn on Notes and Reminders under python3. If it shows `gave no answer`, run Notes Sync Bridge once in the Shortcuts app and allow access to Notes. Then run it again with the kickstart command below.

A run that finds nothing to do writes nothing: a second run right after the first changes neither Notes nor Reminders. `test_sync.py` checks this (`/usr/bin/python3 test_sync.py` in this folder).

**Useful commands**

```
cat ~/Library/Logs/notes-reminders-sync.log                                # see what it did
launchctl kickstart -k gui/$(id -u)/local.notes-reminders-sync             # run now
launchctl bootout gui/$(id -u)/local.notes-reminders-sync                  # stop it (until the next login or install.sh)
/usr/bin/python3 ~/.dotfiles/automations/notes-reminders-sync/notes_reminders_sync.py --print-regex   # regex for the Shortcut
```

**Safety behaviour**
- Nothing runs until the Mac has been fully awake for 30 minutes (`AWAKE_MINUTES`), so that iCloud can deliver edits from other devices first. Background wakes during sleep don't count. The log says when a run is skipped; `--dry-run` always runs.
- Notes edited in the last 10 minutes aren't written to (`QUIET_MINUTES`).
- Reminders created in the last 15 minutes aren't cleaned up (`GRACE_MINUTES`).
- A note is re-checked just before it's written, and skipped if it changed in the meantime.
- Content being written is saved in `~/Library/Application Support/notes-reminders-sync/pending/` until the note has been compared. After a crash, the next run finishes the job. If a note can't be put right, a notification names the file, and nothing syncs until the note is fixed and the file deleted.
- Before the Mac clears a note, it saves the note's text, Markdown and HTML in `~/Library/Application Support/notes-reminders-sync/versions/`, one file per write, and keeps it for 30 days (`KEEP_DAYS`). If that fails, the note isn't touched. To restore a note, copy the text from the file's `BODY` part.
- Notes can't replace a note's content in one step: the Mac clears it, then fills it. Don't edit a synced note while that runs, at about five minutes to the hour.
- `state.json` in the same folder remembers which tasks were done at the last run.
- Every run shows a notification for each note that can't be written because it is locked, it has an attachment (tables don't count) or no title line, its title isn't unique, its content can't be converted (e.g. a list or tag inside a table, a tag in the title, a tag without its name such as `#…`, a link that shows another note's title, a line break made with Shift-Return), or Shortcuts can't read it, and when Notes Sync Bridge is missing. A note edited in the last 10 minutes isn't reported. A run that fails is notified too.
- If no marked notes are found, or the Todo list is missing, the run is skipped with a notification.
- The script refuses to complete more than half of your open synced reminders in one run (it shows a notification instead).
- It only completes or reopens reminders, never deletes them, so a mistake can be undone.

---

## 3. iPhone Shortcut ("Notes → Reminders")

### Variables

| Variable | Holds | Example | Set in step |
|---|---|---|---|
| `Regex` | the line pattern | (below) | 1 |
| `Done` | ✅ or empty | `✅` | 10 |
| `Title` | task title | `Test task` | 12 |
| `DateText` | date text or empty | `Dec 12` | 14 |
| `Details` | text after the date | `some details` | 16 |
| `Token` | the line's ID in brackets, or empty | `⟦de3fa1b2⟧` | 18 |
| `Due` | parsed date, or nothing | 12 Dec 2026 | 20 (reset), 47 |
| `Hash` | first 10 hex of MD5(Title) | `a89eb2cc3c` | 24 |
| `SearchKey` | text to search the reminder's notes for | see below step 35 | 27 / 32 |
| `NewKey` | key a new reminder gets | see below step 35 | 29 / 34 |
| `Found` | the matching reminder, or nothing | | 38 / 41 |
| `FoundNotes` | that reminder's notes, or empty | | 43c / 43f |
| `Keys` | the key extracted from FoundNotes | | 51 |
| `Content` | the reminder's notes to write: details + key (just the key if there are no details) | | 52d / 52g, 84d / 84g |
| `OldTitle` | the reminder's current title | | 55 |
| `OldDue` | the reminder's current date, or nothing | | 57 |
| `OldDate`, `NewDate` | dates as `yyyy-MM-dd` (or empty) for the comparison | `2026-12-12` | 60 / 63, 67 / 70 |
| `Old`, `New` | title + date + notes, before and after | | 73, 75 |

### The regex (step 1)

```
(?im)^(?:\[[xX]\]|[^\w✅\n\r\u2028\u2029])*(✅?)(?:\[[xX]\]|[^\w✅\n\r\u2028\u2029])*(\w.*?)[ \t\u00a0]+@(?=(?:jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|june?|july?|aug(?:ust)?|sep(?:t(?:ember)?)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)\.?[ \t\u00a0]+\d{1,2}(?:st|nd|rd|th)?(?:,?[ \t\u00a0]+(?:\d{4}|\d{2}))?\b|re(?:mind)?\b)((?:(?:jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|june?|july?|aug(?:ust)?|sep(?:t(?:ember)?)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)\.?[ \t\u00a0]+\d{1,2}(?:st|nd|rd|th)?(?:,?[ \t\u00a0]+(?:\d{4}|\d{2}))?\b)?)(?:re(?:mind)?\b)?[ \t\u00a0]*(.*?)[ \t\u00a0]*((?:⟦(?:ja|fe|mr|ap|my|jn|jl|au|se|oc|no|de)[0-9a-f]{6}⟧)?)[ \t\u00a0]*$
```

The Mac uses the same pattern (`--print-regex`). Whenever you change it, update both sides.

### The flow

Build it in this order. `[Name]` means insert that variable (blue token); plain text means type it. Where a table says **bar**, type the vertical bar character (iPhone keyboard: **123** → **#+=**, middle row). Tables can't show that character.

**Setup**

| # | Action | Settings |
|---|---|---|
| 1 | Text | the regex above |
| 2 | Set Variable | `Regex` |
| 3 | Find Notes | *Body* contains `⟦todo⟧`. Optional speed-up: and *Last Modified Date* is in the last `1` day |
| 4 | Add Tags to Notes | Notes = result of 3, Tag = `todo` (pick it; Shortcuts can't use a variable here) |
| 5 | Repeat with Each | item in the Notes from 3 (outer loop) |
| 6 | Get Details of Notes | *Body* of `[Repeat Item]` |
| 7 | Match Text | `[Regex]` in Body, Case Sensitive off |
| 8 | Repeat with Each | item in Matches (inner loop; its item is **Repeat Item 2**) |

Everything from 9 to 92 goes inside the inner loop.

**Read the line.** For every Get Group action, tap its input and pick **Repeat Item 2** explicitly.

| # | Action | Settings |
|---|---|---|
| 9 | Get Group at Index | `1` in `[Repeat Item 2]` |
| 10 | Set Variable | `Done` |
| 11 | Get Group at Index | `2` in `[Repeat Item 2]` |
| 12 | Set Variable | `Title` |
| 13 | Get Group at Index | `3` in `[Repeat Item 2]` |
| 14 | Set Variable | `DateText` |
| 15 | Get Group at Index | `4` in `[Repeat Item 2]` |
| 16 | Set Variable | `Details` |
| 17 | Get Group at Index | `5` in `[Repeat Item 2]` |
| 18 | Set Variable | `Token` |
| 19 | Nothing | (resets the date from the previous line) |
| 20 | Set Variable | `Due` |
| 21 | If | `[Done]` *does not contain* `✅` |

Everything from 22 to 91 goes inside this If.

**Build the keys**

| # | Action | Settings |
|---|---|---|
| 22 | Generate Hash | Type **MD5**, input `[Title]` (pick Title explicitly) |
| 23 | Match Text | `^.{10}` in the hash from 22 |
| 24 | Set Variable | `Hash` |
| 25 | If | `[Token]` *contains* `⟦` |
| 26 | Replace Text | in `[Token]`: find `⟧`, replace with **bar**. Regular Expression off |
| 27 | Set Variable | `SearchKey` |
| 28 | Replace Text | in `[Token]`: find `⟧`, replace with **bar** `[Hash]` `⟧`. Regular Expression off |
| 29 | Set Variable | `NewKey` |
| 30 | Otherwise | |
| 31 | Text | **bar** `[Hash]` `⟧` |
| 32 | Set Variable | `SearchKey` |
| 33 | Text | `⟦` **bar** `[Hash]` `⟧` |
| 34 | Set Variable | `NewKey` |
| 35 | End If | |

What the keys look like (code blocks can show the bar):

```
Line with ID:     SearchKey = ⟦de3fa1b2|          NewKey = ⟦de3fa1b2|a89eb2cc3c⟧
Line without ID:  SearchKey = |a89eb2cc3c⟧        NewKey = ⟦|a89eb2cc3c⟧
```

**Find the reminder**

| # | Action | Settings |
|---|---|---|
| 36 | If | `[Token]` *contains* `⟦` |
| 37 | Find Reminders | *List* is `Todo` **and** *Notes* contains `[SearchKey]`. Limit on, `1` |
| 38 | Set Variable | `Found` |
| 39 | Otherwise | |
| 40 | Find Reminders | *List* is `Todo` **and** *Notes* contains `[SearchKey]` **and** *Is Completed* is off. Limit on, `1` |
| 41 | Set Variable | `Found` |
| 42 | End If | |
| 43a | If | `[Found]` *has any value* |
| 43b | Get Details of Reminders | *Notes* of `[Found]` |
| 43c | Set Variable | `FoundNotes` |
| 43d | Otherwise | |
| 43e | Text | (leave empty) |
| 43f | Set Variable | `FoundNotes` (reset, so the previous line's notes don't linger) |
| 44 | End If | |

**Date**

| # | Action | Settings |
|---|---|---|
| 45 | If | `[DateText]` *contains* a single space |
| 46 | Get Dates from Input | `[DateText]`. Optional: the text `[DateText] 9:00` for a 9:00 alert instead of 12:00 |
| 47 | Set Variable | `Due` |
| 48 | End If | |

**Update an existing reminder** (edit only if anything changed)

| # | Action | Settings |
|---|---|---|
| 49 | If | `[FoundNotes]` *contains* `[SearchKey]` |
| 50 | Match Text | the **key pattern** (below the table) in `[FoundNotes]` |
| 51 | Set Variable | `Keys` |
| 52a | Count | Characters in `[Details]` |
| 52b | If | Count *is greater than* `0` |
| 52c | Text | `[Details]`, new line, `[Keys]` |
| 52d | Set Variable | `Content` |
| 52e | Otherwise | |
| 52f | Text | `[Keys]` |
| 52g | Set Variable | `Content` |
| 53 | End If | |
| 54 | Get Details of Reminders | *Title* of `[Found]` |
| 55 | Set Variable | `OldTitle` |
| 56 | Get Details of Reminders | *Due Date* of `[Found]` |
| 57 | Set Variable | `OldDue` |
| 58 | If | `[OldDue]` *has any value* |
| 59 | Format Date | `[OldDue]`, Custom `yyyy-MM-dd` |
| 60 | Set Variable | `OldDate` |
| 61 | Otherwise | |
| 62 | Text | (leave empty) |
| 63 | Set Variable | `OldDate` |
| 64 | End If | |
| 65 | If | `[Due]` *has any value* |
| 66 | Format Date | `[Due]`, Custom `yyyy-MM-dd` |
| 67 | Set Variable | `NewDate` |
| 68 | Otherwise | |
| 69 | Text | `[OldDate]` (line has no date: don't compare dates) |
| 70 | Set Variable | `NewDate` |
| 71 | End If | |
| 72 | Text | `[OldTitle]`, new line, `[OldDate]`, new line, `[FoundNotes]` |
| 73 | Set Variable | `Old` |
| 74 | Text | `[Title]`, new line, `[NewDate]`, new line, `[Content]` |
| 75 | Set Variable | `New` |
| 76 | If | `[Old]` *is not* `[New]` |
| 77 | Edit Reminder | Set *Title* of `[Found]` to `[Title]` |
| 78 | Edit Reminder | Set *Notes* of `[Found]` to `[Content]` |
| 79 | If | `[Due]` *has any value* |
| 80 | Edit Reminder | Set *Due Date* of `[Found]` to `[Due]` |
| 81 | End If | |
| 82 | End If | (closes 76) |

Key pattern for step 50. It keeps only the real key, and ignores any other `⟦…⟧` in the details:

```
⟦[a-z0-9]*\|[0-9a-fA-F]{10}⟧
```

**Or create a new one**

| # | Action | Settings |
|---|---|---|
| 83 | Otherwise | (of 49) |
| 84a | Count | Characters in `[Details]` |
| 84b | If | Count *is greater than* `0` |
| 84c | Text | `[Details]`, new line, `[NewKey]` |
| 84d | Set Variable | `Content` |
| 84e | Otherwise | |
| 84f | Text | `[NewKey]` |
| 84g | Set Variable | `Content` |
| 85 | End If | |
| 86 | If | `[Due]` *has any value* |
| 87 | Add New Reminder | `[Title]`; expand: Notes `[Content]`, List `Todo`, **Alert = At Time**, time `[Due]` |
| 88 | Otherwise | |
| 89 | Add New Reminder | `[Title]`; expand: Notes `[Content]`, List `Todo`, **Alert = None** |
| 90 | End If | |
| 91 | End If | (closes 49) |
| 92 | End If | (closes 21) |
| 93 | End Repeat | inner loop (8) |
| 94 | End Repeat | outer loop (5) |

Turn off **Show When Run** in the Shortcut's settings.

**Notes on specific steps**
- **Steps 56 and 80:** if *Due Date* comes back empty because the date was set via the alert, pick the detail that does hold the date. Use the same one in both steps.
- **Step 62:** a Text action with nothing typed in it, so `OldDate` is empty text when the reminder has no date.
- **Check once that the hash matches the Mac:** MD5 of `Test task`, first 10 characters, must be `a89eb2cc3c`.

**Automation:** Shortcuts → Automation → **App** → Notes → *Is Closed* → run this Shortcut → **Run Immediately**. Optionally add a second automation (**Time of Day**, daily) as a backstop. If you added the speed-up filter in step 3, use a copy of the Shortcut without it for the backstop.

### Why some steps look the way they do

- **Conditions test text** (`contains ✅`, `contains ⟦`, `contains` a space, Count Characters > 0) rather than *has any value*, because Shortcuts counts empty text as a value (confirmed: it caused a blank line in new reminders). An empty search value would make Find Reminders match *any* reminder. `Due` is different: it's either a date or truly nothing (step 19), so *has any value* is reliable there.
- **The alert decision uses `Due`, not `DateText`** (steps 65, 79, 86). If Get Dates from Input can't read a date (e.g. `Dec 11 30`), the reminder is created without an alert instead of the Shortcut stopping with an error. A run started by the automation fails silently, and every line after the error would be skipped.
- **Add New Reminder needs Alert = At Time to set a date,** and At Time without a time fails. That's why there are two versions.
- **Step 19 resets `Due`,** so a line with `@re` doesn't inherit the date of the line before it.
- **Step 49's `FoundNotes contains SearchKey` check** makes sure only a reminder that really belongs to this line gets edited.
- **Step 50's pattern** keeps only the real key. Any other `⟦…⟧` in the details is not carried along.
- **Steps 54–82 compare the whole content** (title, date and notes, as `Old` vs `New`) and only edit the reminder if anything differs. Dates are compared as `yyyy-MM-dd`, without the time of day. For a line without a date, `NewDate` copies `OldDate`, so a date left on the reminder doesn't trigger an edit on every run. If Reminders saves something slightly differently, the reminder just gets rewritten each run; nothing breaks.

### Known limits

- **Removing a date** (changing `@Dec 12` to `@re`) leaves the old date on the reminder. Fix that one by hand in Reminders.
- **Past dates:** Get Dates from Input may read "Jan 1" in December as January of the *current* year, i.e. in the past. Check once. If it does, write the year for such dates (`@Jan 1 27`).
- **A rename before the Mac has added the ID** briefly creates a duplicate reminder. The next Mac run completes the old one.
- **Changes in Reminders don't flow back** to the note, except completion. Edit title, date and details in the note.

### Troubleshooting

To see where data stops flowing, run the Shortcut **manually from the Shortcuts app**: unlike the automation, it shows errors. Put **Quick Look** after Find Notes, after Match Text (with **Count**), and on `Title`, `Hash`, `SearchKey`, `NewKey` and `Found`.

- **"Get Group … no match for capture at group N":** the Text action in step 1 still holds an old regex. Paste the current one.
- **Nothing created, no error:** a Get Group action reads **Repeat Item** instead of **Repeat Item 2**.
- **Only the first few lines get reminders:** the Shortcut stops with an error partway through. Run it manually to see which action fails.
- **A random reminder gets overwritten:** `SearchKey` was empty or typed as plain text. The Find filters must use the `[SearchKey]` variable.
- **A reminder carries another task's hash:** a stale variable. Generate Hash (step 22) must take `[Title]` explicitly, and steps 25 and 36 must test `[Token]`.
- **Every run creates a new reminder for a line without ID:** the hash differs between runs or from the Mac. Check steps 22–24 (MD5 of `[Title]`, `^.{10}`).
- **"No alert location was provided":** a reminder action is set to a location alert. Use Alert = At Time or None, and the *Due Date* field.
- **Title starts with `-` or `[ ]`:** old regex in step 1.
- **Two lines share one reminder:** they have the same title. Make titles unique.
