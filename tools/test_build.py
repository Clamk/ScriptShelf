"""Tests for build_site.py and autolist.py. Run: python tools/test_build.py

Each test builds a small shelf in a temporary folder; the real scripts are not touched.
"""
import json
import os
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

TOOLS = Path(__file__).resolve().parent
SITE_FILES = ["index.html", "assets/css/app.css", "assets/js/app.js", "assets/js/highlight.js"]
FAKE_KEY = "ghp_" + "a" * 40


class Shelf(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name) / "versions" / "shelf"      # "versions" on purpose: must not confuse the tool
        for name in ("build_site.py", "autolist.py"):
            self.put(f"tools/{name}", (TOOLS / name).read_bytes())
        for name in SITE_FILES:
            self.put(f"website/{name}", "x")
        self.entries = []
        self.put("scripts/imagej/stitch/Stitch.ijm", "// Joins tiles.\nrun('x');")
        self.put("scripts/imagej/stitch/helper.ijm", "// Helper.")
        self.put("scripts/imagej/stitch/versions/2026-01-01/Stitch.ijm", "// old")
        self.stitch = self.entry("stitch", "scripts/imagej/stitch/Stitch.ijm",
                                 supporting_files=[{"path": "scripts/imagej/stitch/helper.ijm", "label": "Helper"}],
                                 versions=[{"path": "scripts/imagej/stitch/versions/2026-01-01/Stitch.ijm", "label": "old"}])

    def put(self, path, content=""):
        f = self.root / path
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_bytes(content if isinstance(content, bytes) else content.encode("utf-8"))

    def remove(self, path):
        (self.root / path).unlink()

    def entry(self, sid, path, **more):
        e = {"id": sid, "name": sid.title(), "category": "imagej", "language": "ImageJ macro",
             "summary": "Described by hand.", "description": "", "path": path}
        e.update(more)
        self.entries.append(e)
        return e

    def build(self, catalogue=None, ok=True):
        """Run the build; returns {id: published entry}. self.report holds the text shown on GitHub."""
        self.put("catalogue/scripts.json", catalogue if catalogue is not None else json.dumps({
            "title": "T", "repository": {"owner": "o", "name": "n", "branch": "main"},
            "categories": [{"id": c, "label": c} for c in ("imagej", "powershell", "python", "vba", "html")],
            "scripts": self.entries}))
        report = self.root / "report.md"
        report.write_text("")
        run = subprocess.run([sys.executable, str(self.root / "tools/build_site.py")], capture_output=True, text=True,
                             encoding="utf-8", env=dict(os.environ, GITHUB_STEP_SUMMARY=str(report), PYTHONIOENCODING="utf-8"))
        self.report = report.read_text(encoding="utf-8")
        self.assertEqual(run.returncode, 0 if ok else 1, run.stdout + run.stderr)
        self.assertNotIn("Traceback", run.stderr)
        if not ok:
            return {}
        site = self.root / "_site"
        published = json.loads((site / "catalogue/scripts.json").read_text(encoding="utf-8"))["scripts"]
        listed = {f["path"] for s in published for f in [s] + s["supporting_files"] + s["versions"]}
        on_site = {f.relative_to(site).as_posix() for f in (site / "scripts").rglob("*") if f.is_file()} \
            if (site / "scripts").exists() else set()
        self.assertEqual(listed, on_site, "the site must hold exactly the files it lists")
        return {s["id"]: s for s in published}


