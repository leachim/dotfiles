"""Notes content -> Markdown that Notes imports back unchanged.

Text, formats, links, headings and nesting come from the note's HTML (AppleScript); list markers, ticks and most tag
names from its Body as Shortcuts gives it; block quotes, dividers and the other tag names from its Markdown Body, which
is used for nothing else because it repeats lines and escapes nothing. Whatever doesn't fit together raises Unsupported.
"""
import re
TAG = re.compile(r"<(/?)([a-z][a-z0-9]*)\b([^>]*)>", re.I)
MARK = re.compile(r"^\s*(◦|✓|⁃|•|\d+\.)(?:\t(.*))?$", re.S)
FMT = {"b": "b", "strong": "b", "i": "i", "em": "i", "strike": "s", "s": "s", "u": "u", "tt": "t"}
HL = "#DB34F2"
DROPPED = {"u", "color"}            # Markdown has no underline or text colour: the text stays, the format goes
class Unsupported(Exception): pass
def decode(t):                      # Notes writes &lt &gt &amp &quot without a semicolon
    t = re.sub(r"&#(\d+);", lambda m: chr(int(m.group(1))), t.replace("&nbsp;", "\u00a0"))
    return re.sub(r"&(lt|gt|quot|amp)", lambda m: {"lt": "<", "gt": ">", "quot": '"', "amp": "&"}[m.group(1)], t)
def parse_html(body, dividers=False):
    """[{kind: p|h1|h2|h3|li|hr|table, depth, runs: [(text, formats, href)]}], one per line of the note.
    A table also has rows: [[cell, ...], ...], each cell a list of lines.
    A line with just two <br> is two empty lines, or, with `dividers`, a divider made in Notes."""
    lines, cur, depth, fmt, hrefs, fonts, pos, outer = [], None, 0, [], [], [], 0, None
    def text(t):
        if cur is not None and t: cur["runs"].append((t, (frozenset(fmt) | {f for f in fonts if f}) - DROPPED, hrefs[-1] if hrefs else None))
    for m in TAG.finditer(body):
        raw = body[pos:m.start()]; pos = m.end()
        text(decode(raw.replace("\n", "")))
        close, tag, attrs = m.group(1), m.group(2).lower(), m.group(3)
        if tag in ("ul", "ol"): depth += -1 if close else 1
        elif tag in ("div", "li", "h1", "h2", "h3"):
            if close:
                if cur is not None: lines.append(cur)
                cur = None
            else: cur = {"kind": {"div": "p"}.get(tag, tag), "depth": max(depth - 1, 0), "runs": []}
        elif tag == "br": text("\n")
        elif tag == "hr":
            if cur is not None: cur["kind"] = "hr"
        elif tag in FMT:
            if close: fmt.remove(FMT[tag])
            else: fmt.append(FMT[tag])
        elif tag == "a":
            if close: hrefs.pop()
            else: hrefs.append(re.search(r'href="([^"]*)"', attrs).group(1))
        elif tag == "font":
            if close: fonts.pop()
            else:
                c = re.search(r'color="([^"]*)"', attrs)
                fonts.append(None if not c else "m" if c.group(1).upper() == HL else "color")
        elif tag in ("span", "object", "tbody"): pass
        elif tag == "table":
            if close: cur = None if cur is None else {**cur, "kind": "table"}
            elif cur is None or cur["kind"] != "p" or cur["runs"] or "rows" in cur or outer: raise Unsupported("a table inside a line")
            else: cur["rows"] = []
        elif tag == "tr":
            if not close: cur["rows"].append([])
        elif tag == "td":
            if close:
                cell = finish(lines)
                if any(l["kind"] != "p" for l in cell): raise Unsupported("a list, heading or line in a table")
                (lines, cur), outer = outer, None
                cur["rows"][-1].append(cell)
            else: outer, lines, cur = (lines, cur), [], None
        else: raise Unsupported(f"<{tag}>")
    return finish(lines, dividers)
