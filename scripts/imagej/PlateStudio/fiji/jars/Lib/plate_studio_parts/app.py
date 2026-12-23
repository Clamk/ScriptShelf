"""The main window: builds it, ties the parts together, start-up."""

import os
import shutil
import threading

from ij import IJ, Prefs
from java.awt import (BorderLayout, CardLayout, Color, Dimension, Frame,
                      GraphicsEnvironment, GridLayout, Insets)
from java.lang import Integer, Exception as JavaException
from javax.swing import (BorderFactory, Box, BoxLayout, JButton, JCheckBox, JFrame, JLabel,
                         JOptionPane, JPanel, JProgressBar, JScrollPane, JTabbedPane,
                         JTextField, SwingUtilities)

from plate_studio_parts.config import (APP_NAME, BLEND_LABELS, DEFAULT_LUTS, FORMATS, LAYOUT,
                                       MAX_CHANNELS, MERGE_NAME_WIDTH, MICRON,
                                       MENU_FOLDER, NOTE_WIDTH, OLD_NAME, OLD_PREF,
                                       OLD_PROGRAM, OLD_STARTER, PLATE_WIDTH, STARTER,
                                       SCALEBAR_COLORS, SCALEBAR_POSITIONS, SIDE_HEIGHT,
                                       SIDE_WIDTH)
from plate_studio_parts.imaging import available_luts
from plate_studio_parts.ui import (BG, LINE, Column, Note, PlatePanel, ViewerPanel,
                                   WINDOW_TITLE, _Dot, _ERRORS, _On, _OnClose, _Run, card,
                                   combo, filler, hint, label, primary, relayout, row,
                                   safe, section, split, stretch)
from plate_studio_parts.channel import Channel
from plate_studio_parts.setup_window import SetupMixin
from plate_studio_parts.browse import BrowseMixin
from plate_studio_parts.display import DisplayMixin
from plate_studio_parts.settings import SettingsMixin
from plate_studio_parts.export import ExportMixin


