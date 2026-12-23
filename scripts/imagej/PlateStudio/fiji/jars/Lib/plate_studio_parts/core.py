"""Pure functions (no Fiji, no window): files, filtering, channels, wells, names, ranges,
zoom and pan of the built-in image viewer."""

import codecs
import os
import re


# ========================================
#  Core functions (no GUI): files, filtering, grouping channels, naming
# ========================================
def parse_terms(text):
    """'w1, A01 ,' -> ['w1', 'A01']"""
    return [t.strip() for t in text.split(",") if t.strip()]


def norm(path):
    return os.path.normcase(os.path.abspath(path))


def is_inside(child, parent):
    """True if folder child is parent itself or somewhere below it."""
    c, p = norm(child), norm(parent)
    return c == p or c.startswith(p.rstrip(os.sep) + os.sep)


def is_export_folder(files):
    """A folder holding an export log was written by this tool."""
    return any(f.startswith("export_log_") and f.endswith(".txt") for f in files)


def logged_exports(folder, files):
    """Normalised paths of the images listed in the export logs of this folder (the
    'exported as' column, relative to the folder). An unreadable log lists nothing."""
    exported = set()
    for name in files:
        if not is_export_folder([name]):
            continue
        try:
            f = codecs.open(os.path.join(folder, name), "r", "utf-8")
            try:
                lines = f.read().split("\n")
            finally:
                f.close()
        except (IOError, OSError, UnicodeError):
            continue
        in_table = False
        for line in lines:
            cols = line.rstrip("\r").split("\t")
            if cols[:2] == ["source", "exported as"]:
                in_table = True
            elif in_table and len(cols) < 2:       # blank line: end of the table
                break
            elif in_table:
                exported.add(norm(os.path.join(folder, cols[1])))
    return exported


def list_images(root, recursive, extensions, skip=()):
    """All image files under root with one of the given extensions, sorted.
    Subfolders in skip, and subfolders this tool exported to (they hold an export log),
    are left out with everything below them, so exports are never re-imported.
    The folder opened (root) is never skipped as a whole, as that would hide the
    original images: only the files its export logs list are left out.
    Returns (files, skipped folders)."""
    exts = set("." + e.lower().lstrip(".") for e in parse_terms(extensions))
    skip = set(norm(d) for d in skip if d)
    found, skipped = [], []
    exported = logged_exports(root, sorted(os.listdir(root)))
    if recursive:
        for folder, subfolders, files in os.walk(root):
            if folder != root and (norm(folder) in skip or is_export_folder(files)):
                skipped.append(folder)
                del subfolders[:]
                continue
            subfolders.sort()
            for name in sorted(files):
                if not name.startswith(".") and os.path.splitext(name)[1].lower() in exts:
                    found.append(os.path.join(folder, name))
    else:
        for name in sorted(os.listdir(root)):
            path = os.path.join(root, name)
            if (os.path.isfile(path) and not name.startswith(".")
                    and os.path.splitext(name)[1].lower() in exts):
                found.append(path)
    if exported:
        found = [p for p in found if norm(p) not in exported]
    return found, skipped


def holds_originals(folder, originals):
    """True if one of the original images (normalised paths) is in folder or below it."""
    inside = norm(folder).rstrip(os.sep) + os.sep
    return any(p.startswith(inside) for p in originals)


def filter_paths(paths, root, exclude):
    """Leave out paths whose relative path (folders + name) contains one of the
    comma-separated exclude terms. Not case-sensitive."""
    exc = [t.lower() for t in parse_terms(exclude)]
    return [p for p in paths if not any(t in os.path.relpath(p, root).lower() for t in exc)]


def find_term(text, term):
    """Position of the last occurrence of term in text (both lowercase), or -1.
    A number in the term is matched whole: 'd0' is not found in 'D01' (a well) and
    'd1' not in 'd10', so terms don't need a closing dot to be safe."""
    k = text.rfind(term)
    while k >= 0:
        before = text[k - 1] if k > 0 else ""
        after = text[k + len(term)] if k + len(term) < len(text) else ""
        if not (term[-1].isdigit() and after.isdigit()) and \
                not (term[0].isdigit() and before.isdigit()):
            return k
        k = text.rfind(term, 0, k + len(term) - 1)
    return -1


