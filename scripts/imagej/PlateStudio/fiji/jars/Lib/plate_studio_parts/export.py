"""Export: jobs, queue, background worker, export log."""

import codecs
import json
import os
import time
import traceback

from ij import IJ, ImagePlus
from ij.gui import Overlay
from java.lang import Exception as JavaException, System, Thread
from javax.swing import JOptionPane

from plate_studio_parts.config import (APP_NAME, AUTO_SATURATION, EXPORT_SUBFOLDER,
                                       FORMATS, MICRON, VERSION)
from plate_studio_parts.core import (clean_path, composite_rel, fmt, folder_name,
                                     holds_originals, is_inside, norm, output_names)
from plate_studio_parts.imaging import (auto_range_for, file_pixel_size_um, get_lut,
                                        merge_rgb, open_image, outline_rgb, outline_roi,
                                        render_rgb, save_image, scale_bar_overlay,
                                        weighted)
from plate_studio_parts.ui import _Run, choose_folder, on_ui, report_error


class ExportMixin(object):
    """Part of PlateStudio (see app.py)."""

    # --- export
    def choose_export(self):
        folder = choose_folder(self.frame, "Choose the export folder",
                               self.export_field.getText(), False)
        if folder:
            self.export_field.setText(folder)

    def export(self, export_all):
        if not self.keys or (not export_all and self.index < 0):
            self.say("Nothing to export: no image set shown (see the plate and Setup).")
            return
        out_dir = clean_path(self.export_field.getText())
        self.export_field.setText(out_dir)
        if not out_dir:
            self.say("Choose an export folder first.")
            return
        if self.sb_cb.isSelected() and self.scale_bar_problem():
            self.say(self.scale_bar_problem())
            return
        for ch in self.channels:
            if not ch.commit_fields():         # typed, unusable min or max: already said why
                return
        originals = set(norm(p) for p in self.all_paths)
        if holds_originals(out_dir, originals):
            # an export log marks its folder as an export folder, which later scans of a
            # folder above it skip: never write one next to (or above) original images
            better = os.path.join(out_dir, EXPORT_SUBFOLDER)
            answer = JOptionPane.showConfirmDialog(self.frame,
                "This export folder holds your original images.\n"
                "Exports are kept apart from them. Export to this subfolder instead?\n\n%s\n\n"
                "(No: nothing is exported, choose another folder.)" % better,
                "Export folder", JOptionPane.YES_NO_OPTION)
            if answer != JOptionPane.YES_OPTION:
                return
            out_dir = better
            self.export_field.setText(out_dir)

        terms = self.active_terms()
        chans = [ch.to_dict() for ch in self.channels]     # frozen for the export thread
        for c, cs in enumerate(chans):
            if terms[c] is None:
                cs["export"] = cs["include"] = False   # inactive channel
        do_comp = self.comp_export_cb.isSelected() and self.composite_possible()
        if not do_comp and not any(cs["export"] for cs in chans):
            self.say("Nothing ticked to export (channel or Composite tickboxes under Export).")
            return

        # one job per file to write: (set key, kind, channel, source(s), pseudo source)
        keys = self.keys if export_all else [self.keys[self.index]]
        items = []
        for key in keys:
            files = self.sets[key]
            for c, cs in enumerate(chans):
                if cs["export"] and c in files:
                    items.append((key, "channel", c, files[c], files[c], files))
            merge = [c for c in sorted(files) if chans[c]["include"] and not chans[c]["outline"]]
            if do_comp and merge:
                first = merge[0]
                pseudo = os.path.join(self.root, composite_rel(
                    os.path.relpath(files[first], self.root), terms[first]))
                items.append((key, "composite", None, dict((c, files[c]) for c in merge), pseudo,
                              files))
        if not items:
            self.say("Nothing to export for the ticked channels.")
            return

        unset = without_range(chans, items)
        if unset:
            answer = JOptionPane.showConfirmDialog(self.frame,
                "No range is set yet for: %s\n"
                "Each image of it would be auto-scaled on its own, so brightness could NOT be\n"
                "compared between images, although 'One range for all images' is chosen.\n\n"
                "To set a range: show an image set that has this channel, then export again.\n\n"
                "Export anyway, auto-scaled image by image?" % ", ".join(unset),
                "No range set", JOptionPane.YES_NO_OPTION)
            if answer != JOptionPane.YES_OPTION:
                return

        fmt_label, ext, rendered = FORMATS[self.format_combo.getSelectedIndex()]
        suffix = self.suffix_field.getText().strip()
        names = output_names(self.root, [it[4] for it in items], suffix, ext)
        use_sub = self.subfolder_cb.isSelected()
        dsts = []
        for it, n in zip(items, names):
            if use_sub:
                sub = folder_name(chans[it[2]]["name"]) if it[1] == "channel" else "Composite"
                dsts.append(os.path.join(out_dir, sub, n))
            else:
                dsts.append(os.path.join(out_dir, n))
        clash = same_names(dsts, [it[4] for it in items])
        if clash:                         # should not happen: one file in two sets/channels
            JOptionPane.showMessageDialog(self.frame,
                "Export stopped: %d files would be written twice under the same name\n"
                "(one image file counted in two image sets or two channels), e.g.\n\n%s\n\n"
                "Check the channel terms in Setup: each file should match one channel only."
                % (len(clash), "\n".join("%s\n    from %s" % (os.path.basename(d), src)
                                         for d, src in clash[:3])))
            return
        if any(norm(d) in originals for d in dsts):
            JOptionPane.showMessageDialog(self.frame,
                "Export would overwrite original images.\n"
                "Choose another export folder or add a file-name suffix.")
            return
        present, to_create = set(), []    # files already in the export folders: one listing
        for folder in sorted(set(os.path.dirname(d) for d in dsts)):   # per folder, not
            if os.path.isdir(folder):                                    # one check per file
                present |= set(os.path.normcase(os.path.join(folder, n))
                               for n in os.listdir(folder))
            else:
                to_create.append(folder)  # made once the questions are answered
        with self.export_lock:
            clash = len(set(norm(d) for d in dsts) & self.pending_files)
        if clash:
            answer = JOptionPane.showConfirmDialog(self.frame,
                "%d file(s) will also be written by an export that is queued or running.\n"
                "This export runs after it and overwrites them. Continue?" % clash,
                "Same files", JOptionPane.YES_NO_OPTION)
            if answer != JOptionPane.YES_OPTION:
                return
        existing = sum(1 for d in dsts if os.path.normcase(d) in present)
        if existing:
            answer = JOptionPane.showConfirmDialog(self.frame,
                "%d file(s) already exist in the export folder. Overwrite?" % existing,
                "Overwrite?", JOptionPane.YES_NO_OPTION)
            if answer != JOptionPane.YES_OPTION:
                return

        for folder in to_create:
            try:
                os.makedirs(folder)
            except (Exception, JavaException):
                self.say("Could not create export folder: " + folder)
                return

        # snapshot of the settings, so changing the GUI during export has no effect
        settings = {
            "chans": chans, "comp": do_comp,
            "blend": self.blend_mode(),
            "blend_label": str(self.blend_combo.getSelectedItem()),
            "format": fmt_label, "ext": ext, "rendered": rendered,
            "out_dir": out_dir, "root": self.root, "subfolders": use_sub,
            "wells": self.wells_text(current_only=not export_all),
            "exclude": self.exclude_field.getText(),
            "sb_on": self.sb_cb.isSelected(), "sb_len": self.scale_bar_length(),
            "sb_px": self.entered_pixel_size(),
            "sb_pos": str(self.sb_pos.getSelectedItem()),
            "sb_color": str(self.sb_color.getSelectedItem()),
            "sb_label": self.sb_label_cb.isSelected(),
            "settings": self.settings_record(),
            "inside_note": is_inside(out_dir, self.root),
        }

        jobs = [(it[0], it[1], it[2], it[3], d, it[5]) for it, d in zip(items, dsts)]
        # image set by image set (each file is read once and reused by the composite
        # and outlines); within a set: channels in tab order, then the composite
        pos = dict((k, n) for n, k in enumerate(keys))
        order = lambda j: (pos[j[0]], len(chans) if j[1] == "composite" else j[2])
        jobs.sort(key=order)
        what = ", ".join([cs["name"] for cs in chans if cs["export"]]
                         + (["Composite"] if do_comp else []))
        with self.export_lock:
            self.pending_files |= set(norm(d) for d in dsts)
            self.export_queue.append((jobs, settings, what))
            waiting = len(self.export_queue)
            start = not self.exporting
            self.exporting = True
        note = ("  (export folder is inside the image folder: it is skipped when loading images)"
                if is_inside(out_dir, self.root) else "")
        if start:
            self.say("Export of %s started.%s" % (what, note))
            Thread(_Run(self.export_loop)).start()
        else:
            self.say("Export of %s queued: starts when the current one ends (%d waiting).%s"
                     % (what, waiting, note))

    def export_loop(self):
        """Run queued exports one after the other (background thread)."""
        while True:
            with self.export_lock:
                if not self.export_queue:
                    self.exporting = False
                    return
                jobs, settings, what = self.export_queue.pop(0)
            try:
                self.export_worker(jobs, settings)
            except (Exception, JavaException) as e:
                IJ.log(APP_NAME + " - export failed:\n" + traceback.format_exc())
                on_ui(lambda e=e: self.say("Export of %s failed: %s (see Log window)" % (what, e)))
            finally:
                with self.export_lock:
                    self.pending_files -= set(norm(j[4]) for j in jobs)

    def queued_text(self):
        n = len(self.export_queue)
        return "" if n == 0 else "   (+%d export%s queued)" % (n, "s" if n > 1 else "")

    def export_worker(self, jobs, s):
        log_rows, failed = [], []
        rescaled = set()        # files auto-scaled although one range for all was asked
        # per-label counters for "Exporting DAPI 3/24"
        labels = [("Composite" if j[1] == "composite" else s["chans"][j[2]]["name"]) for j in jobs]
        totals, done_per = {}, {}
        for lab in labels:
            totals[lab] = totals.get(lab, 0) + 1

        def show_progress(k, lab):
            done_per[lab] = done_per.get(lab, 0) + 1
            text = "Exporting %s %d/%d%s" % (lab, done_per[lab], totals[lab], self.queued_text())

            def ui():
                self.progress.setMaximum(len(jobs))
                self.progress.setValue(k)
                self.progress.setString(text)
            on_ui(ui)
        # one image set at a time is kept: its opened files, the range used for each
        # file, and each outline layer as drawn (jobs come set by set, see export())
        cache = {"key": None, "imps": {}, "ranges": {}, "outlines": {}}

        def use_set(key):
            if cache["key"] != key:
                cache.update(key=key, imps={}, ranges={}, outlines={})

        def get(key, path):
            """Open each file once (shared by its channel, the composite and outlines)."""
            use_set(key)
            if path not in cache["imps"]:
                imp = open_image(path)
                if imp is None:
                    raise IOError("could not open " + os.path.basename(path))
                cache["imps"][path] = imp
            return cache["imps"][path]

        def range_for(cs, ip):
            # no fixed range yet, or a saved range made for another bit depth: auto range
            if ((cs["mode"] == "auto") or cs["lo"] is None
                    or cs["bits"] not in (None, ip.getBitDepth())):
                k = id(ip)
                if k not in cache["ranges"]:
                    cache["ranges"][k] = auto_range_for(ip, cs["outline"])
                return cache["ranges"][k]
            return cs["lo"], cs["hi"]

        def auto_note(cs, ip, dst):
            """Log note (and count) for an image that could not use the common range."""
            why = own_range_reason(cs, ip.getBitDepth())
            if why:
                rescaled.add(dst)
            return why

        def bar_for(imp):
            """(overlay or None, note for the log)."""
            if not s["sb_on"]:
                return None, "-"
            px = s["sb_px"] or file_pixel_size_um(imp.getCalibration())
            if px is None:
                return None, "no pixel size: no scale bar"
            bar = scale_bar_overlay(imp.getWidth(), imp.getHeight(), px, s["sb_len"],
                                    s["sb_pos"], s["sb_color"], s["sb_label"])
            if bar is None:
                return None, "%.4g (bar longer than image: not drawn)" % px
            return bar, "%.4g" % px

        def overlay_for(key, files, target, imp):
            """(Overlay or None, note) with the outline layers aimed at this target
            (channel index or 'c') and the scale bar."""
            ov, names = Overlay(), []
            if not (target != "c" and s["chans"][target]["outline"]):
                for oc, ocs in enumerate(s["chans"]):
                    if not ocs["outline"] or str(target) not in ocs["targets"] or oc not in files:
                        continue
                    oimp = get(key, files[oc])
                    oip = oimp.getProcessor()
                    if oip.getWidth() != imp.getWidth() or oip.getHeight() != imp.getHeight():
                        names.append("%s skipped (different size)" % ocs["name"])
                        continue
                    if oc not in cache["outlines"]:       # drawn once per set, used on every target
                        olo, ohi = range_for(ocs, oip)
                        cache["outlines"][oc] = outline_rgb(oip, olo, ohi,
                                                            get_lut(ocs["lut"], ocs["invert"]))
                    ov.add(outline_roi(cache["outlines"][oc]))
                    names.append(ocs["name"])
            bar, note = bar_for(imp)
            if bar is not None:
                for k in range(bar.size()):
                    ov.add(bar.get(k))
            if names:
                note += "; outlines: " + ", ".join(names)
            return (ov if ov.size() else None), note

        n = len(jobs)
        for i, (key, kind, c, src, dst, files) in enumerate(jobs):
            show_progress(i, labels[i])
            try:
                if kind == "channel":
                    cs = s["chans"][c]
                    imp = get(key, src)
                    ip = imp.getProcessor()
                    lo, hi = range_for(cs, ip)
                    lut = get_lut(cs["lut"], cs["invert"])
                    bar, note = overlay_for(key, files, c, imp)
                    why = auto_note(cs, ip, dst)
                    if why:
                        note += "; " + why
                    if imp.getProperty("plate_studio_planes"):
                        note += "; first of %s planes" % imp.getProperty("plate_studio_planes")
                    if s["rendered"]:
                        rgb = render_rgb(ip, lo, hi, lut)
                        if bar is not None:
                            rgb.drawOverlay(bar)      # outlines + bar burned into the RGB pixels
                        out = ImagePlus(imp.getTitle(), rgb)
                        out.setCalibration(imp.getCalibration())
                    else:
                        out = imp.duplicate()         # cached image stays untouched
                        out.setCalibration(imp.getCalibration())
                        if out.getBitDepth() != 24:   # RGB: range would alter the pixels
                            out.setLut(lut)
                            out.setDisplayRange(lo, hi)
                        else:
                            note += " (colour image: range/LUT not applied)"
                        if bar is not None:
                            out.setOverlay(bar)       # outlines + bar stored as overlay, data untouched
                    source = os.path.relpath(src, s["root"])
                    cols = (fmt(lo, imp.getBitDepth()), fmt(hi, imp.getBitDepth()))
                else:
                    layers, parts, first = [], [], None
                    for cc in sorted(src):
                        cs = s["chans"][cc]
                        imp = get(key, src[cc])
                        ip = imp.getProcessor()
                        lo, hi = range_for(cs, ip)
                        rgb = weighted(render_rgb(ip, lo, hi, get_lut(cs["lut"], cs["invert"])),
                                       cs["weight"])
                        if layers and (rgb.getWidth() != layers[0].getWidth()
                                       or rgb.getHeight() != layers[0].getHeight()):
                            parts.append("%s skipped (different size)" % cs["name"])
                            continue
                        layers.append(rgb)
                        why = auto_note(cs, ip, dst)
                        parts.append("%s %s-%s x%d%%%s" % (
                            cs["name"], fmt(lo, imp.getBitDepth()), fmt(hi, imp.getBitDepth()),
                            cs["weight"], " (%s)" % why if why else ""))
                        if first is None:
                            first = imp
                    merged = merge_rgb(layers, s["blend"])
                    bar, note = overlay_for(key, files, "c", first)
                    if bar is not None:
                        merged.drawOverlay(bar)
                    out = ImagePlus(os.path.basename(dst), merged)
                    out.setCalibration(first.getCalibration())
                    source = "composite of " + key
                    cols = ("; ".join(parts), "")
                if not save_image(out, dst, s["ext"]):
                    raise IOError("could not save")
                log_rows.append(u"%s\t%s\t%s\t%s\t%s" % (source, os.path.relpath(dst, s["out_dir"]),
                                                         cols[0], cols[1], note))
            except (Exception, JavaException) as e:
                failed.append(u"%s - %s (%s)" % (key, kind, e))
            IJ.showProgress(i + 1, n)

        log_path = self.write_log(s, log_rows, failed)
        msg = "Exported %d of %d file(s) to %s" % (len(log_rows), n, s["out_dir"])
        if s.get("inside_note"):
            msg += "  (inside the image folder: skipped when loading images)"
        if rescaled:
            msg += ("  -  WARNING: %d auto-scaled on their own, not with the common range, see %s"
                    % (len(rescaled), os.path.basename(log_path)))
        if failed:
            msg += "  -  %d failed, see %s" % (len(failed), os.path.basename(log_path))

        names = ", ".join(sorted(totals, key=labels.index))

        def finish():
            self.progress.setValue(self.progress.getMaximum())
            self.progress.setString("Done: %s (%d files)%s" % (names, len(log_rows), self.queued_text()))
            self.say(msg)
        on_ui(finish)

    def write_log(self, s, rows, failed):
        """Plain-text record of how the images were made (for methods sections)."""
        path = log_path_for(s["out_dir"], time.strftime("%Y%m%d_%H%M%S"))
        if not s["sb_on"]:
            sb_text = "none"
        else:
            sb_text = u"%g %s, %s, %s%s; pixel size %s" % (
                s["sb_len"], MICRON, s["sb_pos"].lower(), s["sb_color"].lower(),
                "" if s["sb_label"] else ", no label",
                "entered: %g" % s["sb_px"] if s["sb_px"] else "from each file")
        lines = [
            u"%s v%s - export log" % (APP_NAME, VERSION),
            u"Date:           %s" % time.strftime("%Y-%m-%d %H:%M:%S"),
            u"Software:       ImageJ %s, Java %s" % (IJ.getFullVersion(),
                                                     System.getProperty("java.version")),
            u"Import folder:  %s" % s["root"],
            u"Wells:          %s" % s["wells"],
            u"Ignored files:  %s" % (("names with '%s'" % s["exclude"]) if s["exclude"].strip()
                                     else "none"),
            u"Format:         %s" % s["format"],
            u"Subfolders:     %s" % ("one per channel + Composite" if s["subfolders"] else "no"),
            u"Scale bar:      %s" % sb_text,
            u"Channels:",
        ]
        for cs in s["chans"]:
            if (cs["mode"] == "auto"):
                rng = "auto for each image (%.2f%% saturated)" % AUTO_SATURATION
            elif cs["lo"] is None:
                rng = "auto for each image (no range was set)"
            else:
                rng = "same for all: %s - %s" % (fmt(cs["lo"], cs["bits"]),
                                                 fmt(cs["hi"], cs["bits"]))
            if cs["outline"]:
                tnames = ["Composite" if t == "c" else s["chans"][int(t)]["name"] for t in cs["targets"]]
                lines.append(u"  %s (file name contains '%s'): OUTLINE LAYER, black transparent, "
                             u"LUT %s, range %s, drawn on: %s, exported itself: %s"
                             % (cs["name"], cs["term"], cs["lut"], rng,
                                ", ".join(tnames) or "nothing",
                                "yes" if cs["export"] else "no"))
                continue
            lines.append(u"  %s (file name contains '%s'): LUT %s%s, range %s, exported: %s, "
                         u"in composite: %s" % (cs["name"], cs["term"], cs["lut"],
                                                " inverted" if cs["invert"] else "", rng,
                                                "yes" if cs["export"] else "no",
                                                ("yes, weight %d%%" % cs["weight"])
                                                if cs["include"] else "no"))
        lines.append(u"Composite:      %s" % (("exported, blend " + s["blend_label"])
                                              if s["comp"] else "not exported"))
        lines += ["", u"source\texported as\tmin (composite: per-channel ranges)\tmax"
                      u"\tpixel size (%s)" % MICRON] + rows
        if failed:
            lines += ["", "FAILED:"] + failed
        lines += ["", u"To reuse these settings: 'Load settings...' (Export panel) in %s." % APP_NAME,
                  u"SETTINGS: " + json.dumps(s["settings"])]
        try:
            f = codecs.open(path, "w", "utf-8")
            f.write(u"\n".join(lines) + u"\n")
            f.close()
        except (Exception, JavaException):
            report_error("writing the export log " + path)
        return path