class PlateStudio(SetupMixin, BrowseMixin, DisplayMixin, SettingsMixin, ExportMixin):
    """The main window. Its methods are spread over the mixins:
    setup_window, browse, display, settings, export."""

    def __init__(self):
        self.root = None          # import folder
        self.all_paths = []       # every image found
        self.paths = []           # images not ignored ('Ignore names with')
        self.sets = {}            # image sets: {key: {channel index: path}}
        self.all_keys = []        # every image set, in plate order
        self.keys = []            # image sets of the shown wells = the browse list
        self.key_well = {}        # set key -> well ('A01') or None
        self.key_field = {}       # set key -> field ('02') or None
        self.well_keys = {}       # well -> its image sets
        self.key_index = {}       # set key -> position in self.keys
        self.path_row = {}        # file -> row in Setup's check list
        self.load_token = 0       # newest image-set load; older background reads are dropped
        self.prefetched = None    # (set key, {file: read result}) read ahead for 'Next'
        self.closed = False       # window closed: nothing new starts, memory released
        self.keys_version = 0     # bumped when the browse list changes (field buttons)
        self.hidden = set()       # wells hidden on the plate
        self.index = -1           # position in self.keys
        self.updating = False
        self.luts = available_luts()
        self.channels = []
        self.view_overlay = None  # outlines + scale bar drawn on the image shown (tests read it)
        self.export_queue = []    # exports waiting to run, one after another
        self.export_lock = threading.Lock()
        self.exporting = False
        self.pending_files = set()   # files queued/running exports will write
        self.scan_token = 0          # ignores a folder scan made obsolete by a newer one
        self.last_conflicts = None
        self.last_problems = None
        self.detected_in = None   # folder whose channels were read from the names
        self.all_where = []
        self.scanned = None          # (folder, subfolders?, file types) of the last finished scan
        self.filtered_with = None    # 'Ignore names with' text the file list was filtered with
        self.close_after_scan = False   # Setup's Done is waiting for a scan to finish
        self.hidden_from_log = False    # hidden wells came from 'Load settings...'
        self.setup_rows = -1         # channel rows Setup was last sized for
        self.build_window()
        self.build_setup()
        _ERRORS["say"] = self.say         # from now on, errors also show in the status bar
        if Prefs.get(OLD_PREF, ""):       # settings an older version kept: forget them
            try:
                Prefs.set(OLD_PREF, None)     # removes the entry
            except (Exception, JavaException):
                Prefs.set(OLD_PREF, "")       # older ImageJ: empty it instead
        self.apply_settings({}, folders=True)   # every start begins blank
        self.regroup()            # sets each channel's state line

    def set_channels(self, records, regroup=True):
        """Replace all channel tabs by tabs built from settings records."""
        for _ in range(len(self.channels)):
            self.tabs.removeTabAt(0)
        self.channels = []
        for i, d in enumerate(records[:MAX_CHANNELS]):
            ch = Channel(self, d)
            self.channels.append(ch)
            self.tabs.insertTab(ch.name(), None, tab_stub(), None, i)   # before "Composite"
        for ch in self.channels:       # outline targets: saved indices -> tabs
            if ch.pending_targets is not None:
                toks = ch.pending_targets
                for tok in (toks if isinstance(toks, list) else str(toks).split(",")):
                    tok = tok.strip()
                    if tok == "c":
                        ch.targets.add("composite")
                    elif tok.isdigit() and int(tok) < len(self.channels):
                        ch.targets.add(self.channels[int(tok)])
                ch.known_targets = set(self.channels + ["composite"])
            ch.pending_targets = None
        self.rebuild_channel_tickboxes()
        self.tabs.setSelectedIndex(0)
        if regroup:
            self.apply_channel_settings()

    # --- building
    def offer_old_install_cleanup(self):
        """An older version still installed (Report Image Browser, or the 4.2 starter
        directly in Plugins): list its files in the Log window and offer to remove them
        (asked at each start while they are there; nothing is removed without a Yes)."""
        try:
            old = old_install(IJ.getDirectory("imagej"))
        except (Exception, JavaException):
            return                                    # never block the start for this
        if not old:
            return
        listing = "\n".join("  " + p for p in old)
        IJ.log("%s - files of an older version (%s, or %s directly in Plugins) are "
               "still installed:\n%s" % (APP_NAME, OLD_NAME, APP_NAME, listing))
        answer = JOptionPane.showConfirmDialog(
            self.frame,
            "Files of an older version are still in Fiji (%s, the former name,\n"
            "or %s before it moved to Plugins > %s), so the Plugins menu\n"
            "shows it twice. Remove the old files now?\n\n%s\n\n"
            "(Your images and exports are not touched.)"
            % (OLD_NAME, APP_NAME, MENU_FOLDER, listing),
            APP_NAME + ": old version found", JOptionPane.YES_NO_OPTION)
        if answer != JOptionPane.YES_OPTION:
            self.say("An older version is still installed (files listed in the Log window).")
            return
        failed = remove_paths(old)
        if failed:
            IJ.log("%s - could not remove:\n%s" % (APP_NAME, "\n".join("  " + p for p in failed)))
            self.say("Some old files could not be removed: delete them by hand (see Log window).")
        else:
            IJ.log("%s - removed the older version's files." % APP_NAME)
            self.say("Older version removed. Its menu entry goes after Help > Refresh Menus "
                     "(or restarting Fiji).")

    def build_window(self):
        self.frame = JFrame(WINDOW_TITLE)
        self.frame.setDefaultCloseOperation(JFrame.DISPOSE_ON_CLOSE)
        self.frame.addWindowListener(_OnClose(self.on_close))
        # export progress: its own bar at the bottom of the window, always visible
        self.progress = JProgressBar(0, 1)
        self.progress.setStringPainted(True)
        self.progress.setString("No export running")
        self.progress.setPreferredSize(Dimension(420, 22))

        builders = {"plate": self.panel_plate, "viewer": self.panel_viewer,
                    "display": self.panel_display, "scalebar": self.panel_scalebar,
                    "export": self.panel_export}
        placed = sorted(name for names in LAYOUT for name in names)
        if placed != sorted(builders):
            raise ValueError("LAYOUT must list each panel exactly once: "
                             + ", ".join(sorted(builders)))
        columns = JPanel()
        columns.setLayout(BoxLayout(columns, BoxLayout.X_AXIS))
        columns.setBackground(BG)
        columns.setBorder(BorderFactory.createEmptyBorder(10, 10, 10, 10))
        for k, names in enumerate(LAYOUT):
            if "viewer" in names:             # takes the free width
                col = JPanel()
                col.setOpaque(False)
                col.setLayout(BoxLayout(col, BoxLayout.Y_AXIS))
            else:                             # fixed width, height = its content
                width = PLATE_WIDTH if "plate" in names else SIDE_WIDTH
                col = Column(width)
            for n, name in enumerate(names):
                if n:
                    col.add(Box.createRigidArea(Dimension(0, 10)))
                col.add(builders[name]())
            if "viewer" not in names and "plate" not in names:
                col = side_scroll(col, width)     # tall: scrolls (the plate column fits)
            if k:
                columns.add(Box.createRigidArea(Dimension(10, 0)))
            columns.add(col)

        # top bar: what is loaded + the way back to Setup
        self.header_label = JLabel(" ")
        top = JPanel(BorderLayout(10, 0))
        top.setBackground(Color.WHITE)
        top.setBorder(BorderFactory.createCompoundBorder(
            BorderFactory.createMatteBorder(0, 0, 1, 0, LINE),
            BorderFactory.createEmptyBorder(6, 12, 6, 10)))
        top.add(self.header_label, BorderLayout.CENTER)
        top.add(JButton("Setup...", actionPerformed=safe(lambda e: self.open_setup())),
                BorderLayout.EAST)

        self.status = JLabel(" Open Setup to choose a folder.")
        bottom = JPanel(BorderLayout(10, 0))
        bottom.setBackground(Color(0xEC, 0xEC, 0xEC))
        bottom.setBorder(BorderFactory.createCompoundBorder(
            BorderFactory.createMatteBorder(1, 0, 0, 0, Color.LIGHT_GRAY),
            BorderFactory.createEmptyBorder(4, 6, 4, 6)))
        bottom.add(self.status, BorderLayout.CENTER)        # messages
        bottom.add(self.progress, BorderLayout.EAST)        # export progress
        self.frame.getContentPane().add(top, BorderLayout.NORTH)
        self.frame.getContentPane().add(columns, BorderLayout.CENTER)
        self.frame.getContentPane().add(bottom, BorderLayout.SOUTH)

    def update_header(self):
        chans = "    ".join("%s %s" % (ch.name(), ch.term()) for ch in self.channels)
        where = os.path.basename(self.root.rstrip("\\/")) if self.root else "no folder"
        self.header_label.setText("%s      %s" % (where, chans))

    def on_close(self):
        """Window closed: release everything it holds (images, caches, read-ahead, the
        picture shown); nothing new starts. A running export still finishes."""
        self.closed = True
        self.load_token += 1                 # loads in progress: dropped
        self.prefetched = None
        for name in ("list_timer", "comp_timer", "redraw_timer"):
            timer = getattr(self, name, None)
            if timer is not None:
                timer.stop()
        for ch in self.channels:
            ch.release()
        if _ERRORS["say"] == self.say:       # the error hook must not keep this window alive
            _ERRORS["say"] = None
        self.view.show_message("Closed")     # lets go of the picture shown
        self.view_overlay = None
        self.setup.dispose()
        if self.exporting:
            IJ.showStatus(APP_NAME + ": the export still running will finish in the background.")

    def show_window(self):
        """Main window, with Setup on top (every start begins blank)."""
        self.frame.pack()
        try:                                  # never larger than the screen
            screen = GraphicsEnvironment.getLocalGraphicsEnvironment().getMaximumWindowBounds()
            size = self.frame.getSize()
            self.frame.setSize(min(size.width, screen.width - 20),
                               min(size.height, screen.height - 20))
            self.frame.setLocation(screen.x + 10, screen.y + 10)
        except (Exception, JavaException):
            self.frame.setLocation(20, 80)
        self.frame.setVisible(True)
        self.open_setup()

    def panel_plate(self):
        """Column 1: the plate (go to a well / show or hide wells), its fields,
        Previous / Next."""
        self.plate = PlatePanel(self)
        self.fields_row = JPanel(GridLayout(0, 6, 3, 3))      # one button per field
        self.fields_row.setOpaque(False)
        self.fields_box = section("Fields", [row(JLabel("Fields of this well")), self.fields_row])
        self.pos_label = JLabel("0 / 0", JLabel.CENTER)
        nav = JPanel(BorderLayout(6, 0))
        nav.setOpaque(False)
        nav.add(JButton("< Previous", actionPerformed=safe(lambda e: self.step(-1))), BorderLayout.WEST)
        nav.add(self.pos_label, BorderLayout.CENTER)
        nav.add(JButton("Next >", actionPerformed=safe(lambda e: self.step(1))), BorderLayout.EAST)
        legend = hint("<html><font color='#2f63b5'>&#9679;</font> shown &nbsp; "
                      "<font color='#c9d8ee'>&#9679;</font> hidden &nbsp; "
                      "<font color='#e8890c'>&#9675;</font> on screen<br>"
                      "<font color='#b06a00'>&#9679;</font> a channel is missing</html>")
        return card(1, "Plate", [
            row(self.plate),
            row(legend),
            row(hint("<html>Click: go to a well.<br>Right-click or right-drag: show / hide.</html>")),
            row(JButton("Show all", actionPerformed=safe(lambda e: self.set_all_hidden(False))),
                JButton("Hide all", actionPerformed=safe(lambda e: self.set_all_hidden(True)))),
            self.fields_box,
            filler(),
            stretch(nav, 40),
        ], grow=True)

    def panel_scalebar(self):
        refresh = lambda e: self.refresh_scale_bars()
        self.sb_cb = JCheckBox("Show", actionPerformed=safe(refresh))
        self.sb_len = JTextField("", 4, actionPerformed=safe(refresh))
        self.sb_px = JTextField("", 6, actionPerformed=safe(refresh))
        self.sb_label_cb = JCheckBox("Length label", actionPerformed=safe(refresh))
        self.sb_pos = combo(SCALEBAR_POSITIONS)
        self.sb_color = combo(SCALEBAR_COLORS)
        self.sb_pos.addActionListener(_On(refresh))
        self.sb_color.addActionListener(_On(refresh))
        self.sb_px.setToolTipText("Leave empty to use the pixel size stored in the file")
        self.sb_info = Note(NOTE_WIDTH)
        return card(4, "Scale bar", [
            row(self.sb_cb, self.sb_len, JLabel(MICRON), self.sb_label_cb),
            row(self.sb_pos, self.sb_color),
            row(JLabel("Pixel size"), self.sb_px, JLabel(MICRON + "/px")),
            row(self.sb_info),
        ])

    def panel_viewer(self):
        """Column 2: one tab per channel + Composite above the image; zoom tools below."""
        self.tabs = JTabbedPane()
        self.tabs.setTabLayoutPolicy(JTabbedPane.SCROLL_TAB_LAYOUT)   # one row, scrolls
        self.tabs.addTab("Composite", tab_stub())
        self.tabs.addChangeListener(_On(lambda e: self.on_tab_change()))
        strip = JPanel(BorderLayout())
        strip.setOpaque(False)
        strip.add(self.tabs, BorderLayout.CENTER)
        self.view_title = JLabel(" ")
        self.view = ViewerPanel(on_pixel=self.update_readout, on_zoom=self.update_zoom_label)
        self.view.setAlignmentX(0.0)
        self.zoom_label = JLabel("100 %", JLabel.CENTER)
        self.zoom_label.setPreferredSize(Dimension(48, 20))
        self.view_sb_cb = JCheckBox("Scale bar", actionPerformed=safe(lambda e: self.on_view_scale_bar()))
        self.view_sb_cb.setToolTipText("Show the scale bar (set it up under 4 Scale bar)")
        tools = row(small("-", lambda e: self.view.zoom_by(1 / 1.5), "Zoom out"), self.zoom_label,
                    small("+", lambda e: self.view.zoom_by(1.5), "Zoom in"),
                    small("Fit", lambda e: self.view.fit(), "Whole image"),
                    small("1:1", lambda e: self.view.one_to_one(), "One image pixel per screen pixel"),
                    self.view_sb_cb,
                    small("Open in Fiji", lambda e: self.open_in_fiji(),
                          "A copy of this view as a normal Fiji image (to measure, etc.)"))
        self.view_readout = hint(" ")
        top = JPanel()
        top.setOpaque(False)
        top.setLayout(BoxLayout(top, BoxLayout.Y_AXIS))
        top.add(strip)
        top.add(row(self.view_title))
        below = JPanel(BorderLayout(10, 0))
        below.setOpaque(False)
        below.add(tools, BorderLayout.WEST)
        below.add(row(self.view_readout), BorderLayout.CENTER)
        below.add(row(hint("Drag: move.  Scroll or double-click: zoom.")), BorderLayout.SOUTH)
        body = JPanel(BorderLayout(0, 4))     # the image takes all the height left
        body.setOpaque(False)
        body.add(top, BorderLayout.NORTH)
        body.add(self.view, BorderLayout.CENTER)
        body.add(below, BorderLayout.SOUTH)
        return card(2, "Image", [body], grow=True)

    def on_view_scale_bar(self):
        """The Scale bar tickbox above the image = Show in 4 Scale bar."""
        self.sb_cb.setSelected(self.view_sb_cb.isSelected())
        self.refresh_scale_bars()

    def panel_display(self):
        """Column 3, card 3: the controls of the tab open above the image (range, LUT,
        histogram for a channel; weights and blend for the Composite)."""
        self.display_layout = CardLayout()
        self.display_cards = JPanel(self.display_layout)
        self.display_cards.setOpaque(False)
        self.display_cards.setAlignmentX(0.0)
        self.display_shown = None
        self.display_title = Note(NOTE_WIDTH, italic=False)
        self.composite_panel = self.build_composite_tab()
        return card(3, "Display", [row(self.display_title), self.display_cards])

    def rebuild_display_cards(self):
        """One page per channel + the Composite page; the open tab's page is shown."""
        self.display_cards.removeAll()
        for ch in self.channels:
            self.display_cards.add(ch.panel, card_key(ch))
        self.display_cards.add(self.composite_panel, "composite")
        self.display_shown = None
        self.show_display_card()
        relayout(self.display_cards)

    def show_display_card(self):
        ch = self.selected_channel()
        key = "composite" if ch is None else card_key(ch)
        if key != self.display_shown:
            self.display_layout.show(self.display_cards, key)
            self.display_shown = key
        self.display_title.set_note("Composite" if ch is None else ch.name(),
                                    extra="  (outline layer)" if ch is not None and ch.is_outline()
                                    else "")

    def update_tab_icons(self):
        """Colour dot on each channel tab = its LUT colour (hollow: outline layer)."""
        for i, ch in enumerate(self.channels):
            dot = _Dot(Color(ch.lut().getRGB(255)), ch.is_outline())
            ch.dot.setIcon(dot)
            if i < self.tabs.getTabCount() - 1:
                self.tabs.setIconAt(i, dot)

    def build_composite_tab(self):
        self.blend_combo = combo(BLEND_LABELS)
        self.blend_combo.addActionListener(_On(lambda e: self.composite_changed()))
        self.include_row = JPanel()
        self.include_row.setLayout(BoxLayout(self.include_row, BoxLayout.Y_AXIS))
        self.include_row.setAlignmentX(0.0)
        self.comp_info = Note(NOTE_WIDTH)
        self.set_label = Note(NOTE_WIDTH)
        p = JPanel()
        p.setBackground(Color.WHITE)
        p.setBorder(BorderFactory.createEmptyBorder(2, 0, 4, 0))
        p.setLayout(BoxLayout(p, BoxLayout.Y_AXIS))
        p.add(row(self.set_label))
        p.add(section("Composite (merge of channels)", [
            row(JLabel("Merge (weight):")),
            self.include_row,
            row(label("Blend:", 40), self.blend_combo),
            row(self.comp_info),
        ]))
        p.add(Box.createVerticalGlue())
        return p

    def panel_export(self):
        self.export_field = JTextField("", 16)
        self.format_combo = combo([f[0] for f in FORMATS])
        self.format_combo.setPreferredSize(Dimension(SIDE_WIDTH - 40, 24))
        self.suffix_field = JTextField("", 6)
        self.export_row = JPanel(GridLayout(0, 3, 4, 0))    # one tickbox per channel + Composite
        self.export_row.setOpaque(False)
        self.subfolder_cb = JCheckBox("One subfolder per channel")
        self.comp_export_cb = JCheckBox("Composite")
        self.comp_export_cb.setOpaque(False)
        self.export_one_btn = JButton("Export current set",
                                      actionPerformed=safe(lambda e: self.export(False)))
        self.export_all_btn = primary("Export all (0 sets)", safe(lambda e: self.export(True)))
        load = JButton("Load settings...", actionPerformed=safe(lambda e: self.choose_settings_log()))
        load.setToolTipText("Reuse the settings recorded in an export log")
        return card(5, "Export", [
            row(self.export_field,
                JButton("Browse...", actionPerformed=safe(lambda e: self.choose_export()))),
            row(self.format_combo),
            row(JLabel("Suffix"), self.suffix_field),
            self.export_row,
            row(self.subfolder_cb),
            stretch(self.export_all_btn, 36),
            split(self.export_one_btn, load),
        ])

    # --- channels
    def add_channel(self, regroup=True):
        """Add a channel: a row in Setup and a tab in the main window."""
        if len(self.channels) >= MAX_CHANNELS:
            self.say("Maximum %d channels." % MAX_CHANNELS)
            return
        i = len(self.channels)
        ch = Channel(self, {"name": "Channel %d" % (i + 1),
                            "lut": DEFAULT_LUTS[i % len(DEFAULT_LUTS)]})
        self.channels.append(ch)
        self.tabs.insertTab(ch.name(), None, tab_stub(), None, i)   # before "Composite"
        self.rebuild_channel_tickboxes()
        if regroup:
            self.tabs.setSelectedIndex(i)
            self.apply_channel_settings()

    def remove_channel(self, ch=None):
        """Remove a channel (its Setup row's button; None = the tab open)."""
        if ch is None:
            ch = self.selected_channel()
        if ch is None or ch not in self.channels:
            self.say("Select a channel tab to remove (not the Composite tab).")
            return
        if len(self.channels) == 1:
            self.say("At least one channel is needed.")
            return
        i = self.channels.index(ch)
        self.channels.pop(i)
        self.tabs.removeTabAt(i)
        self.rebuild_channel_tickboxes()
        self.apply_channel_settings()

    def rebuild_channel_tickboxes(self):
        """Per-channel widgets elsewhere: Setup rows, Export ticks, Composite weights."""
        self.channel_rows.removeAll()
        self.export_row.removeAll()
        self.include_row.removeAll()
        for ch in self.channels:
            self.channel_rows.add(ch.setup_row)
            self.export_row.add(ch.export_cb)
            if not ch.is_outline():
                self.include_row.add(ch.merge_row)
        self.export_row.add(self.comp_export_cb)
        for cb in [ch.export_cb for ch in self.channels]:
            cb.setOpaque(False)
        self.update_tab_icons()
        images = self.image_channels()
        for ch in self.outline_layers():
            ch.rebuild_targets(images)
        self.align_merge_names()
        self.rebuild_display_cards()
        relayout(self.channel_rows, self.export_row, self.include_row)
        if len(self.channels) != self.setup_rows:    # resize Setup only when rows changed
            self.setup_rows = len(self.channels)
            self.setup.pack()

    def align_merge_names(self):
        """Composite weights: the name tickboxes share one width (sliders line up), as
        wide as the longest name up to MERGE_NAME_WIDTH; a longer name ends in '...' and
        shows in full as a tooltip (as do the export tickboxes)."""
        boxes = [ch.include_cb for ch in self.image_channels()]
        for ch in self.channels:
            for cb in (ch.include_cb, ch.export_cb):
                cb.setToolTipText(ch.name())
        for cb in boxes:
            cb.setPreferredSize(None)              # measure the name as it is now
        if boxes:
            width = min(MERGE_NAME_WIDTH, max(cb.getPreferredSize().width for cb in boxes))
            for cb in boxes:
                cb.setPreferredSize(Dimension(width, cb.getPreferredSize().height))

    def image_channels(self):
        return [ch for ch in self.channels if not ch.is_outline()]

    def outline_layers(self):
        return [ch for ch in self.channels if ch.is_outline()]

    def on_outline_role(self, ch):
        """A tab was (un)marked as an outline layer."""
        ch.outline_section.setVisible(ch.is_outline())
        self.show_display_card()
        if ch.is_outline():
            ch.export_cb.setSelected(False)     # outline images themselves: not exported by default
            ch.auto_rb.setSelected(True)        # each image's full range: all labels distinct
            ch.on_mode()
        self.rebuild_channel_tickboxes()
        self.show_selected()

    def on_target(self, layer, target, cb):
        if cb.isSelected():
            layer.targets.add(target)
        else:
            layer.targets.discard(target)
        self.refresh_overlays()

    def apply_channel_settings(self, regroup=True):
        """Names and terms changed: update labels, re-sort files into sets."""
        for i, ch in enumerate(self.channels):
            self.tabs.setTitleAt(i, ch.name())
        for ch in self.channels:
            ch.export_cb.setText(ch.name())
            ch.include_cb.setText(ch.name())
        self.rebuild_channel_tickboxes()      # target tickboxes carry tab names
        self.update_header()
        if regroup:
            self.regroup()

    def active_terms(self):
        """A channel with an empty term takes every file only when it is the only
        channel; with several channels it stays inactive until a term is set."""
        if len(self.channels) == 1:
            return [self.channels[0].term()]
        return [ch.term() or None for ch in self.channels]

    def on_tab_change(self):
        """The image and the Display card always follow the selected tab."""
        if self.tabs.getSelectedIndex() >= 0 and getattr(self, "display_cards", None) is not None:
            self.show_display_card()
            self.show_selected()
            self.sync_lists()

    # --- messages
    def say(self, text):
        """Message in the main status bar and in Setup's message line (Setup may
        cover the main window)."""
        self.status.setText(" " + text)
        self.setup_msg.setText(text)
        self.setup_msg.setToolTipText(text if len(text) > 60 else None)   # if cut off
        self.status.setToolTipText(text if len(text) > 100 else None)
        IJ.showStatus(text)


