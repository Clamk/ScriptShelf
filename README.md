# Script Shelf

A catalogue of my scripts for high-content imaging and everyday lab data chores: Fiji macros, PowerShell, Python, Excel VBA.

- **Website:** https://clamk.github.io/ScriptShelf/ (search, filters, code preview, copy, download)
- **Source of truth:** this repository. The scripts are plain files in `scripts/` and work without the website.

## Repository layout

```
scripts/<category>/<script-id>/   the scripts, stored exactly as written (one folder per script,
                                  so supporting files such as a README or a launcher stay together;
                                  older or alternative versions go in versions/<date-or-label>/)
drafts/                           unfinished scripts, never shown on the site
catalogue/scripts.json            descriptions of the scripts
website/                          the static site (HTML, CSS, vanilla JavaScript, no dependencies)
tools/build_site.py               checks everything and assembles the site in _site/
tools/autolist.py                 lists scripts that have no catalogue entry, from their header comment
tools/test_build.py               tests for both
docs/review-reports/              project reviews: what was found, fixed, or left open
.github/workflows/deploy.yml      build and deploy to GitHub Pages on every push to main
.github/workflows/check.yml       test and build on every pull request
```

Script metadata lives in the catalogue, not in the script files, so adding a script to the shelf never changes the script itself.

## What the site shows

**The files in `scripts/` decide what is on the shelf; the catalogue only adds descriptions.** The two cannot disagree:

| Situation | On the site |
|---|---|
| File added, no catalogue entry | listed from the file itself: name from the file name, category from the folder, description from the comment at the top. Badge "No details yet" |
| Script folder deleted | gone |
| Main file replaced by one with another name, in the same folder | the new file, with the existing description |
| Script deleted, then the same file uploaded elsewhere | the new file, with the existing description |
| Extra file added in a script's folder, of any kind | shown as an extra tab (download only when it is not text) |
| ZIP file on its own | **left off**: unpack it and upload the folder |
| A supporting file named in the catalogue is missing | **script left off** |
| File is empty, or has no known ending (`.ijm`, `.ps1`, `.py`, `.bas`, `.html`...) | **left off** |
| Mistake in a catalogue entry | the entry is ignored and the script listed from its file |
| File in `drafts/` | never shown |

HTML tools have an **Open** button: it runs the tool in a new tab, at its own address on the site. Each row of the list
has shortcuts for the same actions: open (HTML tools), download, copy the code, GitHub, delete.

Incomplete scripts are left off one by one; the rest of the site still updates. The page of the latest run in the
[Actions tab](https://github.com/Clamk/ScriptShelf/actions) lists what was left off and why, possible duplicates,
catalogue mistakes, and lines that may not be meant for the public (network paths, e-mail addresses, passwords). ZIP and
Office files are opened for this check too, except their compiled parts such as VBA modules.

A folder with several files is one script, with a **Download all (ZIP)** button that keeps its files in their folders. Its main file is the one named like the folder, otherwise the largest.

**Drafts are hidden from the site, not secret:** this repository is public, so anyone can open `drafts/` on GitHub.

## Add a script

1. On the site: **+ Add a script**, then pick the category. GitHub opens on that folder.
2. Drop the file, then **Commit changes**. The site updates in a minute or two.

A script made of several files: drop them as one folder, so they stay together. Not finished yet: pick **Drafts**, and
upload it to its category when it is ready (then delete the draft).

**Update a script:** open it with its GitHub icon, **Add file > Upload files**, and drop a file with the same name.
Uploading it through "Add a script" instead would list it a second time.

## Describe a script (optional)

Give the script its own folder, `scripts/<category>/<script-id>/` (`script-id` is lowercase with dashes, e.g.
`group-images-by-well`), and add an entry to `catalogue/scripts.json` (copy an existing one). Fill in only what is
known; leave lists empty and `tested_on` / `created` as `null` when not documented.

| Field | Meaning |
|---|---|
| `id`, `name`, `category`, `language` | identifier, display name, category id, language label |
| `summary`, `description` | one line for the card; full text for the script page |
| `tags` | lowercase keywords, shown on cards and used by search |
| `path`, `extension`, `supporting_files` | main file, its extension, extra files (`{path, label}`) |
| `versions` | older or alternative files (`{path, label, date, note}`), shown as extra tabs |
| `requirements`, `usage`, `inputs`, `outputs`, `warnings` | lists of short sentences |
| `tested_on` | where it was actually run, e.g. `Fiji 2.14, Windows 10`, or `null` |
| `example` | `true` for demo snippets |
| `created` | when the script was originally written, if known |
| `added` | when it was added to this repository (shown on the script page) |

**New category:** add `{ "id": "...", "label": "..." }` to `categories` and the folder `scripts/<id>/`.
A colour can be added in `website/assets/css/app.css` as `--cat-<id>`. Categories without scripts are hidden.

## Remove a script

On the site, click the bin icon on the script's row (or **Delete** in the preview or on its page). GitHub opens on its
delete page for the script's folder, or for the file when it has no folder of its own. Nothing is deleted until you press
**Commit changes** there. The link is visible to everyone, but only people with write access can delete. A leftover catalogue entry is harmless; remove it when convenient. Git history keeps every deleted
file, so a script can always be restored.

## Preview locally

```
python tools/build_site.py
python -m http.server -d _site 8000
```

Then open http://localhost:8000. `python tools/build_site.py --check` only validates.
Only three things stop the build, and the site then keeps its previous version: a catalogue that is not valid JSON, a
missing website file, and a script or draft holding what looks like an access key (cancel that key: it is already public).

`python tools/test_build.py` tests all these rules on small made-up shelves. GitHub runs it on every pull request
(`.github/workflows/check.yml`).

## Deployment

GitHub Actions (`.github/workflows/deploy.yml`) runs on every push to `main` and can be started by hand from the
Actions tab. One-time setup: **Settings > Pages > Build and deployment > Source: GitHub Actions**.

## Line endings

`.gitattributes` stores `scripts/` byte for byte (no line-ending conversion), so a script downloaded from the site
or the repo is exactly the file that was committed.

## Licence

No licence has been chosen yet. Until one is added, the code is visible but all rights are reserved.