def find_term_outside_well(rel, masked_low, t):
    """(position of term t in rel, found outside the well?): outside the well + field
    part first; if not found there, anywhere (numbers still matched whole), which a
    match outside the well always beats (see group_by_channel). (-1, False) if absent."""
    k = find_term(masked_low, t)
    if k >= 0:
        return k, True
    return find_term(rel.lower(), t), False


# Unique ID MetaXpress writes right after the channel ('w1' + 'A74BD9AD-88FB-...'):
# a full GUID, or its 12 or 32 character form (which must hold a letter, so that a
# date or a counter is never taken for an ID)
_HEX = "[0-9A-Fa-f]"
UNIQUE_ID = (r"(?:%s{8}(?:-%s{4}){3}-%s{12}|(?=[0-9]*[A-Fa-f])(?:%s{32}|%s{12}))(?![A-Za-z0-9])"
             % ((_HEX,) * 5))


def strip_unique_id(rel, terms):
    """rel without the unique ID that directly follows one of the channel terms, else
    rel unchanged. The ID differs for every file, so with it no two channels of a
    field would share an image set; and an ID starting with a digit ('w1' + '3F2...')
    would hide the term from find_term (numbers matched whole)."""
    folder, base = os.path.split(rel)
    for t in terms:
        if t and t[-1].isdigit():
            m = re.search(r"(?<![A-Za-z0-9])" + re.escape(t) + UNIQUE_ID, base, re.IGNORECASE)
            if m:
                return os.path.join(folder, base[:m.start() + len(t)] + base[m.end():])
    return rel


def group_by_channel(paths, root, terms):
    """Sort files into image sets (one file per channel).

    terms[c] is channel c's 'file name contains' text, or None for an inactive
    channel. A file belongs to channel c when its relative path contains the term
    (last occurrence, not case-sensitive, numbers matched whole: see find_term),
    outside the well + field part of the name (mask_well). Its
    set key is the relative path with the term replaced by '*', so A07f00d0.tif
    (term 'd0') and A07f00d1.tif (term 'd1') both get key A07f00*.tif and land in
    the same set. A unique ID after the term (MetaXpress) is left out of the key.
    An empty term ('') takes every file as is (single-channel use).
    A file whose name contains the terms of several channels goes to the channel
    whose term is outside the well part, then to the longest (most specific) term:
    'GFP_bright' wins over 'GFP'. The well is chosen so that it is not one of the
    terms when the name holds another well-like token (Fiji's 'C1-B3_s1.tif').

    Returns (sets, conflicts): sets = {key: {channel: path}}; conflicts lists files
    that landed on a key + channel already taken, or that match two channels with
    equally specific terms (too-vague terms)."""
    sets, conflicts = {}, []
    avoid = set(t.lower() for t in terms if t)
    for p in paths:
        name = os.path.relpath(p, root)
        rel = strip_unique_id(name, terms)
        low = mask_well(rel, avoid).lower()    # never match inside the well / field part
        found = []                          # (outside the well?, term length, channel, key)
        for c, term in enumerate(terms):
            if term is None:
                continue
            t = term.lower()
            if t:
                k, outside = find_term_outside_well(rel, low, t)
                if k < 0:
                    continue
                found.append((outside, len(t), c, rel[:k] + "*" + rel[k + len(t):]))
            else:
                found.append((True, 0, c, rel))
        if not found:
            continue
        best = max((o, n) for o, n, c, key in found)
        top = [(c, key) for o, n, c, key in found if (o, n) == best]
        c, key = top[0]
        if len(top) > 1:                            # e.g. two channels with the same term
            conflicts.append(name)
            continue
        channels = sets.setdefault(key, {})
        if c in channels:
            conflicts.append(name)
        else:
            channels[c] = p
    return sets, conflicts


# Wells in file names. Row letters are capitals A-P (as every plate reader writes
# them), so lowercase tokens such as '_b2', '_f01' or '_d1' are never taken for wells.
WELL_RE = re.compile(r"(?:^|[^A-Za-z0-9])([A-P])(\d{1,2})(?![0-9])")         # A01, B3
OPERA_RE = re.compile(r"(?:^|[^A-Za-z0-9])r(\d{2})c(\d{2})f(\d{2})")         # r02c03f01
INCELL_RE = re.compile(r"(?:^|[^A-Za-z0-9])([A-P]) - (\d{1,2})(?:\(fld (\d+))?")   # B - 3(fld 2
FIELD_RE = re.compile(r"^(?:[fF]|_f|_[sS])(\d+)")                         # f02 / _f02 / _s2