def own_range_reason(cs, bit_depth):
    """Why an image can't use its channel's 'One range for all images' and gets its own
    Auto range instead, or '' if it can (or if auto-scaling each image was chosen)."""
    if cs["mode"] == "auto":
        return ""
    if cs["lo"] is None:
        return "AUTO-SCALED ON ITS OWN: no range was set"
    if cs["bits"] not in (None, bit_depth):
        return "AUTO-SCALED ON ITS OWN: %d-bit image, range set on %s-bit" % (bit_depth, cs["bits"])
    return ""


def without_range(chans, items):
    """Names of the image channels these jobs would write with 'One range for all
    images' chosen but no range known yet (no image of the channel shown so far)."""
    used = set()
    for it in items:                          # (key, kind, channel, source(s), ...)
        used |= set([it[2]]) if it[1] == "channel" else set(it[3])
    return [chans[c]["name"] for c in sorted(used)
            if chans[c]["mode"] != "auto" and chans[c]["lo"] is None and not chans[c]["outline"]]


def same_names(dsts, sources):
    """(export file, source) pairs whose export file is already used by another job."""
    seen, clash = set(), []
    for d, src in zip(dsts, sources):
        n = os.path.normcase(d)
        if n in seen:
            clash.append((d, os.path.basename(src)))
        seen.add(n)
    return clash


def log_path_for(out_dir, stamp):
    """export_log_<stamp>.txt, or _2, _3... if that name is taken (two exports ending
    in the same second must not overwrite each other's record)."""
    taken = set(n.lower() for n in os.listdir(out_dir)) if os.path.isdir(out_dir) else set()
    name, n = "export_log_%s.txt" % stamp, 2
    while name.lower() in taken:
        name, n = "export_log_%s_%d.txt" % (stamp, n), n + 1
    return os.path.join(out_dir, name)
