"""Setup window: folder, channels, check list of every file; scanning and filtering."""

import os

from java.awt import BorderLayout, Dimension, GridLayout
from java.lang import Exception as JavaException, Thread
from javax.swing import (BorderFactory, Box, BoxLayout, DefaultListModel, JButton, JCheckBox,
                         JDialog, JLabel, JPanel, JTextField)

from plate_studio_parts.config import APP_NAME, DEFAULT_LUTS, IMAGE_FOLDER, MAX_CHANNELS
from plate_studio_parts.core import (clean_path, detect_terms, filter_paths, list_images,
                                     norm)
from plate_studio_parts.ui import (BG, WARN, _Run, card, choose_folder, file_list,
                                   fit_panel, hint, label, on_ui, primary, report_error,
                                   row, safe)


class SetupMixin(object):
    """Part of PlateStudio (see app.py)."""

    def build_setup(self):
        """Setup window: folder, channels, and a check of where every file went.
        Opens by itself when no folder is known; 'Setup...' reopens it."""
        self.setup = JDialog(self.frame, APP_NAME + ": Setup", False)
        self.setup.setDefaultCloseOperation(JDialog.HIDE_ON_CLOSE)
        scan = safe(lambda e: self.load_images())
        self.import_field = JTextField("", 36, actionPerformed=scan)
        self.recursive_cb = JCheckBox("Include subfolders", actionPerformed=scan)
        self.ext_field = JTextField("", 11, actionPerformed=scan)
        self.exclude_field = JTextField("", 9, actionPerformed=safe(lambda e: self.apply_filter()))
        self.exclude_field.setToolTipText("Files whose name contains one of these (comma-separated) "
                                          "are ignored, e.g. thumb")
        folder = card(1, "Folder", [
            row(self.import_field,
                JButton("Browse...", actionPerformed=safe(lambda e: self.choose_import()))),
            row(self.recursive_cb, JLabel("   File types"), self.ext_field,
                JLabel("   Ignore names with"), self.exclude_field,
                JButton("Rescan", actionPerformed=scan)),
        ])
        self.channel_rows = JPanel()
        self.channel_rows.setOpaque(False)
        self.channel_rows.setLayout(BoxLayout(self.channel_rows, BoxLayout.Y_AXIS))
        self.add_btn = JButton("+ Channel", actionPerformed=safe(lambda e: self.add_channel()))
        heading = lambda text, w: label("<html><b>%s</b></html>" % text, w)
        channels = card(2, "Channels", [
            row(label("", 16), heading("Name", 120), heading("Contains", 98),
                heading("Outline", 60), heading("Files found", 190)),
            self.channel_rows,
            row(self.add_btn, JButton("Apply", actionPerformed=safe(
                lambda e: self.apply_channel_settings())),
                JButton("Detect channels", actionPerformed=safe(lambda e: self.detect_channels()))),
            row(hint("Channels are read from the file names when a folder is opened (Detect "
                     "channels: again). Terms never match the well or field (A01, f00).")),
        ])
        self.all_count = hint("No folder scanned yet.")
        self.all_list, scroll = file_list(260, 640)
        self.watch(self.all_list, self.pick_file)
        check = card(3, "Check: every file and where it went", [row(self.all_count), scroll],
                     grow=True)
        self.setup_summary = JLabel(" ")
        self.setup_msg = JLabel(" ")             # Setup's own message line
        self.setup_msg.setForeground(WARN)
        done = primary("Done", safe(lambda e: self.setup_done()))
        done.setPreferredSize(Dimension(120, 34))
        texts = JPanel(GridLayout(2, 1, 0, 2))
        texts.setOpaque(False)
        texts.add(self.setup_summary)
        texts.add(self.setup_msg)
        bottom = fit_panel(BorderLayout(10, 0))   # keeps its height: Setup's spare height
                                                  # goes to the file list
        bottom.add(texts, BorderLayout.CENTER)
        bottom.add(done, BorderLayout.EAST)
        body = JPanel()
        body.setBackground(BG)
        body.setLayout(BoxLayout(body, BoxLayout.Y_AXIS))
        body.setBorder(BorderFactory.createEmptyBorder(10, 10, 10, 10))
        for k, part in enumerate([folder, channels, check, bottom]):
            if k:
                body.add(Box.createRigidArea(Dimension(0, 10)))
            part.setAlignmentX(0.0)
            body.add(part)
        self.setup.getContentPane().add(body)

    def open_setup(self):
        if not self.setup.isVisible():
            self.setup.pack()
            self.setup.setLocationRelativeTo(self.frame)
        self.setup.setVisible(True)
        self.setup.toFront()

    def scan_wanted(self):
        """(folder, subfolders?, file types) as typed in Setup."""
        return (norm(clean_path(self.import_field.getText()) or "."),
                bool(self.recursive_cb.isSelected()), self.ext_field.getText().strip())

    def setup_done(self):
        """Done = use everything typed in Setup (Enter not needed): rescan if the
        folder, subfolders or file types changed, else re-filter if 'Ignore names
        with' changed; close Setup once the files are sorted."""
        folder = clean_path(self.import_field.getText())
        if not folder or not os.path.isdir(folder):
            self.say("Choose an image folder first (Browse..., or paste its path)."
                     if not folder else "Folder not found: " + folder)
            return
        if self.scan_wanted() != self.scanned:
            self.apply_channel_settings(regroup=False)
            self.load_images(close_setup=True)       # closes Setup when the scan is done
            return
        if self.exclude_field.getText() != self.filtered_with:
            self.apply_channel_settings(regroup=False)
            self.apply_filter()
        else:
            self.apply_channel_settings()
        self.close_setup()

    def close_setup(self):
        self.close_after_scan = False
        self.setup.setVisible(False)
        self.frame.toFront()

    def choose_import(self):
        folder = choose_folder(self.setup, "Choose the folder with your images",
                               self.import_field.getText(), True, IMAGE_FOLDER)
        if folder:
            self.import_field.setText(folder)
            self.load_images()

    def load_images(self, close_setup=False):
        root = clean_path(self.import_field.getText())
        self.import_field.setText(root)
        self.close_after_scan = close_setup
        if not os.path.isdir(root):
            self.say("Import folder not found: " + root)
            return
        if self.root is not None and norm(root) != norm(self.root):
            self.hidden = set()           # another experiment: every well shown again
        recursive, exts = self.recursive_cb.isSelected(), self.ext_field.getText()
        wanted = self.scan_wanted()
        export_dir = clean_path(self.export_field.getText())
        self.scan_token += 1
        token = self.scan_token
        self.say("Scanning folder...")

        def scan():                       # background: big network folders don't freeze the window
            try:
                found, skipped = list_images(root, recursive, exts, skip=[export_dir])
            except (Exception, JavaException):
                report_error("scanning " + root)
                on_ui(lambda: setattr(self, "close_after_scan", False))
                return
            on_ui(lambda: self.scan_done(token, root, found, skipped, wanted))
        Thread(_Run(scan)).start()

    def scan_done(self, token, root, found, skipped, wanted):
        if token != self.scan_token:      # a newer scan was started meanwhile
            return
        self.root, self.all_paths, self.scanned = root, found, wanted
        detected = False
        if not any(ch.term() for ch in self.channels) and norm(root) != self.detected_in:
            self.detected_in = norm(root)       # once per folder: nothing typed yet, so read
            self.filtered_with = self.exclude_field.getText()   # the channels from the names
            self.paths = filter_paths(self.all_paths, root, self.filtered_with)
            detected = self.detect_channels(auto=True)    # (sorts the files itself)
        if not detected:
            self.apply_filter()                 # files sorted once either way
        notes = []
        if skipped:
            notes.append("%d export folder(s) skipped (e.g. %s)"
                         % (len(skipped), os.path.relpath(skipped[0], root)))
        hidden = [w for w in self.plate.info if w in self.hidden]
        if self.hidden_from_log and hidden:
            notes.append("%d well(s) hidden by the loaded settings" % len(hidden))
        self.hidden_from_log = False
        if notes:
            self.say("  -  ".join([self.status.getText().strip()] + notes))
        if self.close_after_scan:
            if self.all_keys and not detected:
                self.close_setup()
            else:                    # nothing usable, or channels just proposed: stay in
                self.close_after_scan = False    # Setup to check / rename them

    def apply_filter(self):
        """Leave out files named in 'Ignore names with', then sort into image sets."""
        if self.root is None:
            self.say("Choose an image folder in Setup first.")
            return
        self.filtered_with = self.exclude_field.getText()
        self.paths = filter_paths(self.all_paths, self.root, self.filtered_with)
        self.update_header()
        self.regroup()

    def detect_channels(self, auto=False):
        """Channel rows from the markers in the file names (d0, d1, d2...): channels with
        a term are kept as they are, those without one are replaced, missing markers
        are added (named after the marker: rename them, e.g. DAPI)."""
        if self.root is None:
            self.say("Choose an image folder first.")
            return False
        terms = detect_terms(self.paths, self.root, MAX_CHANNELS)
        if not terms:
            if not auto:
                self.say("No clear channel marker in the file names: type each channel's "
                         "term under Channels.")
            return False
        kept = [ch for ch in self.channels if ch.term()]
        used = set(ch.term().lower() for ch in kept)
        new = [t for t in terms if t.lower() not in used]
        if not new:
            self.say("Channels already match the file names: %s." % ", ".join(terms))
            return False
        records = [ch.to_dict() for ch in kept]
        for t in new[:max(0, MAX_CHANNELS - len(records))]:
            records.append({"name": t, "term": t,
                            "lut": DEFAULT_LUTS[len(records) % len(DEFAULT_LUTS)]})
        self.set_channels(records)
        self.say("Found %d channel%s in the file names (%s): rename them under 2 Channels "
                 "(e.g. DAPI)%s." % (len(new), "s" if len(new) > 1 else "", ", ".join(new),
                                     "" if len(records) - len(kept) == len(new)
                                     else "; maximum %d channels" % MAX_CHANNELS))
        return True

    # --- check list (every file and where it went)
    def fill_lists(self, terms, conflicts):
        """Setup's check list (every file + its channel) and each channel's count."""
        where = {}                           # path -> (set key, channel)
        for key in self.all_keys:
            for c, p in self.sets[key].items():
                where[p] = (key, c)
        kept, ignored = set(self.paths), set(conflicts)
        self.all_where = [where.get(p) for p in self.all_paths]
        self.path_row = dict((p, i) for i, p in enumerate(self.all_paths))
        rows = []
        for p, w in zip(self.all_paths, self.all_where):
            rel = os.path.relpath(p, self.root)
            rows.append((self.channels[w[1]].name()[:12] if w else "duplicate" if rel in ignored
                         else "ignored" if p not in kept else "-", rel))
        width = max([len(t) for t, r in rows] or [0])
        model = DefaultListModel()
        for t, r in rows:                    # channel first: visible even in a narrow window
            model.addElement("%-*s  %s" % (width, t, r))
        self.updating = True
        self.all_list.setModel(model)
        self.updating = False
        used = len([w for w in self.all_where if w])
        self.all_count.setText("%d files: %d in a channel, %d ignored, %d in no channel"
                               % (len(self.all_paths), used, len(self.all_paths) - len(self.paths),
                                  len(self.paths) - used))
        for c, ch in enumerate(self.channels):
            ch.show_file_count(terms[c], len([1 for key in self.all_keys if c in self.sets[key]]))

    def pick_file(self, i):
        """Setup check list click: show that file (its well is shown again if hidden)."""
        w = self.all_where[i] if i < len(self.all_where) else None
        if w is None:
            self.say("This file is not in any channel (see its tag).")
            return
        key, c = w
        if key not in self.key_index:
            self.set_wells_hidden([self.key_well[key]], False)
        if self.key_index[key] != self.index:
            self.show_index(self.key_index[key])
        self.tabs.setSelectedIndex(c)