def well_name(row, col):
    """(row 1-16, column 1-24) -> 'B03', or None outside a 384-well plate."""
    if 1 <= row <= 16 and 1 <= col <= 24:
        return "%s%02d" % (chr(64 + row), col)
    return None


def find_well(text, avoid=()):
    """(well, field, start, end) of the well (+ field) written in text, or None.
    start:end is the part of text that names them (e.g. 'A01f00', 'r02c03f01').
    avoid: channel terms (lowercase). A well-like token equal to one of them, or
    Fiji's channel prefix at the start ('C1-...'), is not taken for the well when the
    name holds another candidate."""
    m = OPERA_RE.search(text)
    if m and well_name(int(m.group(1)), int(m.group(2))):
        return well_name(int(m.group(1)), int(m.group(2))), m.group(3), m.start(1) - 1, m.end()
    m = INCELL_RE.search(text)
    if m and well_name(ord(m.group(1)) - 64, int(m.group(2))):
        return well_name(ord(m.group(1)) - 64, int(m.group(2))), m.group(3), m.start(1), m.end()
    found = [m for m in WELL_RE.finditer(text) if well_name(ord(m.group(1)) - 64, int(m.group(2)))]
    fiji_prefix = lambda m: (m.start(1) == 0 and m.group(1) == "C"
                             and text[m.end():m.end() + 1] == "-")
    is_term = lambda m: (m.group(1) + m.group(2)).lower() in avoid
    for not_a_well in (fiji_prefix, is_term):        # each only if another candidate is left
        found = [m for m in found if not not_a_well(m)] or found
    if found:
        m = ([f for f in found if len(f.group(2)) == 2] or found)[0]
        f = FIELD_RE.match(text[m.end():])
        return (well_name(ord(m.group(1)) - 64, int(m.group(2))), (f.group(1) if f else None),
                m.start(1), m.end() + (f.end() if f else 0))
    return None


def parse_well(key):
    """Well and field of an image set: 'P_A01f02*.tif' -> ('A01', '02').
    Understands CX7 / MetaXpress / Incucyte names (A01, B3, field 'f02' or '_s2'
    right after the well), Opera / Operetta (r02c03f01 -> B03, field 01) and
    IN Cell ('B - 3(fld 2'). A zero-padded well (A01) wins over a short one (A1)
    in the same name. (None, None) when the name holds no well."""
    for text in (os.path.basename(key), key):
        w = find_well(text)
        if w:
            return w[0], w[1]
    return None, None


def mask_well(rel, avoid=()):
    """rel with its well + field part blanked out (same length, so positions still
    match rel): a channel term is never found inside 'D01' or 'f00'. Only the file
    name is blanked: a well written only in a folder name (A01/img_d0.tif) is left
    as is (the whole-number rule of find_term still keeps 'd0' out of 'D01')."""
    base = os.path.basename(rel)
    w = find_well(base, avoid)
    if not w:
        return rel
    off = len(rel) - len(base)
    start, end = off + max(0, w[2]), off + w[3]
    return rel[:start] + "\x00" * (end - start) + rel[end:]




