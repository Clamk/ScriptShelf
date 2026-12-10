# Script Shelf

A catalogue of my scripts for high-content imaging and everyday lab data chores: Fiji macros, PowerShell, Python, Excel VBA.

- **Website:** https://clamk.github.io/ScriptShelf/ (search, filters, code preview, copy, download)
- **Source of truth:** this repository. The scripts are plain files in `scripts/` and work without the website.

## Repository layout

```
scripts/<category>/<script-id>/   the scripts, stored exactly as written (one folder per script,
                                  so supporting files such as a README or a launcher stay together;
                                  older or alternative versions go in versions/<date-or-label>/)
catalogue/scripts.json            metadata for every script; the website reads it
website/                          the static site (HTML, CSS, vanilla JavaScript, no dependencies)
tools/build_site.py               validates the catalogue and assembles the site in _site/
.github/workflows/deploy.yml      validate, build and deploy to GitHub Pages on every push to main
```

Script metadata lives in the catalogue, not in the script files, so adding a script to the shelf never changes the script itself.

## Add a script

1. Create `scripts/<category>/<script-id>/` and put the file in it unchanged, plus any supporting files.
   `script-id` is lowercase with dashes, e.g. `group-images-by-well`.
2. Add an entry to `catalogue/scripts.json` (copy an existing one). Fill in only what is known; leave lists empty and
   `tested_on` / `created` as `null` when not documented: the site shows them as "not documented".
3. Optional: preview locally (below).
4. Commit and push to `main`. The workflow validates and deploys; the site updates within a minute or two.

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

On the site, click the GitHub icon on the script's row (or **GitHub** in the preview). It opens the script's folder on
GitHub: **⋯ > Delete directory**, then **Commit changes**. The site updates a minute later; the build leaves out any
entry whose script file is gone and notes it in its log. Remove the entry from `catalogue/scripts.json` when convenient
to keep the catalogue tidy. Git history keeps every deleted file, so a script can always be restored.

## Preview locally

```
python tools/build_site.py
python -m http.server -d _site 8000
```

Then open http://localhost:8000. `python tools/build_site.py --check` only validates.
The build stops on errors (invalid catalogue, missing supporting file, something that looks like a key or token) and
prints warnings for things worth a look (undocumented fields, network paths, e-mail addresses, files not in the
catalogue). A script whose main file is missing is not an error: it is left off the site with a warning.

## Deployment

GitHub Actions (`.github/workflows/deploy.yml`) runs on every push to `main` and can be started by hand from the
Actions tab. One-time setup: **Settings > Pages > Build and deployment > Source: GitHub Actions**.

## Line endings

`.gitattributes` stores `scripts/` byte for byte (no line-ending conversion), so a script downloaded from the site
or the repo is exactly the file that was committed.

## Licence

No licence has been chosen yet. Until one is added, the code is visible but all rights are reserved.