def tab_stub():
    """Empty page of a tab: the tabs only choose what the image and the Display card show."""
    p = JPanel()
    p.setPreferredSize(Dimension(10, 0))
    return p


def card_key(ch):
    return "channel-%d" % id(ch)


def small(text, action, tip):
    """Compact button of the image tools."""
    b = JButton(text, actionPerformed=safe(action))
    b.setMargin(Insets(2, 6, 2, 6))
    b.setToolTipText(tip)
    return b


def side_scroll(col, width):
    """A side column in a scroll pane (vertical only), so a small screen still reaches
    everything."""
    sc = JScrollPane(col, JScrollPane.VERTICAL_SCROLLBAR_AS_NEEDED,
                     JScrollPane.HORIZONTAL_SCROLLBAR_NEVER)
    sc.setBorder(None)
    sc.setPreferredSize(Dimension(width + 18, SIDE_HEIGHT))
    sc.setMaximumSize(Dimension(width + 18, Integer.MAX_VALUE))
    sc.setOpaque(False)
    sc.getViewport().setOpaque(False)
    return sc


# ========================================
#  Start-up
# ========================================
def start():
    # running it again brings the open window forward instead of a 2nd copy
    for f in Frame.getFrames():
        if f.isVisible() and str(f.getTitle()).startswith(APP_NAME + " v"):
            f.toFront()
            IJ.showStatus(APP_NAME + " is already open.")
            return
    app = PlateStudio()
    app.show_window()
    SwingUtilities.invokeLater(_Run(app.offer_old_install_cleanup))   # once the window is up


