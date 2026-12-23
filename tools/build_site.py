#!/usr/bin/env python3
"""Validate the catalogue and assemble the static site in _site/.

Used by the GitHub Actions workflow and for local previews:

    python tools/build_site.py            # validate, then build _site/
    python tools/build_site.py --check    # validate only
    python -m http.server -d _site 8000   # preview at http://localhost:8000

The files in scripts/ decide what is shown; catalogue/scripts.json adds descriptions:
  - a script without an entry is listed from its own header comment (see autolist.py)
  - an incomplete script (file missing, empty, or without a known ending) is left off,
    with the reason; the rest of the shelf is still updated
  - a catalogue entry with a mistake is ignored, and its script listed from the file

Only three things stop the update: a catalogue that is not valid JSON, a missing website
file, and a script holding what looks like an access key. On GitHub, everything worth
knowing is also written on the page of the run (write_summary).
Standard library only, so it runs anywhere Python 3.8+ is installed.
"""
import json
import os
import re
import shutil
import sys
import zipfile
import zlib
from pathlib import Path

import autolist

ROOT = Path(__file__).resolve().parent.parent
CATALOGUE = ROOT / "catalogue" / "scripts.json"
WEBSITE = ROOT / "website"
SCRIPTS = ROOT / "scripts"
DRAFTS = ROOT / "drafts"
OUT = ROOT / "_site"

ESSENTIAL_SITE_FILES = ["index.html", "assets/css/app.css", "assets/js/app.js", "assets/js/highlight.js"]
TEXT_FIELDS = ("summary", "description")
LIST_FIELDS = ("tags", "requirements", "usage", "inputs", "outputs", "warnings")
ID_RE = re.compile(r"^[a-z0-9]+(-[a-z0-9]+)*$")
DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")

