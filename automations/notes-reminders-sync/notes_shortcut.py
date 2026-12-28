#!/usr/bin/env python3
"""The Mac Shortcut "Notes Sync Bridge": reads one note with its ticks, appends Markdown, adds and removes tags.

  python3 notes_shortcut.py install    build it, have macOS sign it, and open it: click Add Shortcut

It finds a note by its exact title and does nothing unless exactly one note has that title.
Input: JSON {op: read|append|tag|untag, title, blocks: [Markdown], tags: [name]}.
An import never replaces an installed Shortcut: delete the old one first when the actions change.
"""
import json
import os
import plistlib
import re
import subprocess
import sys
import tempfile
import time
import uuid

NAME = "Notes Sync Bridge"
CLI = "/usr/bin/shortcuts"
TIMEOUT = 120


class ShortcutError(Exception):
    pass


def workflow():
    acts = []
    notes = "com.apple.Notes."

    def add(ident, label="", intent=None, **p):
        u = str(uuid.uuid4()).upper()
        if intent:
            p["AppIntentDescriptor"] = {"AppIntentIdentifier": intent, "BundleIdentifier": "com.apple.Notes",
                                        "TeamIdentifier": "0000000000", "Name": "Notes"}
        acts.append({"WFWorkflowActionIdentifier": ident if ident.startswith(notes) else "is.workflow.actions." + ident,
                     "WFWorkflowActionParameters": {"UUID": u, **p}})
        return {"Type": "ActionOutput", "OutputUUID": u, "OutputName": label}

    def att(o):
        return {"Value": o, "WFSerializationType": "WFTextTokenAttachment"}

    def var(name):
        return {"Type": "Variable", "VariableName": name}

    def prop(o, name):
        return {**o, "Aggrandizements": [{"Type": "WFPropertyVariableAggrandizement", "PropertyName": name}]}

    def text(*parts):
        s, r = "", {}
        for p in parts:
            if isinstance(p, dict):
                r["{%d, 1}" % len(s)] = p
                s += "\ufffc"
            else:
                s += p
        return {"WFSerializationType": "WFTextTokenString", "Value": {"string": s, "attachmentsByRange": r}}

    def as_text(*parts):       # comparisons and Notes need text, not a Dictionary Value
        return add("gettext", "Text", WFTextActionText=text(*parts))

    def when(value, equals, body):
        g = str(uuid.uuid4()).upper()
        add("conditional", GroupingIdentifier=g, WFControlFlowMode=0, WFCondition=4, WFConditionalActionString=equals,
            WFInput={"Type": "Variable", "Variable": att(value)})
        body()
        add("conditional", GroupingIdentifier=g, WFControlFlowMode=2)

    def each(items, body):
        g = str(uuid.uuid4()).upper()
        add("repeat.each", GroupingIdentifier=g, WFControlFlowMode=0, WFInput=att(items))
        body()
        add("repeat.each", GroupingIdentifier=g, WFControlFlowMode=2)

    def answer(*parts):        # ends the Shortcut
        add("output", "Out", WFOutput=text(as_text(*parts)))

    request = add("detect.dictionary", "Dictionary", WFInput=att({"Type": "ExtensionInput"}))
    raw = {k: add("getvalueforkey", "Dictionary Value", WFInput=att(request), WFDictionaryKey=k,
                  WFGetDictionaryValueType="Value") for k in ("op", "title", "blocks", "tags")}
    op, title = as_text(raw["op"]), as_text(raw["title"])
    # Notes' search is loose; every result's name is compared again.
    found = add("filter.notes", "Notes", WFContentItemLimitEnabled=False, WFContentItemFilter={
        "WFSerializationType": "WFContentPredicateTableTemplate",
        "Value": {"WFActionParameterFilterPrefix": 1, "WFContentPredicateBoundedDate": False,
                  "WFActionParameterFilterTemplates": [
                      {"Property": "Name", "Operator": 99, "Removable": True, "Values": {"String": text(title)}}]}})
    each(found, lambda: when(as_text(prop(var("Repeat Item"), "Name")), text(title),
                             lambda: add("appendvariable", WFVariableName="Match", WFInput=att(var("Repeat Item")))))
    matches = as_text(add("count", "Count", Input=att(var("Match")), WFCountType="Items"))

    def append_block():
        add("appendnote", "Note", intent="AppendToNoteLinkAction", WFInput=text(as_text(var("Repeat Item"))),
            WFNote=att(var("Match")), interpretAsMarkdown=True)

    def tag_action(action):
        tag = add(notes + "CreateTagLinkAction", "Tag", intent="CreateTagLinkAction", ShowWhenRun=False, OpenWhenRun=False,
                  name=text(as_text(var("Repeat Item"))))
        add(notes + action, "Notes", intent=action, ShowWhenRun=False, notes=att(var("Match")), tags=att(tag))

    def done(items, body):
        each(raw[items], body)
        answer("DONE\n", prop(var("Match"), "Name"))

    def act():
        when(op, "append", lambda: done("blocks", append_block))
        when(op, "tag", lambda: done("tags", lambda: tag_action("AddTagsToNotesLinkAction")))
        when(op, "untag", lambda: done("tags", lambda: tag_action("RemoveTagsFromNotesLinkAction")))
        when(op, "read", lambda: answer("=== NAME\n", prop(var("Match"), "Name"), "\n=== BODY\n", prop(var("Match"), "Body"),
                                        "\n=== MARKDOWN\n", prop(var("Match"), "Markdown Body")))
    when(matches, "1", act)
    answer("REFUSED ", matches)
    return {"WFWorkflowName": NAME, "WFWorkflowActions": acts, "WFWorkflowClientVersion": "2600",
            "WFWorkflowMinimumClientVersion": 900, "WFWorkflowMinimumClientVersionString": "900", "WFWorkflowTypes": [],
            "WFWorkflowImportQuestions": [], "WFWorkflowHasShortcutInputVariables": True, "WFWorkflowHasOutputAction": True,
            "WFWorkflowInputContentItemClasses": ["WFStringContentItem", "WFDictionaryContentItem", "WFGenericFileContentItem"],
            "WFWorkflowOutputContentItemClasses": ["WFStringContentItem"],
            "WFWorkflowIcon": {"WFWorkflowIconStartColor": 4251333119, "WFWorkflowIconGlyphNumber": 59507}}


