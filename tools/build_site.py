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

Errors stop the build. Warnings are printed but do not stop it.
Standard library only, so it runs anywhere Python 3.8+ is installed.
"""
import json
import os
import re
import shutil
import sys
from pathlib import Path

import autolist

ROOT = Path(__file__).resolve().parent.parent
CATALOGUE = ROOT / "catalogue" / "scripts.json"
WEBSITE = ROOT / "website"
SCRIPTS = ROOT / "scripts"
OUT = ROOT / "_site"

ESSENTIAL_SITE_FILES = ["index.html", "assets/css/app.css", "assets/js/app.js", "assets/js/highlight.js"]
REQUIRED_FIELDS = {
    "id": str, "name": str, "category": str, "language": str, "summary": str,
    "description": str, "tags": list, "path": str, "extension": str,
    "supporting_files": list, "requirements": list, "usage": list, "inputs": list,
    "outputs": list, "warnings": list, "example": bool, "added": str,
}
OPTIONAL_NULLABLE = {"tested_on": str, "created": str}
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
TEXT_LIMIT = 5_000_000   # skip the secret scan on very large files

errors, warnings = [], []
left_off = []            # (what, why): incomplete scripts and files not shown on the site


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


def safe_rel_path(p, field, sid, missing_ok=False):
    """Repo-relative path inside scripts/, existing, no '..' or absolute paths.
    With missing_ok, a file that does not exist returns False (not an error)."""
    if not isinstance(p, str) or not p:
        err(f"{sid}: {field} is empty")
        return None
    if p.startswith(("/", "\\")) or re.match(r"^[A-Za-z]:", p) or ".." in Path(p).parts or "\\" in p:
        err(f"{sid}: {field} must be a relative path with '/' separators: {p}")
        return None
    if not p.startswith("scripts/"):
        err(f"{sid}: {field} must be inside scripts/: {p}")
        return None
    full = ROOT / p
    if not full.is_file():
        if missing_ok:
            return False
        err(f"{sid}: {field} not found: {p}")
        return None
    return full


def validate_catalogue():
    try:
        data = json.loads(CATALOGUE.read_text(encoding="utf-8"))
    except FileNotFoundError:
        err(f"missing {CATALOGUE.relative_to(ROOT)}")
        return None
    except json.JSONDecodeError as e:
        err(f"catalogue is not valid JSON: {e}")
        return None

    for key in ("title", "repository", "categories", "scripts"):
        if key not in data:
            err(f"catalogue: missing top-level '{key}'")
    if errors:
        return None
    repo = data["repository"]
    for key in ("owner", "name", "branch"):
        if not isinstance(repo.get(key), str) or not repo.get(key):
            err(f"catalogue: repository.{key} missing")

    cat_ids = []
    for c in data["categories"]:
        if not isinstance(c, dict) or not ID_RE.match(str(c.get("id", ""))) or not c.get("label"):
            err(f"catalogue: bad category entry {c!r}")
            continue
        cat_ids.append(c["id"])
    if len(cat_ids) != len(set(cat_ids)):
        err("catalogue: duplicate category id")

    seen_ids, seen_paths, used = set(), set(), set()
    closed = set()       # folders already dealt with: their other files are not listed separately
    published = []
    for i, s in enumerate(data["scripts"]):
        sid = s.get("id", f"#{i}") if isinstance(s, dict) else f"#{i}"
        if not isinstance(s, dict):
            err(f"script {sid}: not an object")
            continue
        for field, typ in REQUIRED_FIELDS.items():
            if field not in s:
                err(f"{sid}: missing field '{field}'")
            elif not isinstance(s[field], typ):
                err(f"{sid}: '{field}' should be {typ.__name__}")
        for field, typ in OPTIONAL_NULLABLE.items():
            if s.get(field) is not None and not isinstance(s[field], typ):
                err(f"{sid}: '{field}' should be {typ.__name__} or null")
        for field in ("tags", "requirements", "usage", "inputs", "outputs", "warnings"):
            if isinstance(s.get(field), list) and not all(isinstance(x, str) and x.strip() for x in s[field]):
                err(f"{sid}: '{field}' must contain non-empty strings only")
        if not ID_RE.match(str(s.get("id", ""))):
            err(f"{sid}: id must be lowercase-with-dashes")
        if sid in seen_ids:
            err(f"{sid}: duplicate id")
        seen_ids.add(sid)
        if s.get("category") not in cat_ids:
            err(f"{sid}: unknown category '{s.get('category')}'")
        for field in ("added", "created"):
            if s.get(field) is not None and not DATE_RE.match(str(s[field])):
                err(f"{sid}: '{field}' must be YYYY-MM-DD")

        if not isinstance(s.get("path"), str) or not all(isinstance(s.get(k, []), list) for k in ("supporting_files", "versions")):
            err(f"{sid}: bad 'path', 'supporting_files' or 'versions'")
            continue
        folder = own_folder(s["path"])
        full = safe_rel_path(s["path"], "path", sid, missing_ok=True)
        if full is None:
            continue
        declared = {sf.get("path") for k in ("supporting_files", "versions") for sf in s.get(k, []) if isinstance(sf, dict)}
        if full is False:
            # the main file was renamed or replaced: keep the description if the new file is obvious
            new = [f for f in files_in(folder) if autolist.is_script(f) and f.parent == folder and rel(f) not in declared] \
                if folder and folder.is_dir() else []
            if len(new) == 1:
                full = new[0]
                warn(f"{sid}: {s['path']} is gone, using {rel(full)} instead; update 'path' in the catalogue when convenient")
                s["path"], s["extension"] = rel(full), full.suffix
            else:
                if new:
                    warn(f"{sid}: {s['path']} is gone and its folder holds several new files; listed from the files instead")
                else:
                    leave_off(s.get("name", sid), f"its file {s['path']} is missing (deleted or renamed)")
                    if folder:
                        closed.add(folder)
                continue
        if folder:
            closed.add(folder)
        if s["path"] in seen_paths:
            err(f"{sid}: path used by another entry: {s['path']}")
        seen_paths.add(s["path"])
        used.add(full)
        if s.get("extension") and not s["path"].lower().endswith(s["extension"].lower()):
            err(f"{sid}: extension '{s['extension']}' does not match {s['path']}")

        missing = []
        for field in ("supporting_files", "versions"):
            kept = []
            for j, sf in enumerate(s.get(field, [])):
                if not isinstance(sf, dict) or not sf.get("label"):
                    err(f"{sid}: {field}[{j}] needs a path and a label")
                    continue
                if sf.get("date") is not None and not DATE_RE.match(str(sf["date"])):
                    err(f"{sid}: {field}[{j}].date must be YYYY-MM-DD")
                f = safe_rel_path(sf.get("path"), f"{field}[{j}]", sid, missing_ok=True)
                if f is False and field == "versions":
                    warn(f"{sid}: old version {sf['path']} is gone; its tab is left out")
                elif f is False:
                    missing.append(sf["path"].split("/")[-1])
                elif f:
                    if f in used:
                        err(f"{sid}: {sf['path']} is listed twice")
                    used.add(f)
                    kept.append(sf)
            s[field] = kept
        if missing:
            leave_off(s.get("name", sid), "a file it needs is missing: " + ", ".join(missing))
            continue
        if autolist.is_empty(full):
            leave_off(s.get("name", sid), f"{full.name} is empty")
            continue
        if folder:      # files added next to the script since it was described
            extra = [f for f in files_in(folder) if f not in used]
            support, versions = autolist.side_files(extra, folder, rel)
            s["supporting_files"] += support
            s["versions"] += versions
            used.update(extra)
            for f in extra:
                warn(f"{sid}: extra file not described in the catalogue: {rel(f)}")
        published.append(s)
        if not s.get("requirements"):
            warn(f"{sid}: no requirements documented")
        if not s.get("tested_on"):
            warn(f"{sid}: 'tested_on' not documented")

    published += list_undescribed(cat_ids, seen_ids, used, closed)
    data["scripts"] = published
    used_cats = {s.get("category") for s in published}
    if "other" in used_cats and "other" not in cat_ids:
        data["categories"].append({"id": "other", "label": "Other"})
    for c in cat_ids:
        if c not in used_cats:
            warn(f"category '{c}' has no scripts (hidden on the site)")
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
        main = key if key.is_file() and autolist.is_script(key) else autolist.pick_main(files)
        if main is None:
            if any(f.suffix.lower() != ".md" for f in files):
                leave_off(rel(key), "no known script ending (" + " ".join(list(autolist.KINDS)[:7]) + " ...)")
            continue
        if autolist.is_empty(main):
            leave_off(rel(main), "the file is empty")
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
            warn(f"{entry['id']}: another script has the same file name ({main.name}); is this an update of it?")
    return found


def scan_secrets():
    for f in sorted(SCRIPTS.rglob("*")):
        if not f.is_file() or f.stat().st_size > TEXT_LIMIT:
            continue
        try:
            text = autolist.read_text(f)
        except OSError:
            continue
        rel = f.relative_to(ROOT).as_posix()
        for n, line in enumerate(text.splitlines(), 1):
            for rx, what in SECRET_ERRORS:
                if rx.search(line):
                    err(f"{rel}:{n}: looks like a {what}; remove it before publishing")
            for rx, what in SECRET_WARNINGS:
                if rx.search(line):
                    warn(f"{rel}:{n}: {what}, check before publishing")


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
    for s in data["scripts"]:           # only what is shown is published
        for p in [s["path"]] + [f["path"] for f in s["supporting_files"] + s["versions"]]:
            (OUT / p).parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(ROOT / p, OUT / p)


def write_summary(data):
    """Short report on the page of the GitHub Actions run."""
    target = os.environ.get("GITHUB_STEP_SUMMARY")
    if not target:
        return
    lines = []
    if errors:
        lines += ["## The site was NOT updated", ""] + [f"- {e}" for e in errors] + [""]
    elif data:
        lines += [f"## {len(data['scripts'])} scripts on the shelf", ""]
    if left_off:
        lines += ["### Left off the site", ""] + [f"- **{what}**: {why}" for what, why in left_off] + [""]
    auto = [s for s in (data or {}).get("scripts", []) if isinstance(s, dict) and s.get("auto")]
    if auto:
        lines += ["### Listed without a full description", ""] + [f"- {s['name']} (`{s['path']}`)" for s in auto] + [""]
    with open(target, "a", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")


def main():
    check_only = "--check" in sys.argv[1:]
    data = validate_catalogue()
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
