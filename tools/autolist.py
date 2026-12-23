"""List scripts that have no entry in the catalogue, using only the files themselves.

The files in scripts/ decide what is on the shelf; catalogue/scripts.json only adds
descriptions. This module builds a basic entry for anything not described there:

    name          the page title (HTML) or the file name
    category      the folder it is in, otherwise its file ending
    description   the comment at the top of the file

Used by build_site.py. Standard library only.
"""
import ast
import html
import re

# file ending -> (language label, category used when the folder is not a known category).
# Order matters: it helps to choose the main file of a folder (see pick_main).
KINDS = {
    ".ijm": ("ImageJ macro", "imagej"),
    ".ps1": ("PowerShell", "powershell"),
    ".py": ("Python", "python"),
    ".bas": ("Excel VBA", "vba"),
    ".vba": ("Excel VBA", "vba"),
    ".cls": ("Excel VBA", "vba"),
    ".html": ("HTML / JavaScript", "html"),
    ".htm": ("HTML / JavaScript", "html"),
    ".groovy": ("Groovy", "imagej"),
    ".js": ("JavaScript", "other"),
    ".r": ("R", "other"),
    ".sh": ("Shell", "other"),
    ".psm1": ("PowerShell", "powershell"),
    ".bat": ("Batch file", "powershell"),
    ".cmd": ("Batch file", "powershell"),
}
NOTES = {".md", ".txt"}         # shown next to a script, never as a script
CLUTTER = {"thumbs.db", "desktop.ini"}      # made by Windows
SUMMARY_MAX = 170


def is_script(path):
    return path.suffix.lower() in KINDS


def read_text(path):
    raw = path.read_bytes()
    if raw[:2] in (b"\xff\xfe", b"\xfe\xff"):
        return raw.decode("utf-16", errors="replace")
    try:
        return raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        return raw.decode("cp1252", errors="replace")


def is_empty(path):
    return not read_text(path).strip()


def slug(text):
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-") or "script"


def _comment_lines(text, ext):
    """The comment block at the top of a script, without its comment marks."""
    if ext == ".py":
        try:
            doc = ast.get_docstring(ast.parse(text))
        except (SyntaxError, ValueError):
            doc = None
        if doc:
            return doc.splitlines()
    if ext == ".ps1":
        m = re.search(r"^\s*\.SYNOPSIS[^\n]*\n(.*?)(?=^\s*\.[A-Z]+\s*$|#>)", text, re.S | re.M | re.I)
        if m:
            return m.group(1).splitlines()
    if ext in (".html", ".htm"):
        m = re.search(r"<meta\s+name=[\"']description[\"']\s+content=\"([^\"]*)\"", text, re.I)
        if m:
            return [html.unescape(m.group(1))]
        m = re.match(r"\s*(?:<!doctype[^>]*>)?\s*<!--(.*?)-->", text, re.S | re.I)
        return m.group(1).splitlines() if m else []

    out, block = [], None
    for line in text.splitlines():
        s = line.strip()
        if block:                                   # inside /* */ or <# #>
            if block in s:
                out.append(s.split(block)[0].lstrip("* "))
                block = None
            else:
                out.append(re.sub(r"^\*\s?", "", s))
            continue
        if s.startswith(("/*", "<#")):
            end = "*/" if s.startswith("/*") else "#>"
            body = s[2:].lstrip("*")
            if end in body:
                out.append(body.split(end)[0].strip())
            else:
                out.append(body.strip())
                block = end
            continue
        m = re.match(r"(?://+|#+!?|'+|::+|@?rem\b)\s?(.*)$", s, re.I)
        if m:
            if not s.startswith("#!"):
                out.append(m.group(1))
        elif not s:
            out.append("")
        elif re.match(r"(option\s|attribute\s+vb_|@?echo\s+off|requires\s*\()", s, re.I):
            continue                                # usual first lines before the comment
        else:
            break
    return out