# Patterns that must never be published (errors) and ones worth a second look (warnings).
SECRET_ERRORS = [
    (re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----"), "private key"),
    (re.compile(r"\bgh[pousr]_[A-Za-z0-9]{36,}\b|\bgithub_pat_[A-Za-z0-9_]{50,}"), "GitHub token"),
    (re.compile(r"\bAKIA[0-9A-Z]{16}\b"), "AWS access key"),
    (re.compile(r"\bsk-[A-Za-z0-9_-]{32,}"), "API secret key"),
]
SECRET_WARNINGS = [
    (re.compile(r"(?i)\b(password|passwd|pwd|secret|api[_-]?key|token)\b\s*[:=]\s*['\"][^'\"]{4,}['\"]"), "hard-coded credential?"),
    (re.compile(r"\\\\[A-Za-z0-9_.-]+\\[A-Za-z0-9_$.-]+"), "network (UNC) path"),
    (re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}"), "e-mail address"),
]
# Office files also store who made them and where (only looked for inside .xlsx, .xlam, .docx, .zip...).
OFFICE_WARNINGS = [
    (re.compile(r"<x15ac:absPath\b"), "the folder it was saved in"),
    (re.compile(r"<(?:dc:creator|cp:lastModifiedBy)>\s*[^<\s]"), "the name of its author"),
]
TEXT_LIMIT = 5_000_000   # skip the secret scan on very large files

errors, warnings = [], []
left_off = []            # (what, why): incomplete scripts and files not shown on the site
to_fix = []              # mistakes in catalogue/scripts.json
privacy = []             # things that should perhaps not be public
doubles = []             # scripts that look like a second copy of another one


def err(msg):
    errors.append(msg)


def warn(msg):
    warnings.append(msg)


def leave_off(what, why):
    left_off.append((what, why))
    warn(f"left off the site: {what}: {why}")


def rel(f):
    return f.relative_to(ROOT).as_posix()


def own_folder(path):
    """scripts/<category>/<folder> for a script kept in its own folder, else None (loose file)."""
    parts = Path(path).parts
    return ROOT.joinpath(*parts[:3]) if len(parts) > 3 else None


def files_in(folder):
    return [f for f in sorted(folder.rglob("*")) if f.is_file() and not f.name.startswith(".")]


def fix_entry(sid, why):
    to_fix.append((sid, why))
    warn(f"catalogue entry '{sid}': {why}")


def bad_path(p):
    """Why p is not an acceptable path inside scripts/, or None."""
    if not isinstance(p, str) or not p:
        return "a path is empty"
    if p.startswith("/") or "\\" in p or ".." in Path(p).parts or not p.startswith("scripts/"):
        return f"'{p}' should look like scripts/<category>/<file>"
    return None


def load_catalogue():
    try:
        data = json.loads(CATALOGUE.read_text(encoding="utf-8"))
    except FileNotFoundError:
        err(f"missing {rel(CATALOGUE)}")
        return None
    except json.JSONDecodeError as e:
        err(f"{rel(CATALOGUE)} is not valid JSON, near line {e.lineno}: {e.msg}")
        return None
    for key, typ in (("title", str), ("repository", dict), ("categories", list), ("scripts", list)):
        if not isinstance(data.get(key) if isinstance(data, dict) else None, typ):
            err(f"catalogue: '{key}' is missing or is not a {typ.__name__}")
    if errors:
        return None
    for key in ("owner", "name", "branch"):
        if not isinstance(data["repository"].get(key), str) or not data["repository"].get(key):
            err(f"catalogue: repository.{key} is missing")
    ids = [c.get("id") if isinstance(c, dict) and c.get("label") else None for c in data["categories"]]
    if not all(isinstance(c, str) and ID_RE.match(c) for c in ids) or len(ids) != len(set(ids)):
        err("catalogue: every category needs its own 'id' (lowercase-with-dashes) and a 'label'")
    return data


def entry_problem(s, cat_ids, seen_ids, used):
    """Why an entry cannot be used at all, or None."""
    if not isinstance(s, dict):
        return "is not an { ... } entry"
    if not isinstance(s.get("id"), str) or not ID_RE.match(s["id"]):
        return "'id' is missing or is not lowercase-with-dashes"
    if s["id"] in seen_ids:
        return "the same 'id' is used twice"
    if not isinstance(s.get("name"), str) or not s["name"].strip():
        return "'name' is missing"
    if s.get("category") not in cat_ids:
        return f"unknown category '{s.get('category')}'"
    if bad_path(s.get("path")):
        return bad_path(s.get("path"))
    if ROOT / s["path"] in used:
        return f"{s['path']} already belongs to another entry"
    return None


def tidy_fields(s):
    """Give every optional field a usable value; report the ones that had to be corrected."""
    sid = s["id"]
    for field in LIST_FIELDS:
        value = s.setdefault(field, [])
        good = [x for x in value if isinstance(x, str) and x.strip()] if isinstance(value, list) else []
        if good != value:
            fix_entry(sid, f"'{field}' should be a list of texts")
            s[field] = good
    for field in TEXT_FIELDS:
        if not isinstance(s.setdefault(field, ""), str):
            fix_entry(sid, f"'{field}' should be a text")
            s[field] = ""
    for field in ("added", "created", "tested_on"):
        value = s.setdefault(field, None)
        if value is not None and not (isinstance(value, str) and (field == "tested_on" or DATE_RE.match(value))):
            fix_entry(sid, f"'{field}' should be " + ("a text" if field == "tested_on" else "a date like 2026-12-31"))
            s[field] = None
    s["example"] = s.get("example") is True
    for field in ("supporting_files", "versions"):
        kept = []
        for sf in s[field] if isinstance(s.setdefault(field, []), list) else [None]:
            why = "needs a path and a label" if not isinstance(sf, dict) or not sf.get("label") else bad_path(sf.get("path"))
            if why:
                fix_entry(sid, f"an item of '{field}': {why}")
                continue
            if sf.get("date") is not None and not DATE_RE.match(str(sf["date"])):
                fix_entry(sid, f"{sf['path']}: 'date' should look like 2026-12-31")
                sf["date"] = None
            kept.append(sf)
        s[field] = kept


def new_scripts(s, folder):
    """Script files at the top of the entry's folder that the entry does not mention."""
    listed = {s["path"]} | {sf["path"] for sf in s["supporting_files"] + s["versions"]}
    return [f for f in files_in(folder) if autolist.is_script(f) and f.parent == folder and rel(f) not in listed] \
        if folder and folder.is_dir() else []


def moved_script(s, mentioned):
    """The entry's file, found at another place in scripts/ that no entry mentions; or None."""
    same = [f for f in files_in(SCRIPTS) if f.name == Path(s["path"]).name
            and rel(f) not in mentioned and "versions" not in f.relative_to(SCRIPTS).parts]
    return same[0] if len(same) == 1 else None


def publish_entry(s, used, closed, mentioned):
    """Complete a valid entry from the files on disk. False when the script is left off."""
    sid, folder = s["id"], own_folder(s["path"])
    main = ROOT / s["path"]
    if not main.is_file():
        new = new_scripts(s, folder)
        if len(new) == 1:
            main = new[0]
            fix_entry(sid, f"{s['path']} is gone; {rel(main)} is shown instead. Update 'path'")
        elif new:
            fix_entry(sid, f"{s['path']} is gone and its folder holds several new scripts. Entry ignored")
            return False                # the folder stays open: it is listed from its files
        elif moved_script(s, mentioned):
            main = moved_script(s, mentioned)
            folder = own_folder(rel(main))
            fix_entry(sid, f"{s['path']} was moved to {rel(main)}. Update 'path'")
        else:
            leave_off(s["name"], f"its file {s['path']} is missing (deleted or renamed)")
    if folder:
        closed.add(folder)
    if not main.is_file():
        return False
    s["path"], s["extension"] = rel(main), main.suffix
    if not isinstance(s.get("language"), str) or not s["language"]:
        s["language"] = autolist.KINDS.get(main.suffix.lower(), ("Script",))[0]
    used.add(main)

    missing = [Path(sf["path"]).name for sf in s["supporting_files"] if not (ROOT / sf["path"]).is_file()]
    for field in ("supporting_files", "versions"):
        kept = []
        for sf in s[field]:
            f = ROOT / sf["path"]
            if not f.is_file():
                if field == "versions":
                    fix_entry(sid, f"old version {sf['path']} is gone; its tab is left out")
            elif f in used:
                fix_entry(sid, f"{sf['path']} is listed twice")
            else:
                used.add(f)
                kept.append(sf)
        s[field] = kept
    if missing:
        leave_off(s["name"], "a file it needs is missing: " + ", ".join(missing))
        return False
    if autolist.is_empty(main):
        leave_off(s["name"], f"{main.name} is empty")
        return False

    if folder:          # files added next to the script since it was described
        extra = [f for f in files_in(folder) if f not in used]
        support, versions = autolist.side_files(extra, folder, rel)
        s["supporting_files"] += support
        s["versions"] += versions
        used.update(extra)
        for f in extra:
            warn(f"{sid}: extra file not described in the catalogue: {rel(f)}")
    for field in ("requirements", "tested_on"):
        if not s[field]:
            warn(f"{sid}: '{field}' not documented")
    return True


def read_shelf():
    """The catalogue as it will be published: what the files allow, plus undescribed scripts."""
    data = load_catalogue()
    if errors:
        return None
    cat_ids = [c["id"] for c in data["categories"]]
    seen_ids, used = set(), set()
    closed = set()       # folders already dealt with: their other files are not listed separately
    mentioned = {x["path"] for s in data["scripts"] if isinstance(s, dict)
                 for x in [s] + sum((s[k] for k in ("supporting_files", "versions") if isinstance(s.get(k), list)), [])
                 if isinstance(x, dict) and isinstance(x.get("path"), str)}
    published = []
    for i, s in enumerate(data["scripts"], 1):
        why = entry_problem(s, cat_ids, seen_ids, used)
        if why:          # not used: the script itself is still listed, from its file
            fix_entry(s.get("id") or f"number {i}" if isinstance(s, dict) else f"number {i}", why + ". Entry ignored")
            continue
        seen_ids.add(s["id"])
        tidy_fields(s)
        if publish_entry(s, used, closed, mentioned):
            published.append(s)

    published += list_undescribed(cat_ids, seen_ids, used, closed)
    for s in published:
        if bundle_files(s):
            s["bundle"] = f"downloads/{s['id']}.zip"
    data["scripts"] = published
    used_cats = {s["category"] for s in published}
    if "other" in used_cats and "other" not in cat_ids:
        data["categories"].append({"id": "other", "label": "Other"})
    return data


def list_undescribed(cat_ids, taken_ids, used, closed):
    """Entries for the scripts that are in scripts/ but not in the catalogue."""
    groups = {}          # one script per folder, or per loose file
    for f in files_in(SCRIPTS):
        folder = own_folder(rel(f))
        if f not in used and folder not in closed:
            groups.setdefault(folder or f, []).append(f)
    names_used = {f.name.lower() for f in used}
    taken, found = set(taken_ids), []
    for key, files in groups.items():
        main = autolist.pick_main(files, key if key.is_dir() else key.parent)
        if main is None:
            if any(autolist.is_script(f) for f in files):
                leave_off(rel(key), "the file is empty")
            elif all(f.suffix.lower() == ".zip" for f in files):
                leave_off(rel(key), "ZIP files are not listed. Unpack it and upload the folder instead")
            elif any(f.suffix.lower() != ".md" for f in files):
                leave_off(rel(key), "no known script ending (" + " ".join(list(autolist.KINDS)[:7]) + " ...)")
            continue
        support, versions = autolist.side_files([f for f in files if f != main], key, rel) if key.is_dir() else ([], [])
        top = Path(rel(main)).parts[1]
        category = top if top in cat_ids else autolist.KINDS[main.suffix.lower()][1]
        if category not in cat_ids:
            category = "other"
        entry = autolist.make_entry(main, support, versions, category, taken, rel,
                                    key.name if key.is_dir() else main.stem)
        taken.add(entry["id"])
        found.append(entry)
        warn(f"{entry['id']}: not in the catalogue, listed from the file itself: {rel(main)}")
        if main.name.lower() in names_used:
            doubles.append(f"{rel(main)}: another script has the same file name. If this is an update of it, "
                           "upload it into that script's folder and delete this one")
            warn(doubles[-1])
        names_used.add(main.name.lower())
    return found


def scan_archive(f):
    """Same check inside a ZIP or a modern Office file. Compiled parts (VBA modules) cannot be read."""
    try:
        with zipfile.ZipFile(f) as z:
            parts = [i for i in z.infolist() if not i.is_dir() and i.file_size <= TEXT_LIMIT][:2000]
            texts = [(i.filename, z.read(i)) for i in parts if not i.flag_bits & 1]     # not password-protected ones
    except (zipfile.BadZipFile, NotImplementedError, OSError, RuntimeError, ValueError, zlib.error):
        privacy.append(f"{rel(f)}: could not be opened to check it")
        return
    for name, raw in texts:
        if b"\0" in raw:
            continue
        text = raw.decode("utf-8", errors="replace")
        for rx, what in SECRET_ERRORS:
            if rx.search(text):
                err(f"{rel(f)}, inside it {name}: looks like a {what}. It is already public on GitHub: "
                    "cancel that key where it was created, then remove it from the file")
        for rx, what in SECRET_WARNINGS + OFFICE_WARNINGS:
            if rx.search(text):
                privacy.append(f"{rel(f)}, inside it {name}: {what}")
                warn(privacy[-1] + ", check that it may be public")


def scan_secrets():
    """Everything in the repository is public, drafts included: look for things that should not be."""
    for f in files_in(SCRIPTS) + (files_in(DRAFTS) if DRAFTS.is_dir() else []):
        if zipfile.is_zipfile(f):
            scan_archive(f)
            continue
        if f.stat().st_size > TEXT_LIMIT:
            continue
        for n, line in enumerate(autolist.read_text(f).splitlines(), 1):
            for rx, what in SECRET_ERRORS:
                if rx.search(line):
                    err(f"{rel(f)}, line {n}: looks like a {what}. It is already public on GitHub: "
                        "cancel that key where it was created, then remove it from the file")
            for rx, what in SECRET_WARNINGS:
                if rx.search(line):
                    privacy.append(f"{rel(f)}, line {n}: {what}")
                    warn(f"{rel(f)}, line {n}: {what}, check that it may be public")


def bundle_files(s):
    """Files that belong together (no old versions), when a script is made of several; else []."""
    folder = own_folder(s["path"])
    files = [ROOT / f["path"] for f in [s] + s["supporting_files"]]
    return files if folder and len(files) > 1 and all(folder in f.parents for f in files) else []


def write_bundle(s):
    """One ZIP with the script's files, in the same folders as in the repository."""
    out = OUT / s["bundle"]
    out.parent.mkdir(parents=True, exist_ok=True)
    folder = own_folder(s["path"])
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        for f in bundle_files(s):
            z.write(f, f"{folder.name}/{f.relative_to(folder).as_posix()}")


def build(data):
    missing = [p for p in ESSENTIAL_SITE_FILES if not (WEBSITE / p).is_file()]
    for p in missing:
        err(f"missing website/{p}")
    if errors:
        return
    if OUT.exists():
        shutil.rmtree(OUT)
    shutil.copytree(WEBSITE, OUT)
    (OUT / "catalogue").mkdir()
    (OUT / "catalogue" / "scripts.json").write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    for s in data["scripts"]:
        if "bundle" in s:
            write_bundle(s)
    for s in data["scripts"]:           # only what is shown is published
        for p in [s["path"]] + [f["path"] for f in s["supporting_files"] + s["versions"]]:
            (OUT / p).parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(ROOT / p, OUT / p)


def write_summary(data):
    """Short report on the page of the GitHub Actions run."""
    target = os.environ.get("GITHUB_STEP_SUMMARY")
    if not target:
        return
    shown = data["scripts"] if data and not errors else []
    title = "The site was NOT updated" if errors else f"{len(shown)} scripts on the shelf"
    sections = [
        ("Why", errors),
        ("Left off the site", [f"**{what}**: {why}" for what, why in left_off]),
        ("Possibly there twice", doubles),
        ("Check that this may be public", privacy),
        ("To correct in catalogue/scripts.json", [f"**{sid}**: {why}" for sid, why in to_fix]),
        ("Listed without a full description", [f"{s['name']} (`{s['path']}`)" for s in shown if s.get("auto")]),
    ]
    lines = [f"## {title}", ""]
    for heading, items in sections:
        if items:
            lines += [f"### {heading}", ""] + [f"- {x}" for x in items[:30]]
            lines += [f"- ... and {len(items) - 30} more"] if len(items) > 30 else []
            lines.append("")
    with open(target, "a", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")


def main():
    check_only = "--check" in sys.argv[1:]
    data = read_shelf()
    scan_secrets()
    if not check_only and not errors:
        build(data)

    write_summary(data)
    for w in warnings:
        print(f"warning: {w}")
    for e in errors:
        print(f"ERROR:   {e}")
    if errors:
        print(f"\n{len(errors)} error(s): nothing built.")
        return 1
    n = len(data["scripts"]) if data else 0
    done = "catalogue valid" if check_only else f"site built in {OUT.relative_to(ROOT)}/"
    print(f"\nOK: {n} script(s), {len(warnings)} warning(s), {done}.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
