"""Image sets, plate wells, fields and Previous / Next."""

import os
import traceback

from ij import IJ
from java.lang import Exception as JavaException, Thread
from javax.swing import ButtonGroup, JToggleButton, Timer as SwingTimer

from plate_studio_parts.config import APP_NAME
from plate_studio_parts.core import (group_by_channel, html_escape, parse_well, plate_shape,
                                     set_order, set_problems)
from plate_studio_parts.imaging import read_image
from plate_studio_parts.ui import _On, _Run, on_ui, relayout, report_error


KEEP = "keep"     # read result meaning: this channel already shows that file


class BrowseMixin(object):
    """Part of PlateStudio (see app.py)."""

    def regroup(self):
        """Sort the files into image sets (one file per channel), place them on the
        plate, and show the same set as before if it still exists."""
        terms = self.active_terms()
        if self.root is None:
            for ch, t in zip(self.channels, terms):
                ch.show_file_count(t, 0)
            return
        prev_key = self.keys[self.index] if 0 <= self.index < len(self.keys) else None
        prev_files = set(self.sets.get(prev_key, {}).values()) if prev_key else set()
        self.sets, conflicts = group_by_channel(self.paths, self.root, terms)
        self.all_keys = sorted(self.sets, key=set_order)
        self.key_well = dict((k, parse_well(k)[0]) for k in self.all_keys)
        self.key_field = dict((k, parse_well(k)[1]) for k in self.all_keys)
        self.well_keys = {}                  # well -> its image sets, in browse order
        for k in self.all_keys:
            self.well_keys.setdefault(self.key_well[k], []).append(k)
        new_conflicts = conflicts and tuple(conflicts) != self.last_conflicts
        self.last_conflicts = tuple(conflicts)
        if new_conflicts:
            IJ.log(APP_NAME + " - files that share a set and channel with another "
                   "file (make the channel terms more specific):\n  " + "\n  ".join(conflicts))
        active = [c for c, t in enumerate(terms) if t is not None]
        info = {}                       # plate: well -> [sets, a channel missing?]
        complete = 0
        for key in self.all_keys:
            whole = all(c in self.sets[key] for c in active)
            complete += whole
            w = self.key_well[key]
            if w is not None:
                n = info.setdefault(w, [0, False])
                n[0] += 1
                n[1] = n[1] or not whole
        self.plate.info = info
        self.plate.set_shape(*plate_shape(info.keys()) if info else (8, 12))
        self.plate.revalidate()
        self.plate.message = ("No well names (like A01) in these file names: use Previous / Next."
                              if self.all_keys else "No image set: check the channel terms in Setup.")
        self.fill_lists(terms, conflicts)
        msg = "%d image sets in %d wells, %d with all channels" % (len(self.all_keys), len(info),
                                                                     complete)
        if conflicts:
            msg += "  -  %d file(s) ignored, see Log window" % len(conflicts)
        self.setup_summary.setText(msg)
        names = dict((c, self.channels[c].name()) for c in active if terms[c])
        problems = set_problems(self.all_keys, self.sets, self.key_well, self.key_field, names)
        same = tuple(set_problems(self.all_keys, self.sets, self.key_well, self.key_field,
                                  dict((c, c) for c in names)))   # renaming: not logged again
        if problems and same != self.last_problems:
            IJ.log(APP_NAME + " - check the channel terms:\n  " + "\n  ".join(problems))
        self.last_problems = same
        self.index = -1
        keep = prev_key
        if prev_key not in self.sets and prev_files:     # terms changed: same files, new key
            keep = ([k for k in self.all_keys if prev_files & set(self.sets[k].values())]
                    or [None])[0]
        self.update_visible(keep)
        if not self.all_keys:
            self.say("No image set: check the channel terms in Setup.")
        elif problems:              # shown in Setup (orange) and the status bar; all in the Log
            self.say("Check: " + problems[0] + ("  (+%d more, see Log window)" % (len(problems) - 1)
                                                if len(problems) > 1 else ""))
        else:
            self.say(msg)

    def update_visible(self, keep=None):
        """Browse list = the image sets of the shown wells (+ sets without a well).
        Shows set 'keep' (or the nearest shown one), else the first."""
        current = self.keys[self.index] if 0 <= self.index < len(self.keys) else None
        if keep is None:
            keep = current
        self.keys = [k for k in self.all_keys if self.key_well[k] not in self.hidden]
        self.key_index = dict((k, i) for i, k in enumerate(self.keys))
        self.keys_version += 1
        if self.prefetched and self.prefetched[0] not in self.key_index:
            self.prefetched = None                # read ahead for a set gone or hidden
        self.update_auto_buttons()
        self.plate.hidden = set(self.hidden)
        self.plate.repaint()
        any_well = any(self.key_well.values())
        self.export_all_btn.setText("Export %s (%d sets)" % ("shown wells" if any_well else "all",
                                                              len(self.keys)))
        if not self.keys:
            self.index = -1
            self.load_token += 1                         # drop a load in progress
            self.pos_label.setText("0 / 0")
            self.plate.current = None
            self.update_fields()
            for ch in self.channels:
                ch.load(None)
            self.show_selected()
            return
        target = 0
        if keep in self.key_index:
            target = self.key_index[keep]
        elif keep in self.sets:                          # hidden now: the next shown set
            later = self.all_keys[self.all_keys.index(keep):]
            target = self.key_index[([k for k in later if k in self.key_index]
                                     or [self.keys[-1]])[0]]
        if self.keys[target] == current:
            self.index = target
            self.sync_lists()                            # same set: nothing to reload
        else:
            self.show_index(target)

    # --- plate
    def go_to_well(self, well):
        """Plate click: first image set of that well (shown again if it was hidden)."""
        first = (self.well_keys.get(well) or [None])[0]
        if first is None:
            return
        if well in self.hidden:
            self.set_wells_hidden([well], False, keep=first)    # shown once, already there
        elif self.key_index[first] != self.index:
            self.show_index(self.key_index[first])

    def set_wells_hidden(self, wells, hide, keep=None):
        for w in wells:
            if hide:
                self.hidden.add(w)
            else:
                self.hidden.discard(w)
        self.update_visible(keep)
        self.say("%d of %d wells shown, %d image sets." % (
            len([w for w in self.plate.info if w not in self.hidden]), len(self.plate.info),
            len(self.keys)))

    def set_all_hidden(self, hide):
        self.set_wells_hidden(list(self.plate.info), hide)

    def wells_text(self, current_only=False):
        """Which wells are shown, for the export log."""
        if current_only:
            key = self.keys[self.index]
            return "%s (current image set only)" % (self.key_well[key] or key)
        wells = sorted(self.plate.info)
        hidden = [w for w in wells if w in self.hidden]
        if not wells:
            return "no well names in the file names: all image sets"
        if not hidden:
            return "all %d wells (%s)" % (len(wells), ", ".join(wells))
        return "%s  (hidden: %s)" % (", ".join(w for w in wells if w not in self.hidden) or "none",
                                     ", ".join(hidden))

    def update_fields(self):
        """One button per field of the well on screen (rebuilt only when the set
        on screen or the browse list changed, not on a tab switch)."""
        key = self.keys[self.index] if 0 <= self.index < len(self.keys) else None
        if getattr(self, "fields_for", None) == (key, self.keys_version):
            return
        self.fields_for = (key, self.keys_version)
        self.fields_row.removeAll()
        well = self.key_well.get(key) if key else None
        if well is not None:
            group = ButtonGroup()
            for n, k in enumerate(self.well_keys[well]):      # this well's sets (all shown)
                field = self.key_field[k]
                b = JToggleButton("f" + field if field else str(n + 1), k == key)
                b.setToolTipText(k)
                b.addActionListener(_On(lambda e, i=self.key_index[k]: self.show_index(i)))
                group.add(b)
                self.fields_row.add(b)
        relayout(self.fields_row)

    def update_auto_buttons(self):
        """'Auto from N images' samples the shown wells: N as it will be."""
        for c, ch in enumerate(self.channels):
            ch.show_sample_size(len([1 for key in self.keys if c in self.sets[key]]))

    def watch(self, jlist, pick):
        jlist.addListSelectionListener(_On(lambda e: self.on_list_select(e, jlist, pick)))

    def on_list_select(self, event, jlist, pick):
        """Wait until the selection settles (holding an arrow key would otherwise
        load every image set on the way)."""
        if self.updating or event.getValueIsAdjusting():
            return
        self.picked = (jlist, pick)
        if getattr(self, "list_timer", None) is None:
            self.list_timer = SwingTimer(150, _On(lambda e: self.on_list_settled()))
            self.list_timer.setRepeats(False)
        self.list_timer.restart()

    def on_list_settled(self):
        if self.closed:
            return
        jlist, pick = self.picked
        i = jlist.getSelectedIndex()
        if i >= 0:
            pick(i)

    def sync_lists(self):
        """Plate ring, field buttons, position, and the file in Setup's check list."""
        self.sync_position()
        self.sync_file_list()

    def sync_position(self):
        """Plate ring, position and field buttons of the set chosen (before it loads)."""
        key = self.keys[self.index] if 0 <= self.index < len(self.keys) else None
        well, field = (self.key_well[key], self.key_field[key]) if key else (None, None)
        self.plate.current = well
        self.plate.repaint()
        if key:
            where = "%s  f%s" % (well, field) if well and field else (well or "")
            self.pos_label.setText("<html><center><b>%s</b><br>%d / %d</center></html>"
                                   % (html_escape(where), self.index + 1, len(self.keys)))
        self.update_fields()

    def sync_file_list(self):
        """Select the file on screen in Setup's check list."""
        ch = self.selected_channel()
        path = ch.path if ch is not None else None
        self.updating = True
        j = self.path_row.get(path, -1)
        if j < 0:
            self.all_list.clearSelection()
        else:
            self.all_list.setSelectedIndex(j)
            self.all_list.ensureIndexIsVisible(j)
        self.updating = False

    def step(self, delta):
        if self.keys:
            if self.index < 0:
                self.show_index(0)
            else:
                self.show_index((self.index + delta) % len(self.keys))   # wraps around

    def show_index(self, i):
        """Show image set i in every channel window; failures are reported, not silent."""
        try:
            self._show_index(i)
        except (Exception, JavaException) as e:
            IJ.log(APP_NAME + " - could not display image:\n" + traceback.format_exc())
            self.say("Could not display this image set: %s (details in the Fiji Log window)" % e)

    def _show_index(self, i):
        """Show image set i. Files are read in a background thread (the channel on
        screen first) and shown when ready; a newer click makes an older read stop.
        Files already loaded, or read ahead by prefetch_next, are not read again."""
        if self.closed:
            return
        key = self.keys[i]
        self.index = i
        self.set_label.set_note("Image set: " + key)
        self.sync_position()
        self.load_token += 1
        token = self.load_token
        files = self.sets[key]
        selected = self.selected_channel()
        ahead = {}
        if self.prefetched and self.prefetched[0] == key:    # read ahead: use it once
            ahead, self.prefetched = self.prefetched[1], None
        results, jobs = {}, []
        for c in sorted(range(len(self.channels)), key=lambda c: self.channels[c] is not selected):
            ch, path = self.channels[c], files.get(c)
            if path is None:
                results[c] = None
            elif path == ch.path and ch.imp is not None:
                results[c] = KEEP                            # already on screen
            elif ahead.get(path) is not None:
                results[c] = ahead[path]
            else:
                jobs.append((c, path, ch.needs_auto(), ch.is_outline()))
        if not jobs:
            self.apply_set(token, key, results)
            return
        self.say("Loading %s ..." % key)

        def work():                       # background: files only, no widgets
            for c, path, need_auto, outline in jobs:
                if token != self.load_token:
                    return                # a newer click: stop reading
                try:
                    results[c] = read_image(path, need_auto, outline)
                except (Exception, JavaException):
                    report_error("reading " + os.path.basename(path))
                    results[c] = None     # shown as 'Could not open', the others still load
            on_ui(lambda: self.apply_set(token, key, results))
        Thread(_Run(work)).start()

    def apply_set(self, token, key, results):
        """Swing thread: show the files read for image set 'key' (if still wanted)."""
        if self.closed or token != self.load_token or key not in self.sets:
            return
        files = self.sets[key]
        for c, ch in enumerate(self.channels):
            r = results.get(c)
            if r is not KEEP:
                ch.apply_read(files.get(c), r)
        self.sync_file_list()
        self.update_pixel_size_info()
        self.show_selected()
        self.say("Showing " + key)
        self.prefetch_next()

    def prefetch_next(self):
        """Read the next image set in the background, so 'Next' is usually instant.
        Only one set is kept ahead (memory stays bounded)."""
        if self.closed or len(self.keys) < 2 or self.index < 0:
            return
        key = self.keys[(self.index + 1) % len(self.keys)]
        if self.prefetched and self.prefetched[0] == key:
            return                        # already read ahead
        token = self.load_token
        files = self.sets[key]
        jobs = [(files[c], ch.needs_auto(), ch.is_outline())
                for c, ch in enumerate(self.channels) if c in files]

        def work():
            got = {}
            for path, need_auto, outline in jobs:
                if token != self.load_token:
                    return                # the user moved on: not needed
                try:
                    got[path] = read_image(path, need_auto, outline)
                except (Exception, JavaException):
                    return                # read again (and reported) if the user goes there
            if token == self.load_token:
                self.prefetched = (key, got)
        Thread(_Run(work)).start()