def detect_terms(paths, root, max_terms=7):
    """Channel markers read from the file names, e.g. ['d0', 'd1', 'd2'] for CX7 files
    '..._A01f00d0.TIFF'. Files of one well + field (same folder) are compared with the
    well, field and file type left out; a part that differs between them is a
    candidate. It is a channel marker only if it takes 2 to max_terms values, each
    seen in several fields, that cover nearly all files (time points, planes or
    unique IDs take many values and are refused). 'w1A74BD...' (MetaXpress with an ID) is reduced to 'w1'. Parts that
    always vary together ('DAPI - DAPI') count as one. Refuses to guess: [] when no
    part, or more than one, qualifies."""
    groups = {}
    for p in paths:
        rel = os.path.relpath(p, root)
        base = os.path.basename(rel)
        w = find_well(base)
        if not w:
            continue
        name = os.path.splitext(mask_well(base))[0]       # file type is not a channel
        toks = re.findall(r"[A-Za-z0-9]+|[^A-Za-z0-9]+", name)
        groups.setdefault((os.path.dirname(rel), w[0], w[1], len(toks)), []).append(toks)
    stats = {}             # (tokens, position) -> {"files": [values], "groups": [value sets]}
    for files in groups.values():
        if len(files) < 2:
            continue
        for i in range(len(files[0])):
            values = [t[i] for t in files]
            if len(set(v.lower() for v in values)) > 1 and not any("\x00" in v for v in values):
                st = stats.setdefault((len(files[0]), i), {"files": [], "groups": []})
                st["files"].extend(values)
                st["groups"].append(set(values))
    chosen = []
    for key in sorted(stats):
        reducers = [lambda v: v]
        vals = stats[key]["files"]
        if len([v for v in vals if len(prefix_marker(v)) < len(v)]) * 2 > len(vals):
            reducers += [prefix_marker, lambda v: prefix_marker(v, 1)]   # mostly 'w1' + an ID
        best = None                    # the reading with the fewest markers wins
        for reduce_ in reducers:       # ('w10' read from 'w1' + an ID starting with 0)
            per_group = [set(reduce_(v).lower() for v in g) for g in stats[key]["groups"]]
            seen = {}                            # counted without capitals: d0 = D0
            for g in per_group:
                for v in g:
                    seen[v] = seen.get(v, 0) + 1
            top = max(seen.values())
            kept = [v for v, n in seen.items() if n * 2 >= top and v.strip(" ._-")]
            files = tuple(reduce_(v) for v in stats[key]["files"])
            covered = len([v for v in files if v.lower() in kept]) >= 0.9 * len(files)
            if (2 <= len(kept) <= max_terms and covered and (len(per_group) < 2 or top >= 2)
                    and (best is None or len(kept) < len(best[1]))):
                spelling = {}                    # each marker as most files write it
                for v in files:
                    spelling.setdefault(v.lower(), {})
                    spelling[v.lower()][v] = spelling[v.lower()].get(v, 0) + 1
                best = (tuple(v.lower() for v in files),
                        [max(spelling[v], key=lambda x: (spelling[v][x], x)) for v in kept])
        if best is not None and not any(best[0] == f for f, _ in chosen):   # same part twice
            chosen.append(best)
    if len(chosen) != 1:
        return []
    natural = lambda v: [int(x) if x.isdigit() else x.lower() for x in re.split(r"(\d+)", v)]
    return sorted(chosen[0][1], key=natural)


def prefix_marker(value, digits=None):
    """Letters + number at the start of value ('w1A74BD9AD88FB' -> 'w1'), else value.
    digits=1 keeps one digit only, for an ID that starts with digits ('w13F2...' -> 'w1')."""
    m = re.match(r"^[A-Za-z]+\d+", value)
    if not m:
        return value
    letters = len(m.group(0).rstrip("0123456789"))
    return m.group(0)[:letters + digits] if digits else m.group(0)


def set_problems(keys, sets, key_well, key_field, names):
    """What looks wrong once files are sorted into sets (for Setup's message line):
    - a field split into fragments: several sets for one folder + well + field, one
      of them missing a channel (what a term matching the well name gives; complete
      sets such as time points or z planes are fine);
    - a channel missing from some sets (but not all).
    names: {channel: name} of the active channels. Returns sentences, worst first."""
    problems = []
    per_field = {}
    for k in keys:
        if key_well.get(k):
            per_field.setdefault((os.path.dirname(k), key_well[k], key_field.get(k)), []).append(k)
    split_fields = sorted(wf[1:] for wf, ks in per_field.items()
                          if len(ks) > 1 and any(c not in sets[k] for k in ks for c in names))
    if split_fields:
        w, f = split_fields[0]
        problems.append("%d field(s) split into several image sets (e.g. %s%s): a channel term "
                        "also matches another part of some file names"
                        % (len(split_fields), w, " f" + f if f else ""))
    for c in sorted(names):
        missing = [k for k in keys if c not in sets[k]]
        if missing and len(missing) < len(keys):
            ex = ", ".join("%s%s" % (key_well.get(k) or os.path.basename(k),
                                     " f" + key_field[k] if key_field.get(k) else "")
                           for k in missing[:3])
            problems.append("%s missing in %d set(s) (e.g. %s)" % (names[c], len(missing), ex))
    return problems