class DescribedScripts(Shelf):
    def test_complete_script_is_shown_as_described(self):
        s = self.build()["stitch"]
        self.assertEqual((s["summary"], len(s["supporting_files"]), len(s["versions"])), ("Described by hand.", 1, 1))
        self.assertNotIn("auto", s)

    def test_several_files_can_be_downloaded_together(self):
        self.put("scripts/imagej/stitch/sub/part.ijm", "// Part.")
        self.put("scripts/python/single.py", "# One file only.")
        found = self.build()
        self.assertNotIn("bundle", found["single"])
        with zipfile.ZipFile(self.root / "_site" / found["stitch"]["bundle"]) as z:
            self.assertEqual(sorted(z.namelist()), ["stitch/Stitch.ijm", "stitch/helper.ijm", "stitch/sub/part.ijm"])
            self.assertEqual(z.read("stitch/helper.ijm"), b"// Helper.")

    def test_companion_that_is_not_text_is_kept(self):
        self.put("scripts/imagej/stitch/Tool.xlam", b"PK\x00binary")
        self.put("scripts/imagej/stitch/Thumbs.db", b"\x00")
        s = self.build()["stitch"]
        self.assertEqual([f["path"].split("/")[-1] for f in s["supporting_files"]], ["helper.ijm", "Tool.xlam"])

    def test_needed_file_missing_hides_only_that_script(self):
        self.put("scripts/python/other.py", "# Something else entirely.")
        self.remove("scripts/imagej/stitch/helper.ijm")
        self.assertEqual(list(self.build()), ["other"])
        self.assertIn("a file it needs is missing: helper.ijm", self.report)

    def test_deleted_script_is_gone(self):
        for f in ("Stitch.ijm", "helper.ijm", "versions/2026-01-01/Stitch.ijm"):
            self.remove("scripts/imagej/stitch/" + f)
        self.assertEqual(self.build(), {})

    def test_main_file_deleted_does_not_promote_its_helper(self):
        self.remove("scripts/imagej/stitch/Stitch.ijm")
        self.assertEqual(self.build(), {})

    def test_replaced_main_file_keeps_the_description(self):
        self.remove("scripts/imagej/stitch/Stitch.ijm")
        self.put("scripts/imagej/stitch/Stitch_v2.ijm", "// New.")
        s = self.build()["stitch"]
        self.assertEqual((s["path"], s["summary"]), ("scripts/imagej/stitch/Stitch_v2.ijm", "Described by hand."))

    def test_moved_script_keeps_its_description(self):
        self.stitch["supporting_files"] = self.stitch["versions"] = []
        for f in ("Stitch.ijm", "helper.ijm", "versions/2026-01-01/Stitch.ijm"):
            self.remove("scripts/imagej/stitch/" + f)
        self.put("scripts/imagej/Stitch.ijm", "// Same file, uploaded again.")
        found = self.build()
        self.assertEqual([(s["path"], s["summary"]) for s in found.values()],
                         [("scripts/imagej/Stitch.ijm", "Described by hand.")])

    def test_several_replacements_are_listed_from_the_files(self):
        self.remove("scripts/imagej/stitch/Stitch.ijm")
        self.put("scripts/imagej/stitch/A.ijm", "// First new one, and the longer.")
        self.put("scripts/imagej/stitch/B.ijm", "// Second new one.")
        found = list(self.build().values())
        self.assertEqual([(s["path"], s["auto"]) for s in found], [("scripts/imagej/stitch/A.ijm", True)])

    def test_missing_old_version_only_loses_its_tab(self):
        self.remove("scripts/imagej/stitch/versions/2026-01-01/Stitch.ijm")
        self.assertEqual(self.build()["stitch"]["versions"], [])

    def test_extra_file_is_shown(self):
        self.put("scripts/imagej/stitch/README.md", "notes")
        self.assertEqual([f["label"] for f in self.build()["stitch"]["supporting_files"]], ["Helper", "Notes"])

    def test_empty_main_file_is_hidden(self):
        self.put("scripts/imagej/stitch/Stitch.ijm", "  \n")
        self.assertEqual(self.build(), {})