def finish(lines, dividers=False):
    out = []
    for l in lines:
        whole = "".join(r[0] for r in l["runs"])
        if l["kind"] == "table":
            if whole.strip(): raise Unsupported("text beside a table")
            out.append({**l, "runs": [], "raw": []}); continue
        if l["kind"] == "p" and whole.strip("\n") and not whole.strip(" \u00a0\u200b\n"):      # see EMPTY
            out.append({**l, "runs": [], "raw": l["runs"]}); continue
        if dividers and l["kind"] == "p" and whole == "\n\n":
            out.append({**l, "kind": "hr", "runs": [], "raw": []}); continue
        if not whole.strip("\n") and l["kind"] == "p" and whole.count("\n") > 1:
            out += [{**l, "runs": [], "raw": []} for _ in range(whole.count("\n"))]; continue
        runs = l["runs"]
        if whole.endswith("\n"):
            i = max(i for i, r in enumerate(runs) if r[0] == "\n"); runs = runs[:i] + runs[i + 1:]
        merged = []
        for t, f, h in runs:
            if l["kind"][0] == "h": f = f - {"b"}
            if merged and merged[-1][1:] == (f, h): merged[-1] = (merged[-1][0] + t, f, h)
            else: merged.append((t, f, h))
        out.append({**l, "runs": merged, "raw": l["runs"]})
    return out
txt = lambda l: "".join(r[0] for r in l["runs"])
norm = lambda s: s.replace("\u00a0", " ").replace("\ufffc", "").replace("\u200b", "").rstrip()
MAIL = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
def importable(runs):
    """The runs as Notes can import them: it links every mail address (and garbles the list around a bare one),
    and Markdown can't end a format on punctuation that touches a letter."""
    out = []
    for t, f, h in runs:
        pos = 0
        for m in (MAIL.finditer(t) if not h and not f & {"t", "#"} else ()):
            out += [(t[pos:m.start()], f, h), (m.group(0), f, "mailto:" + m.group(0))]; pos = m.end()
        out.append((t[pos:], f, h))
    runs, out = [r for r in out if r[0]], []
    for i, (t, f, h) in enumerate(runs):
        before = runs[i - 1][0][-1] if i else " "; after = runs[i + 1][0][0] if i + 1 < len(runs) else " "
        if h or "#" in f or not f & {"b", "i", "s"}: out.append((t, f, h)); continue
        a, core, z = re.match(r"((?:[^\w\s]|_)*)(.*?)((?:[^\w\s]|_)*)$", t, re.S).groups()
        if not (a and before.isalnum()): core, a = a + core, ""
        if not (z and after.isalnum()): core, z = core + z, ""
        out += [(a, frozenset(), h), (core, f, h), (z, frozenset(), h)]
    merged = []
    for t, f, h in out:
        if not t: continue
        if merged and merged[-1][1:] == (f, h): merged[-1] = (merged[-1][0] + t, f, h)
        else: merged.append((t, f, h))
    return merged
TAG_NAME = r"(#[^\s#]+)"
def with_tags(l, t):
    """The runs with each <br> replaced by the tag that `t`, the line's text in the body, has there; or None."""
    raw = l["raw"]
    for runs in (raw, raw[:-1] if raw and raw[-1][0] == "\n" else None):
        if not runs or not any("\n" in r[0] for r in runs): continue
        m = re.fullmatch("".join(TAG_NAME if c == "\n" else re.escape(c) for c in re.sub(r"[^\S\n]+\Z", "", "".join(r[0] for r in runs).replace("\u00a0", " "))), norm(t))
        if not m: continue
        names, out = iter(m.groups()), []
        for text, f, h in runs:
            for part in re.split(r"(\n)", text):
                if part: out.append((next(names), frozenset("#"), None) if part == "\n" else (part, f, h))
        return out
