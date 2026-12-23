# Project Review: ScriptShelf
*Date: 2026-12-23 · Focus: code and project, repeated until nothing significant was left*

## Executive Summary

ScriptShelf publishes personal lab scripts as a searchable static website. The project is small, documented and in good
shape. The review found 2 High problems in the shelf itself, both fixed: copied code lost its accents for files not saved
as UTF-8, and one mistake in the catalogue blocked every update. **One High problem is open, in the Excel fridge script
(S1): it can lose a tube's data.** The shelf stores scripts as written, and Excel and Fiji are not available where this
review ran, so scripts were read but not changed.

## Project Overview

| | |
|---|---|
| **Type** | Static website built from a script collection |
| **Languages** | Python (build), JavaScript / CSS (site), scripts in ImageJ macro, PowerShell, VBA, HTML |
| **Size** | 7 scripts; about 1,300 lines of site and build code |
| **Version control** | git, public |
| **Tests** | None before; 26 now (`tools/test_build.py`) |
| **Coverage** | Everything read. Excel names and Haralick formulas were not checked against references |

## Findings in the shelf (all fixed)

| ID | Severity | Location | What went wrong | Now |
|----|----------|----------|-----------------|-----|
| F1 | 🟠 High | `app.js` `loadFile` | Excel exports VBA modules as Windows-1252. Preview and **Copy code** turned "congélé" into "cong�l�", without any message | The encoding is detected (UTF-8, UTF-16, Windows-1252) |
| F2 | 🟠 High | `build_site.py` | One mistake in one catalogue entry stopped every update; the site silently stayed on its old version | The entry is ignored, its script is listed from the file, and the mistake is reported |
| F3 | 🟡 Medium | `build_site.py` `write_summary` | Network paths, e-mail addresses and possible passwords were only in the technical log; nobody would see them after a direct upload | In the report of the run |
| F4 | 🟡 Medium | `build_site.py` `scan_secrets` | `drafts/` is public on GitHub but was not checked for keys | Checked, and the message says to cancel the key |
| F5 | 🟡 Medium | `autolist.py` `pick_main` | In a folder without description, the main script was chosen alphabetically: a helper could be shown as the script | Named like the folder, otherwise the largest |
| F6 | 🟡 Medium | `index.html` `.skip` | The keyboard link "Skip to content" left the script page | It only moves the focus |
| F7 | 🟡 Medium | `tools/` | No tests, though the rules decide what is published | 26 tests, run on every pull request |
| F8 | 🟡 Medium | `build_site.py` `validate_catalogue` | One function of 130 lines did all the checks, hard to change safely | Split into small named functions |
| F9 | 🔵 Low | `build_site.py` | The same file uploaded twice gave two entries, without telling | "Possibly there twice" in the report |
| F10 | 🔵 Low | `app.css` | Grey text too pale (contrast 3.2 to 4.3, 4.5 is the usual minimum); the "Add a script" menu was cut on low screens | Fixed in both themes |
| F11 | 🔵 Low | `app.js` | A mistyped link said "The catalogue could not be loaded"; undescribed scripts had an empty Description box | Clear messages |
| F12 | 🔵 Low | `build_site.py` | A script deleted and uploaded again elsewhere lost its description | It keeps it |
| F13 | 🔵 Low | several | Unused code, outdated page description, old version of a GitHub action | Cleaned |

## Findings in the scripts (open)

#### S1 · 🟠 High · Fridge basket can archive "########" and then erase the original
**Location:** `modPanier.bas` (`Archiver`, `v(1, 6 + i) = contenu.Cells(1, i).Text`)
The script copies a tube's row to the Archive, then empties the row. It copies what the cell *displays*. When a column is
too narrow, Excel displays a date or number as `########`, and that is what gets archived.
**Scenario:** the "Freezing date" column is too narrow, the user takes a tube out → the Archive holds `########`, and the
real date is erased. Undo does not work after a macro.
**Confidence:** Confirmed by reading (documented Excel behaviour), not run.
> **Recommendation:** when the displayed text is only `#`, archive the formatted value instead. Until then, keep the
> columns wide enough, and check the Archive for `####`.

#### S2 · 🟡 Medium · An interrupted C01 conversion can leave a damaged TIFF that is then skipped
**Location:** `Convert_C01_to_TIFF.ijm:24` and `:30`
The header says the macro can be rerun after an interruption. If Fiji stops while a file is being written, the incomplete
TIFF stays, and the next run skips it because it exists.
> **Recommendation:** save under a temporary name, then rename. Until then, delete the most recent TIFF before rerunning.

#### S3 · 🔵 Low · PDF extractor can save the previous selection
**Location:** `pdf-extractor.html:169`
After an invalid page range, an error appears but **Save** stays active and saves the pages selected before.
> **Recommendation:** disable Save while the range is not understood.

`Stitch_CX7_v1.ijm`, `Group-ImagesByWell.ps1`, the Excel function list and the Haralick guide: no significant findings.

## Clean-up List

Nothing to archive or delete.

## Recommended Actions

1. **🟠 S1 · Protect the fridge Archive.** *Done when:* with a very narrow date column, taking a test tube out archives the real date.
2. **🟡 S2 · Make the C01 conversion safe to interrupt.** *Done when:* stopping Fiji mid-conversion leaves no `.tif` that the next run skips.
3. **🔵 S3 · Disable Save on an invalid range.**

## What's Working Well

- The scripts are careful: previews before acting, no overwriting, clear messages, assumptions written in the header.
- No dependencies: the site and the build run anywhere, and the scripts work without the site.
- Older versions of scripts are archived with a date and a note.