class CatalogueMistakes(Shelf):
    def test_a_bad_entry_never_blocks_the_site_nor_hides_the_script(self):
        for field, value in (("name", None), ("category", "nope"), ("id", "Not Valid"), ("path", "../x"), ("path", 3)):
            with self.subTest(field=field, value=value):
                good, self.stitch[field] = self.stitch[field], value
                found = list(self.build().values())
                self.stitch[field] = good
                self.assertEqual([(s["path"], s.get("auto")) for s in found], [("scripts/imagej/stitch/Stitch.ijm", True)])
                self.assertIn("To correct in catalogue/scripts.json", self.report)

    def test_entry_that_is_not_an_object(self):
        self.entries += ["text", None]
        self.assertEqual(list(self.build()), ["stitch"])

    def test_wrong_optional_fields_are_dropped(self):
        self.stitch.update(tags="cx7", usage=["ok", 3], added="yesterday", versions="none", supporting_files=[{"path": "x"}],
                           summary=None, tested_on=4)
        s = self.build()["stitch"]
        self.assertEqual((s["tags"], s["usage"], s["added"], s["summary"], s["tested_on"]), ([], ["ok"], None, "", None))

    def test_minimal_entry(self):
        self.entries[:] = [{"id": "stitch", "name": "S", "category": "imagej", "path": "scripts/imagej/stitch/Stitch.ijm"}]
        self.assertEqual(self.build()["stitch"]["language"], "ImageJ macro")

    def test_same_script_described_twice(self):
        self.entry("again", self.stitch["path"])
        self.entry("stitch", "scripts/imagej/else.ijm")
        self.assertEqual(list(self.build()), ["stitch"])

    def test_broken_json_keeps_the_previous_site(self):
        for text in ('{"title": "T",,}', "[]", "3", '{"title": "T"}'):
            with self.subTest(text=text):
                self.build(catalogue=text, ok=False)
                self.assertIn("NOT updated", self.report)


class UndescribedScripts(Shelf):
    def setUp(self):
        super().setUp()
        self.entries.clear()
        for f in ("Stitch.ijm", "helper.ijm", "versions/2026-01-01/Stitch.ijm"):
            self.remove("scripts/imagej/stitch/" + f)

    def test_loose_file(self):
        self.put("scripts/python/count_nuclei.py", '"""Count nuclei per well.\n\nNeeds pandas.\n"""')
        s = self.build()["count-nuclei"]
        self.assertEqual((s["name"], s["category"], s["summary"]), ("Count nuclei", "python", "Count nuclei per well."))

    def test_folder_is_one_script(self):
        self.put("scripts/vba/basket/modA.bas", "Option Explicit\n' Colours the row.")
        self.put("scripts/vba/basket/Sheet.cls", "' class")
        self.put("scripts/vba/basket/empty.bas", "")
        self.put("scripts/vba/basket/versions/2025-01-01/modA.bas", "' old")
        s = self.build()["basket"]
        self.assertEqual((s["path"], len(s["supporting_files"]), len(s["versions"])), ("scripts/vba/basket/modA.bas", 2, 1))

    def test_main_file_of_a_folder(self):
        self.put("scripts/imagej/tiles/aaa.ijm", "// Helper that is much longer than the main one.")
        self.put("scripts/imagej/tiles/Tiles.ijm", "// Main.")
        self.put("scripts/python/pack/a.py", "# Short.")
        self.put("scripts/python/pack/b.py", "# This one is longer.")
        found = self.build()
        self.assertEqual((found["tiles"]["path"], found["pack"]["path"]),
                         ("scripts/imagej/tiles/Tiles.ijm", "scripts/python/pack/b.py"))

    def test_not_shown(self):
        self.put("scripts/imagej/NoEnding", "// macro")
        self.put("scripts/python/empty.py", "")
        self.put("scripts/html/photo.png", b"\x89PNG")
        self.put("scripts/python/.gitkeep", "")
        self.put("drafts/wip.py", "# Not finished.")
        self.assertEqual(self.build(), {})
        for name in ("NoEnding", "empty.py", "photo.png"):
            self.assertIn(name, self.report)
        self.assertNotIn("wip", self.report)

    def test_unknown_folder_and_language(self):
        self.put("scripts/Fiji/Old.ijm", "// Still works.")
        self.put("scripts/plot.R", "# Plots the results.")
        found = self.build()
        self.assertEqual((found["old"]["category"], found["plot"]["category"]), ("imagej", "other"))

    def test_same_name_in_two_places(self):
        self.put("scripts/python/tool.py", "# Does the thing.")
        self.put("scripts/python/pack/tool.py", "# Does the thing.")
        self.assertEqual(len(self.build()), 2)
        self.assertIn("Possibly there twice", self.report)