MD_TAG = re.compile(r"(?:^|(?<=[\s*~=\ufffc]))#[^\s#*~\ufffc]+")
MD_LEAD = re.compile(r"^\s*(?:[-*+] (?:\[[ x]\] )?|\d+\. |#+ |> )")
def hidden_tags(md):
    """{key of a line's text without its tags: tag names}, from the Markdown: the body doesn't show every tag."""
    out = {}
    for line in md.split("\n"):
        names = MD_TAG.findall(line)
        if names:
            text = MD_LEAD.sub("", MD_TAG.sub("", line))
            have = out.setdefault(quote_key(text), [])
            have += [n for n in names if n not in have]
    return out
def fill_tags(l, names):
    """The runs with each <br> replaced by the next of `names`, or None if their number differs."""
    raw = l["raw"]
    for runs in (raw, raw[:-1] if raw and raw[-1][0] == "\n" else []):
        if sum(r[0].count("\n") for r in runs) == len(names):
            left = iter(names)
            return [(next(left), frozenset("#"), None) if part == "\n" else (part, f, h)
                    for t, f, h in runs for part in re.split(r"(\n)", t) if part]
def row_text(row):
    """A table row as the body shows it: cells separated by tabs, their lines by line breaks."""
    return "\t".join("\n".join(txt(l) for l in cell) for cell in row)
def height(l):
    """Number of lines the body has for this one."""
    return sum(row_text(r).count("\n") + 1 for r in l["rows"]) if l["kind"] == "table" else 1
def soft_break(l):
    return "a line break made with Shift-Return in '" + " / ".join(re.split(r"[\n\u2028]", txt(l).strip())) + "'"
def align(lines, b, quotes, hidden):
    out, b = [], iter(b)
    for l in lines:
        if l["kind"] == "table":
            if any("\n" in txt(c) for row in l["rows"] for cell in row for c in cell): raise Unsupported("a tag or line break in a table")
            for want, s in zip("\n".join(map(row_text, l["rows"])).split("\n"), b):
                if norm(want) != norm(s): raise Unsupported(f"table text differs: {s!r} / {want!r}")
            out.append({**l, "mark": "", "rows": [[[{**c, "mark": "", "runs": importable(c["runs"])} for c in cell] for cell in row] for row in l["rows"]]})
            continue
        s = next(b); l = dict(l); m = MARK.match(s) if l["kind"] == "li" else None
        if l["kind"] == "li" and not m: raise Unsupported(f"no list marker in {s!r}")
        l["mark"], t = (m.group(1), m.group(2) or "") if m else ("", s)
        if l["kind"] == "hr" and norm(t): raise Unsupported(f"text differs: {t!r} / a divider")
        names = hidden.get(quote_key(txt(l)), []) if quote_key(txt(l)) else []
        squeeze = lambda x: re.sub(r"\s+", "", norm(x))
        if names and squeeze(t) == squeeze(txt(l)) and fill_tags(l, names): l["runs"] = fill_tags(l, names)
        elif l["kind"] != "hr" and norm(t) != norm(txt(l)):
            again = MARK.match(t) if m else None      # the body sometimes shows an item's marker twice
            if again and again.group(1) == l["mark"]: t = again.group(2) or ""
            if norm(t) != norm(txt(l)):
                tagged = with_tags(l, t)
                if tagged is None and l["kind"] == "p" and not txt(l).strip() and re.fullmatch(TAG_NAME, norm(t).strip()):
                    tagged = [(norm(t).strip(), frozenset("#"), None)]      # typed text would be in the HTML
                if tagged is None and "\n" in txt(l).strip(): raise Unsupported(soft_break(l))
                if tagged is None: raise Unsupported(f"text differs: {t!r} / {txt(l)!r}")
                l["runs"] = tagged
        if "\n" in txt(l) or "\u2028" in txt(l): raise Unsupported(soft_break(l))
        l["runs"] = importable(l["runs"])
        if l["kind"] == "p" and quote_key(txt(l)) in quotes: l["kind"] = "quote"
        elif l["kind"] == "p" and txt(l).strip() and all("t" in r[1] or not r[0].strip() for r in l["runs"]): l["kind"] = "code"
        out.append(l)
    return out