def describe(path):
    """(name, summary, description) read from the file; summary and description may be ''."""
    ext = path.suffix.lower()
    text = read_text(path)
    name = re.sub(r"[_\-]+", " ", path.stem).strip() or path.name
    name = name[0].upper() + name[1:]
    if ext in (".html", ".htm"):
        m = re.search(r"<title[^>]*>(.*?)</title>", text, re.S | re.I)
        if m and m.group(1).strip():
            name = " ".join(html.unescape(m.group(1)).split())

    paragraph = []
    for line in _comment_lines(text, ext):
        line = line.strip()
        field = re.match(r"(title|tags|tested|notes|description)\s*:\s*(.*)$", line, re.I)
        if field:                                   # "title: ..." style headers
            key, line = field.group(1).lower(), field.group(2).strip()
            if key == "title" and line:
                name = line
            if key in ("title", "tags", "tested"):
                continue
        letters = sum(c.isalpha() for c in line)
        # a first line giving the file's (possibly former) name is a title, not a description
        title_line = slug(line) == slug(path.stem) or \
            (not paragraph and re.search(r"\w" + re.escape(ext) + r"\b", line, re.I))
        if letters < 3 or title_line or (line.isupper() and len(line.split()) < 8):
            if paragraph:
                break                               # blank or ruler line: end of the paragraph
            continue
        if paragraph and re.match(r"[-*•]\s|\d+[.)]\s", line):
            break                                   # a list starts: keep the text before it
        paragraph.append(line)
    description = " ".join(" ".join(paragraph).split())
    summary = re.split(r"(?<=[.!?])\s+(?=[A-ZÀ-Ý0-9])", description)[0] if description else ""
    if len(summary) > SUMMARY_MAX:
        summary = summary[:SUMMARY_MAX].rsplit(" ", 1)[0].rstrip(",;:") + "…"
    return name, summary, description


def pick_main(files, folder):
    """The main script among the files of a folder, or None. In order: nearest the top,
    named like the folder, first in KINDS, largest."""
    order, wanted = list(KINDS), slug(folder.name)
    scripts = [f for f in files if is_script(f) and f.relative_to(folder).parts[0] != "versions" and not is_empty(f)]
    return min(scripts, default=None, key=lambda f: (
        len(f.parts), slug(f.stem) != wanted, order.index(f.suffix.lower()), -f.stat().st_size, f.name.lower()))


def side_files(files, folder, rel):
    """(supporting_files, versions) for the files of a script's folder, except its main file."""
    support, versions = [], []
    for f in sorted(files, key=lambda f: rel(f).lower()):
        inside = f.relative_to(folder).parts
        if f.name.lower() in CLUTTER:
            continue
        if len(inside) > 2 and inside[0] == "versions":
            label = inside[1]
            date = label if re.match(r"^\d{4}-\d{2}-\d{2}$", label) else None
            versions.append({"path": rel(f), "label": label, "date": date, "note": ""})
        else:
            support.append({"path": rel(f), "label": "Notes" if f.suffix.lower() in NOTES else "Additional file"})
    return support, versions


def make_entry(main, support, versions, category, taken_ids, rel, id_from):
    """A catalogue-shaped entry for a script nobody has described yet ("auto": true)."""
    name, summary, description = describe(main)
    base = slug(id_from)
    sid, n = base, 2
    while sid in taken_ids:
        sid, n = f"{base}-{n}", n + 1
    return {
        "id": sid, "name": name, "category": category, "language": KINDS[main.suffix.lower()][0],
        "summary": summary or "No description yet.", "description": description,
        "tags": [], "path": rel(main), "extension": main.suffix,
        "supporting_files": support, "versions": versions,
        "requirements": [], "usage": [], "inputs": [], "outputs": [], "warnings": [],
        "tested_on": None, "example": False, "created": None, "added": None, "auto": True,
    }