def old_install(fiji_dir):
    """Leftovers that would put this tool in the menu twice, or []: files of its former
    name (Report Image Browser: menu starter in scripts/Plugins or one subfolder of
    it, and the program), and a Plate Studio starter outside scripts/Plugins/CR (4.2
    had it directly in Plugins). The current starter is never listed."""
    if not fiji_dir or not os.path.isdir(fiji_dir):
        return []
    plugins = os.path.join(fiji_dir, "scripts", "Plugins")
    listing = lambda d: os.listdir(d) if os.path.isdir(d) else []
    folders = [plugins] + [os.path.join(plugins, n) for n in listing(plugins)
                           if os.path.isdir(os.path.join(plugins, n))]
    cache = lambda name: name[:-len(".py")] + "$py.class"
    current = os.path.normcase(os.path.join(plugins, MENU_FOLDER))
    old = lambda d, n: (n in (OLD_STARTER, cache(OLD_STARTER))
                        or (n in (STARTER, cache(STARTER)) and os.path.normcase(d) != current))
    found = [os.path.join(d, n) for d in folders for n in listing(d) if old(d, n)]
    found += [p for p in (os.path.join(fiji_dir, *rel.split("/")) for rel in OLD_PROGRAM)
              if os.path.exists(p)]
    return found


def remove_paths(paths):
    """Delete these files / folders; returns the ones that could not be removed."""
    failed = []
    for p in paths:
        try:
            if os.path.isdir(p):
                shutil.rmtree(p)
            else:
                os.remove(p)
        except (Exception, JavaException):
            failed.append(p)
    return failed


def launch():
    """Called by the starter in Plugins (Plate_Studio.py)."""
    SwingUtilities.invokeLater(_Run(start))