# A typed ">" is exported like a quote; its own text starts with ">", a quote's text doesn't.
quote_key = lambda t: re.sub(r"[^\w>]|_", "", re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", t))
def note_link(lines, md):
    """The first line with a link that shows another note's title, or None. The HTML leaves it out; the Markdown has
    its text followed by U+FFFC, as it has for a tag."""
    known = {quote_key(txt(l)) for l in lines}
    for line in md.split("\n"):
        text = MD_LEAD.sub("", MD_TAG.sub("", line))
        if "\ufffc" in text and quote_key(text) and quote_key(text) not in known: return norm(text).strip(" *~=")
def complete(lines, md):
    """The lines, if they have everything the Markdown shows. Notes can leave the text of a tag or link out of both the
    HTML and the body; its line then looks empty, and writing it would lose the text."""
    if any("#" in f and ("…" in t or not re.search(r"\w", t)) for l in lines for t, f, _ in l["runs"]):
        raise Unsupported("a tag without its name: delete it in the note and type it again")
    key = lambda t: quote_key(MD_TAG.sub("", t))
    known = {key(row_text(r)) for l in lines if l["kind"] == "table" for r in l["rows"]} | {key(txt(l)) for l in lines if l["kind"] != "table"}
    for line in md.split("\n"):
        if "\ufffc" not in line: continue
        text = MD_LEAD.sub("", line)
        if key(text) and key(text) not in known: raise Unsupported(f"text differs: {norm(text)!r} is only in the export")
        if text != line and text.strip(" *~=") == "\ufffc": raise Unsupported("a tag or link with no readable text in a list")
    return lines
def with_hidden(lines, hidden, html):
    """The lines, plus one with the tags that stand alone and that the body doesn't show."""
    known, seen = {t for l in lines for t, f, _ in l["runs"] if "#" in f}, decode(re.sub(r"<[^>]+>", "\n", html))
    alone = []
    for key, names in hidden.items():
        for n in names:
            if n in known or n in seen or n in alone: continue
            if key: raise Unsupported(f"can't tell where the tag {n} is")
            alone.append(n)
    return lines + ([{"kind": "p", "depth": 0, "mark": "", "runs": [(n, frozenset("#"), None) for n in alone]}] if alone else [])
def read(html, body, md):
    """(number of empty lines under the title, the lines below them)."""
    lines, b = parse_html(html)[1:], body.split("\n")
    typed, rule = [txt(l).strip() for l in lines].count("---"), lambda ls: [l["kind"] for l in ls].count("hr")
    made = parse_html(html, True)[1:]
    if rule(made) > rule(lines) and [l.strip() for l in md.split("\n")].count("---") - typed >= rule(made): lines = made
    while b and not b[0].strip(" \u00a0"): b.pop(0)
    while b and not b[-1].strip(): b.pop()
    text = b
    quotes = {quote_key(l[2:]) for l in md.split("\n") if l.startswith("> ")} - {""}
    blank = lambda l: l["kind"] == "p" and not txt(l).strip()
    hidden = hidden_tags(md)
    lead = next((i for i, l in enumerate(lines) if not blank(l)), len(lines))
    error = None
    # A line with only a tag looks empty in the HTML; the body shows a divider as an empty line, or, on top, not at all.
    void = lambda f: next((i for i, l in enumerate(lines[f:]) if l["kind"] != "hr" and not blank(l)), len(lines) - f) if rule(lines[f:f + 1]) else 0
    for first, top in [(f, t) for f in range(lead, -1, -1) for t in range(1 + void(f))]:
        b = [""] * top + text
        used = end = 0                          # body lines up to the last line that isn't blank
        for i, l in enumerate(lines[first:]):
            used += height(l)
            if not blank(l) or used <= len(b): end, need = i + 1, used
        if not end: need = 0
        if need < len(b): continue
        # The body's last lines are missing if they show nothing: rules and empty table rows. align() checks the rest.
        try: return first, complete(with_hidden(align(lines[first:first + end], b + [""] * (need - len(b)), quotes, hidden), hidden, html), md)
        except Unsupported as e: error = error or e
    link = note_link(lines, md)
    if link: raise Unsupported(f"a link to another note in '{link}': give the link a name other than the note's title")
    broken = next((l for l in lines if l["kind"] != "table" and "\n" in txt(l).strip()), None)
    raise error or Unsupported(soft_break(broken) if broken else f"{len(lines)} lines in the HTML, {len(b)} in the body")
def attach(lines):
    """The lines with each list item at most one level below the item it belongs to: Notes imports an item that is
    indented further, or that has no item above it, as text. Empty lines don't end a list."""
    out, above = [], []
    for l in lines:
        if l["kind"] == "li":
            while above and above[-1] >= l["depth"]: above.pop()
            above.append(l["depth"])
            l = {**l, "depth": len(above) - 1}
        elif l["kind"] != "p" or txt(l).strip(): above = []
        out.append(l)
    return out
def settle(lines):
    """(lines as they can be written, tag names). Markdown can't hold tags: they are added to the note afterwards,
    which puts them at its end. A tag inside a sentence also stays as plain text. Two dividers in a row get an empty
    line in between, which Notes adds anyway, except right below the title. For list items see attach()."""
    tags, out = [], []
    for l in lines:
        names = [t for t, f, _ in l["runs"] if "#" in f]
        tags += [n for n in names if n not in tags]
        if names and not "".join(t for t, f, _ in l["runs"] if "#" not in f).strip(): continue
        out.append(l)
    while out and out[-1]["kind"] == "p" and not txt(out[-1]).strip(): out.pop()
    for i, l in enumerate(out):
        runs = list(l["runs"])
        if i == len(out) - 1:
            while runs and ("#" in runs[-1][1] or not runs[-1][0].strip()): runs.pop()
        out[i] = {**l, "runs": [(t, f - {"#"}, h) for t, f, h in runs]}
    spaced = []
    for l in out:
        if l["kind"] == "hr" and spaced and spaced[-1]["kind"] == "hr" and any(x["kind"] != "hr" for x in spaced):
            spaced.append({"kind": "p", "depth": 0, "mark": "", "runs": []})
        spaced.append(l)
    return attach(spaced), tags
def esc(t):                         # "==" marks text even when escaped, so an invisible character goes in between
    return re.sub(r"([!-/:-@\[-`{-~])", r"\\\1", t).replace("\u200b", "").replace("\\=\\=", "\\=&#8203;\\=").replace("\\=\\=", "\\=&#8203;\\=")
def inline(runs, cell=False):
    out = ""
    for t, f, h in runs:
        a, core, z = re.match(r"(\s*)(.*?)(\s*)$", t, re.S).groups()
        if not core: out += t; continue
        s = esc(core)
        if cell: core, h = core.replace("|", "\\|"), h and h.replace("|", "\\|")
        if h: s = f"[{s}](<{h}>)" if re.search(r"[()\s]", h) else f"[{s}]({h})"
        if "m" in f: s = f"=={s}=="
        if "t" in f: s = f"`{core}`"
        if "s" in f: s = f"~~{s}~~"
        if "i" in f: s = f"*{s}*"
        if "b" in f: s = f"**{s}**"
        out += a + s + z
    lead = len(out) - len(out.lstrip(" \u00a0"))
    return "&nbsp;" * lead + out[lead:].rstrip()
EMPTY = "&nbsp;"                    # makes an empty line, list item or cell that Notes would otherwise drop
def table(rows):
    """Its first row is the header, which Notes shows like any other row."""
    def cell(c):
        lines = [inline(l["runs"], True) for l in c]
        while lines and not lines[-1].strip(): lines.pop()
        return "&#10;".join(lines) or EMPTY
    out = ["| " + " | ".join(map(cell, r)) + " |" for r in rows]
    return "\n".join([out[0], "|" + " - |" * len(rows[0])] + out[1:])
def top_and_blocks(lines, first):
    """(HTML to put below the title, Markdown pieces to append to it) for `lines` under `first` empty lines."""
    rules = next((i for i, l in enumerate(lines) if l["kind"] != "hr"), len(lines))
    # Appending a divider to the title adds an empty line above it; appending text takes up one empty line.
    if rules: return "\n<div><br></div>" * first + "\n<div><hr></div>" * rules, blocks(lines, rules)
    return "\n<div><br></div>" * (first + 1 if first else 0), blocks(lines)
def blocks(lines, start=0):
    """Markdown pieces for lines[start:], to append one after the other: a piece ends where Markdown would run two lines together."""
    out, prev, solid_before = [[]], "blank", False
    for i, l in enumerate(lines[start:], start):
        k = l["kind"]
        empty = k not in ("hr", "li", "table") and not txt(l).strip()
        solid = empty and bool({"table", "hr"} & {x["kind"] for x in lines[max(0, i - 1):i + 2]})
        group = "table" if k == "table" else "text" if solid else "hr" if k == "hr" else "blank" if not txt(l).strip() and k != "li" else "list" if k == "li" else k if k in ("code", "quote") else "text"
        if prev == "code" and group != "code": out[-1].append("```")
        if (prev == "table" and group != "hr") or (group == "table" and prev != "hr" and not solid_before) or (prev in ("list", "quote") and group == "text") or \
           (prev == "text" and group == "list" and l["mark"][0].isdigit() and l["mark"] != "1."): out.append([])
        if group == "code" and prev != "code": out[-1].append("```")
        if group == "table": s = "\n" + table(l["rows"])
        elif solid: s = EMPTY + "  "
        elif group == "blank": s = "  "
        elif group == "list":
            m = {"◦": "- [ ]", "✓": "- [x]", "⁃": "-", "•": "*"}.get(l["mark"], l["mark"])
            s = "    " * l["depth"] + f"{m} {inline(l['runs']) or EMPTY}  "
        elif group == "hr": s = "\n---\n"
        elif group == "code": s = txt(l)
        else: s = {"h1": "# ", "h2": "## ", "h3": "### ", "quote": "> "}.get(k, "") + inline(l["runs"]) + "  "
        out[-1].append(s)
        prev, solid_before = group, solid
    if prev == "code": out[-1].append("```")
    if prev == "hr": out[-1].append(EMPTY + "  ")       # else Notes joins the divider to a checklist line above it
    return ["\n".join(b) for b in out if b]
def trim(cell):
    """Notes drops the spaces and empty lines around a cell's text."""
    cell = list(cell)
    while cell and not txt(cell[-1]).strip(): cell.pop()
    if cell:
        t, runs = len(txt(cell[0])) - len(txt(cell[0]).lstrip()), []
        for s, f, h in cell[0]["runs"]:
            runs.append((s[t:], f, h)); t = max(0, t - len(s))
        cell[0] = {**cell[0], "runs": [r for r in runs if r[0]]}
    return cell
def canon(lines):
    """What must be the same after a rewrite."""
    out = []
    for l in lines:
        if l["kind"] == "table":
            out.append(("table", tuple(tuple(tuple(canon(trim(c))) for c in r) for r in l["rows"]))); continue
        runs = [(t.replace("\u00a0", " ").replace("\u200b", ""), tuple(sorted(f - {"m"})), h) for t, f, h in l["runs"]]   # Notes doesn't always report highlights
        chars = [(c, f, h) for t, f, h in runs for c in t]
        while chars and chars[-1][0].isspace(): chars.pop()
        merged = []
        for c, f, h in chars:
            if c.isspace(): f = merged[-1][1] if merged and merged[-1][2] == h else ()   # a space's own format doesn't show
            if merged and tuple(merged[-1][1:]) == (f, h): merged[-1][0] += c
            else: merged.append([c, f, h])
        out.append((l["kind"], l["depth"], l["mark"], tuple(map(tuple, merged))))
    return out