def plate_shape(wells):
    """(rows, columns): 96-well plate unless a well lies outside A01-H12 (384)."""
    if all(ord(w[0]) - 65 < 8 and int(w[1:]) <= 12 for w in wells):
        return 8, 12
    return 16, 24


def set_order(key):
    """Browse order: well by well (A01, A02 ... B01), then field, then name."""
    well, field = parse_well(key)
    rc = (ord(well[0]) - 65, int(well[1:])) if well else (99, 99)
    return rc, int(field) if field else -1, key.lower()


def composite_rel(rel, term):
    """Relative 'name' for a composite, from one of its channel files:
    A07/x_A07f00d1.png with term 'd1.' -> A07/x_A07f00_composite.png"""
    rel = strip_unique_id(rel, (term,))
    t = (term or "").lower()
    k = find_term_outside_well(rel, mask_well(rel, (t,)).lower(), t)[0] if t else -1
    if k < 0:
        base, ext = os.path.splitext(rel)
        return base + "_composite" + ext
    return rel[:k] + "_composite" + ("." if t.endswith(".") else "") + rel[k + len(t):]


def output_names(root, sources, suffix, ext):
    """A01/img_w1.tif -> A01_img_w1<suffix>.png (subfolder kept in the name, so
    files with the same name in different wells don't overwrite each other).
    If two sources would still give the same name (img.tif and img.png in one
    folder), the source extension is added: img_tif.png, img_png.png."""
    stems = []
    for src in sources:
        rel = os.path.relpath(src, root)
        base, src_ext = os.path.splitext(rel)
        stems.append((base.replace(os.sep, "_").replace("/", "_"), src_ext.lstrip(".").lower()))
    count = {}
    for base, _ in stems:
        count[base.lower()] = count.get(base.lower(), 0) + 1
    names = []
    for base, src_ext in stems:
        if count[base.lower()] > 1:
            base = base + "_" + src_ext
        names.append(base + suffix + "." + ext)
    return names


def folder_name(text):
    """Channel name -> safe Windows folder name ('GFP/FITC' -> 'GFP_FITC')."""
    name = re.sub(r'[\\/:*?"<>|]+', "_", text).strip().rstrip(". ")
    return name or "Channel"


def parse_number(text):
    """Number from a text field; accepts a decimal comma (0,645) as well as a point."""
    return float(text.strip().replace(",", "."))


def positive_number(text):
    """parse_number, or None if the text is empty, invalid or not above 0."""
    try:
        value = parse_number(text)
    except ValueError:
        return None
    return value if value > 0 else None


def clean_path(text):
    """Pasted path -> usable path. Explorer's 'Copy as path' adds quotes around it."""
    return text.strip().strip('"').strip()


def existing_folder_above(path):
    """The path itself if it is a folder, else its closest existing parent, else ''."""
    d = clean_path(path)
    while d and not os.path.isdir(d):
        parent = os.path.dirname(d.rstrip("\\/"))
        if parent == d:
            return ""
        d = parent
    return d


def fmt(value, bit_depth):
    if bit_depth == 32:
        return "%.4g" % value
    return "%d" % int(round(value))