class Privacy(Shelf):
    def test_key_stops_the_update_in_any_encoding(self):
        for enc in ("utf-8", "utf-16"):
            with self.subTest(enc=enc):
                self.put("scripts/python/k.py", f"k = '{FAKE_KEY}'".encode(enc))
                self.build(ok=False)
                self.assertIn("cancel that key", self.report)
                self.assertNotIn(FAKE_KEY, self.report)

    def test_drafts_are_checked_too(self):
        self.put("drafts/k.py", f"k = '{FAKE_KEY}'")
        self.build(ok=False)

    def archive(self, path, **files):
        f = self.root / path
        f.parent.mkdir(parents=True, exist_ok=True)
        with zipfile.ZipFile(f, "w") as z:
            for name, text in files.items():
                z.writestr(name.replace("__", "/"), text)

    def test_inside_zip_and_office_files(self):
        self.archive("scripts/imagej/tool.zip", config='FOLDER = "\\\\server01\\images"')
        self.archive("scripts/imagej/stitch/Tool.xlam", xl__workbook='<x15ac:absPath url="N:\\Staff\\"/>',
                     docProps__core="<dc:creator>Jane Doe</dc:creator>")
        self.put("scripts/imagej/stitch/broken.zip", b"PK\x05\x06" + b"\x00" * 18 + b"x")
        self.build()
        for text in ("tool.zip, inside it config: network (UNC) path", "xl/workbook: the folder it was saved in",
                     "docProps/core: the name of its author", "Unpack it and upload the folder instead"):
            self.assertIn(text, self.report)
        for private in ("server01", "Staff", "Jane"):
            self.assertNotIn(private, self.report)

    def test_key_inside_a_zip_stops_the_update(self):
        self.archive("drafts/wip.zip", a__k=f"k = '{FAKE_KEY}'")
        self.build(ok=False)

    def test_network_path_and_email_are_reported(self):
        self.put("scripts/powershell/p.ps1", '# Copies.\n$d = "\\\\server01\\share"\n$m = "a@lab.example"')
        self.build()
        self.assertIn("p.ps1, line 2: network (UNC) path", self.report)
        self.assertIn("p.ps1, line 3: e-mail address", self.report)


class Descriptions(unittest.TestCase):
    CASES = {
        "a.ijm": ("// Old_name.ijm\n// Converts images, one at a time.\n// - detail\nx", "Converts images, one at a time."),
        "b.ijm": ("/*\n * =====\n * Stitches tiles\n * into one image. More.\n */", "Stitches tiles into one image."),
        "c.ps1": ("<#\n.SYNOPSIS\n    Sorts images.\n\n.DESCRIPTION\n    Long.\n#>", "Sorts images."),
        "d.py": ("# ---\n# title: My tool\n# tags: a\n# notes: Renames plates. Careful.\n# ---", "Renames plates."),
        "e.bat": ("@echo off\nrem Starts the transfer.\nx", "Starts the transfer."),
        "f.bas": ("Attribute VB_Name = \"f\"\nOption Explicit\n' Pose la règle à l'écran.\nSub", "Pose la règle à l'écran."),
        "g.html": ('<!doctype html><title>T &amp; U</title><meta name="description" content="Shows it.">', "Shows it."),
        "h.py": ("x = 1", ""),
        "i.py": ("def broken(:\n", ""),
    }

    def test_summary_from_header_comment(self):
        sys.path.insert(0, str(TOOLS))
        import autolist
        with tempfile.TemporaryDirectory() as tmp:
            for name, (text, expected) in self.CASES.items():
                for enc in ("utf-8", "utf-8-sig", "cp1252", "utf-16"):
                    with self.subTest(name=name, enc=enc):
                        f = Path(tmp) / name
                        f.write_bytes(text.replace("\n", "\r\n").encode(enc))
                        self.assertEqual(autolist.describe(f)[1], expected)


if __name__ == "__main__":
    unittest.main()