def installed():
    p = subprocess.run([CLI, "list"], capture_output=True, text=True, timeout=TIMEOUT)
    return NAME in p.stdout.split("\n")


def call(**request):
    with tempfile.TemporaryDirectory(prefix="notes-sync-") as d:
        src, out = os.path.join(d, "in.json"), os.path.join(d, "out.txt")
        with open(src, "w", encoding="utf-8") as f:
            json.dump({"blocks": [], "tags": [], **request}, f)
        try:
            p = subprocess.run([CLI, "run", NAME, "-i", src, "-o", out, "--output-type", "public.plain-text"],
                               capture_output=True, text=True, timeout=TIMEOUT)
        except subprocess.TimeoutExpired:
            raise ShortcutError(f"the Shortcut '{NAME}' gave no answer (run it once by hand and allow access to Notes)")
        try:
            with open(out, encoding="utf-8") as f:
                answer = f.read()
        except OSError:
            raise ShortcutError(f"the Shortcut '{NAME}' failed: {p.stderr.strip() or 'no output'}")
    if answer.startswith("REFUSED"):
        n = answer.split()[1] if len(answer.split()) > 1 else "?"
        raise ShortcutError("Shortcuts doesn't find it" if n == "0" else f"shares its title with other notes ({n})")
    return answer


def read_note(title):
    """(Body, Markdown Body)"""
    m = re.match(r"=== NAME\n(.*?)\n=== BODY\n(.*)\n=== MARKDOWN\n(.*)\Z", call(op="read", title=title), re.S)
    if not m or m.group(1).strip() != title.strip():
        raise ShortcutError("the Shortcut returned another note")
    return m.group(2), m.group(3)


def change(op, title, **items):
    answer = call(op=op, title=title, **items)
    if answer.split("\n")[0] != "DONE":
        raise ShortcutError(f"unexpected answer to {op}: {answer[:80]}")


def append(title, blocks):
    change("append", title, blocks=blocks)


def tag(title, tags, remove=False):
    change("untag" if remove else "tag", title, tags=[t.lstrip("#") for t in tags])


def install():
    d = os.path.expanduser("~/Library/Application Support/notes-reminders-sync")
    os.makedirs(d, exist_ok=True)
    unsigned, signed = os.path.join(d, "unsigned.shortcut"), os.path.join(d, NAME + ".shortcut")
    with open(unsigned, "wb") as f:
        plistlib.dump(workflow(), f, fmt=plistlib.FMT_BINARY)
    for attempt in range(3):   # signing needs the internet and fails now and then
        p = subprocess.run([CLI, "sign", "--mode", "anyone", "--input", unsigned, "--output", signed],
                           capture_output=True, text=True)
        if p.returncode == 0:
            break
        time.sleep(5)
    os.remove(unsigned)
    if p.returncode != 0:
        sys.exit("macOS could not sign the Shortcut: " + p.stderr.strip()[-300:])
    subprocess.run(["open", signed], check=True)
    print(f"Click Add Shortcut for '{NAME}'.")


if __name__ == "__main__":
    if sys.argv[1:] == ["install"]:
        install()
    else:
        sys.exit(__doc__)