def pooled_range(ranges, outline):
    """Shared display range from per-image Auto ranges: median of the minima
    (typical background) and 75th percentile of the maxima (one or two unusually
    bright images don't dim all the others). Outline layers: overall min and max."""
    los = sorted(r[0] for r in ranges)
    his = sorted(r[1] for r in ranges)
    lo = los[0] if outline else los[len(los) // 2]
    hi = his[-1] if outline else his[int(0.75 * (len(his) - 1) + 0.5)]
    return (lo, hi) if hi > lo else (los[0], his[-1] + 1)


def html_escape(text):
    """Text shown inside an HTML label: <, > and & displayed as typed."""
    return text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def middle_ellipsis(text, n):
    """Text of at most n characters, shortened in the middle ('MFGTM...01_A01f00d1.TIFF'):
    the end of a file name (well, field, channel) stays readable."""
    if n < 5 or len(text) <= n:
        return text
    head = (n - 3) // 3                     # two thirds kept from the end
    return text[:head] + "..." + text[-(n - 3 - head):]


def sample_evenly(items, n):
    """Up to n items spread evenly over the list (first and last included)."""
    if len(items) <= n:
        return list(items)
    step = (len(items) - 1) / float(n - 1)
    return [items[int(round(i * step))] for i in range(n)]


# ========================================
#  Zoom and pan of the image viewer (pure maths, tested without Fiji)
# ========================================
class ViewTransform(object):
    """Where the image sits in the viewer: screen point = image point * z + (tx, ty).
    'fitted' = the whole image is shown and stays so when the window is resized."""
    MAX_ZOOM = 32.0

    def __init__(self):
        self.vw, self.vh = 1, 1          # viewer size (screen pixels)
        self.iw, self.ih = 0, 0          # image size (image pixels)
        self.z, self.tx, self.ty = 1.0, 0.0, 0.0
        self.fitted = True

    def set_viewport(self, w, h):
        self.vw, self.vh = max(1, int(w)), max(1, int(h))
        if self.fitted:
            self.fit()
        else:
            self.keep_in_view()

    def set_image_size(self, w, h):
        """New image: refit if its size differs (or the view was fitted); an image of
        the same size keeps the zoom and position (compare wells at the same spot)."""
        changed = (int(w), int(h)) != (self.iw, self.ih)
        self.iw, self.ih = int(w), int(h)
        if changed or self.fitted:
            self.fit()

    def fit_zoom(self):
        if not self.iw or not self.ih:
            return 1.0
        return min(self.vw / float(self.iw), self.vh / float(self.ih))

    def min_zoom(self):
        return min(self.fit_zoom() / 2.0, 1.0)

    def fit(self):
        self.z = self.fit_zoom()
        self.fitted = True
        self.keep_in_view()

    def zoom_at(self, factor, x, y):
        """Zoom by factor, keeping the image point under screen point (x, y) in place."""
        z = max(self.min_zoom(), min(self.MAX_ZOOM, self.z * factor))
        q = z / self.z
        self.tx = x - (x - self.tx) * q
        self.ty = y - (y - self.ty) * q
        self.z = z
        self.fitted = False
        self.keep_in_view()

    def zoom_centre(self, factor):
        self.zoom_at(factor, self.vw / 2.0, self.vh / 2.0)

    def set_zoom(self, z):
        """E.g. 1:1 (one image pixel = one screen pixel), around the viewer centre."""
        self.zoom_centre(z / self.z)

    def pan(self, dx, dy):
        self.tx += dx
        self.ty += dy
        self.fitted = False
        self.keep_in_view()

    def keep_in_view(self):
        """An image smaller than the viewer is centred; a larger one can't be dragged
        so far that black shows beyond its edges."""
        for axis in ("x", "y"):
            view = self.vw if axis == "x" else self.vh
            size = (self.iw if axis == "x" else self.ih) * self.z
            t = self.tx if axis == "x" else self.ty
            t = (view - size) / 2.0 if size <= view else min(0.0, max(view - size, t))
            if axis == "x":
                self.tx = t
            else:
                self.ty = t

    def to_image(self, x, y):
        """Image pixel (column, row) under screen point (x, y), or None outside it."""
        if not self.iw or not self.ih:
            return None
        ix = int((x - self.tx) // self.z)
        iy = int((y - self.ty) // self.z)
        if 0 <= ix < self.iw and 0 <= iy < self.ih:
            return ix, iy
        return None

    def visible(self, src_w=None, src_h=None):
        """Part of the image on screen, for drawing only that part:
        (source x0, y0, x1, y1) in source pixels, (dest x0, y0, x1, y1) on screen.
        The source may be a reduced copy of the image (src_w x src_h pixels)."""
        src_w, src_h = src_w or self.iw, src_h or self.ih
        if not self.iw or not self.ih:
            return (0, 0, 0, 0), (0, 0, 0, 0)
        zx = self.z * self.iw / float(src_w)        # screen pixels per source pixel
        zy = self.z * self.ih / float(src_h)
        sx0 = max(0, int((-self.tx) // zx))
        sy0 = max(0, int((-self.ty) // zy))
        sx1 = min(src_w, int(-((self.tx - self.vw) // zx)))
        sy1 = min(src_h, int(-((self.ty - self.vh) // zy)))
        dest = tuple(int(round(v)) for v in (self.tx + sx0 * zx, self.ty + sy0 * zy,
                                             self.tx + sx1 * zx, self.ty + sy1 * zy))
        return (sx0, sy0, sx1, sy1), dest

    def percent(self):
        return int(round(self.z * 100))
