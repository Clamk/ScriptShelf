"""One channel: its row in Setup, its tab above the image and its page in the Display card
(range, LUT, histogram)."""

import os

from java.awt import Color, Dimension, GridLayout, Insets
from javax.swing import (BorderFactory, Box, BoxLayout, ButtonGroup, JButton, JCheckBox, JLabel,
                         JPanel, JRadioButton, JSlider, JTextField)

from plate_studio_parts.config import AUTO_SAMPLE, DEFAULT_LUTS, NOTE_WIDTH, SLIDER_STEPS
from plate_studio_parts.core import fmt, parse_number
from plate_studio_parts.imaging import (auto_range_for, full_range, get_lut, read_image,
                                        outline_rgb, render_rgb)
from plate_studio_parts.ui import (HistogramPanel, Note, _On, combo, hint, label,
                                   relayout, row, safe, section, split, stretch)


# ========================================
#  One channel: a row in Setup (name, term, outline) + a tab (range, LUT)
# ========================================
class Channel(object):

    # settings record of one tab: written in the export log, read back by
    # "Load settings..." from a log (one format for both)
    DEFAULTS = {"name": "Channel", "term": "", "lut": "Grays", "invert": False,
                "export": True, "include": True, "weight": 100, "outline": False,
                "targets": None, "mode": "fixed", "lo": None, "hi": None, "bits": None}

    def __init__(self, app, settings):
        settings = settings or {}
        d = dict(Channel.DEFAULTS, export=not settings.get("outline"))   # outlines: not exported
        d.update(settings)
        self.app = app
        self.imp = None           # current image (pixels + calibration)
        self.ip = None
        self.path = None
        self.bit_depth = 16
        self.lo, self.hi = None, None
        self.axis_lo, self.axis_hi = 0.0, 1.0
        self.updating = False     # True while code (not the user) moves widgets
        # range to reuse (loaded from a log): applied to the first
        # image of the same bit depth, else ignored for a fresh Auto range
        self.saved_range = None
        self.held_range = None     # fixed range kept aside while an image of another
        self.planes_said = False   # bit depth is shown (Auto for that one, as the export)
        if d["lo"] is not None and d["hi"] is not None and d["hi"] > d["lo"]:
            self.saved_range = (float(d["lo"]), float(d["hi"]), d["bits"])
        self._cache = {}                     # rendered layers, see _cached()
        self.image_id = 0                    # changes with each new file (cache key)
        # outline layer: drawn on top of the tabs in self.targets (Channel objects
        # and/or "composite"); pending_targets holds saved indices until restored
        self.targets = set()
        self.pending_targets = d["targets"]
        self.target_boxes = []
        self.build(d["name"], d["term"], d["lut"], d["invert"], d["outline"])
        if d["mode"] == "auto":
            self.auto_rb.setSelected(True)
        # tickboxes shown elsewhere (export panel, composite tab)
        self.export_cb = JCheckBox(d["name"], bool(d["export"]))
        self.include_cb = JCheckBox(d["name"], bool(d["include"]),
                                    actionPerformed=safe(lambda e: self.app.composite_changed()))
        # weight of this channel in the composite (0-200 %, 100 = as displayed)
        self.weight_slider = JSlider(0, 200, max(0, min(200, int(d["weight"]))))
        self.weight_slider.setPreferredSize(Dimension(90, 22))
        self.weight_slider.setToolTipText("Weight in the composite (100 % = as displayed)")
        self.weight_label = JLabel("%d %%" % self.weight_slider.getValue())
        self.weight_label.setPreferredSize(Dimension(36, 18))
        self.weight_slider.addChangeListener(_On(lambda e: self.on_weight()))
        reset = JButton("100%", actionPerformed=safe(lambda e: self.weight_slider.setValue(100)))
        reset.setMargin(Insets(1, 3, 1, 3))
        self.merge_row = row(self.include_cb, self.weight_slider, self.weight_label, reset)

    def to_dict(self):
        """This tab's settings record (targets as channel indices / 'c')."""
        return {"name": self.name(), "term": self.term(),
                "lut": str(self.lut_combo.getSelectedItem()),
                "invert": bool(self.invert_cb.isSelected()),
                "export": bool(self.export_cb.isSelected()),
                "include": bool(self.include_cb.isSelected()),
                "weight": self.weight(), "outline": bool(self.is_outline()),
                "targets": ["c" if t == "composite" else str(self.app.channels.index(t))
                            for t in self.targets if t == "composite" or t in self.app.channels],
                "mode": "auto" if self.auto_rb.isSelected() else "fixed",
                "lo": self.range_now()[0], "hi": self.range_now()[1],
                "bits": self.range_now()[2]}

    def range_now(self):
        """(lo, hi, bit depth) in use, or the saved/loaded range not applied yet
        (a channel whose file wasn't in any image set shown so far)."""
        if self.held_range is not None:     # an image of another bit depth is shown
            return self.held_range
        if self.lo is not None:
            return self.lo, self.hi, self.bit_depth
        if self.saved_range is not None:
            return self.saved_range
        return None, None, None

    def weight(self):
        return self.weight_slider.getValue()

    def on_weight(self):
        self.weight_label.setText("%d %%" % self.weight())
        self.app.composite_changed_soon()      # at most ~12 redraws/s while dragging

    # --- widgets
    def build(self, name, term, lut_name, invert, outline):
        apply_ = lambda e: self.app.apply_channel_settings()
        # --- row in the Setup window
        self.dot = JLabel()
        self.dot.setPreferredSize(Dimension(16, 16))
        self.name_field = JTextField(name, 10, actionPerformed=safe(apply_))
        self.term_field = JTextField(term, 8, actionPerformed=safe(apply_))
        self.term_field.setToolTipText("Part of the file name that marks this channel, e.g. d0 (numbers matched whole)")
        self.outline_cb = JCheckBox("", outline,
                                    actionPerformed=safe(lambda e: self.app.on_outline_role(self)))
        self.outline_cb.setToolTipText("Outline layer (e.g. CellProfiler outlines): black is "
                                       "transparent, drawn on top of the channels you choose")
        self.outline_cb.setPreferredSize(Dimension(60, 22))
        self.state_label = hint(" ")             # files found / inactive
        self.state_label.setPreferredSize(Dimension(190, 18))
        self.setup_row = row(self.dot, self.name_field, self.term_field, self.outline_cb,
                             self.state_label,
                             JButton("Remove", actionPerformed=safe(lambda e: self.app.remove_channel(self))))
        # --- page in the Display card (shown while this channel's tab is open)
        self.targets_row = JPanel(GridLayout(0, 2, 4, 0))
        self.targets_row.setOpaque(False)
        self.outline_section = section("Draw this outline layer on", [
            row(JLabel("Draw on:")), self.targets_row,
        ])
        self.outline_section.setVisible(outline)
        self.file_label = Note(NOTE_WIDTH)      # long names shortened in the middle
        self.hist = HistogramPanel()
        self.hist.setPreferredSize(Dimension(286, 110))
        self.min_slider = JSlider(0, SLIDER_STEPS, 0)
        self.max_slider = JSlider(0, SLIDER_STEPS, SLIDER_STEPS)
        for s in (self.min_slider, self.max_slider):
            s.setPreferredSize(Dimension(170, 22))
            s.addChangeListener(_On(self.on_slider))
        self.min_field = JTextField(6, actionPerformed=safe(lambda e: self.on_field()))
        self.max_field = JTextField(6, actionPerformed=safe(lambda e: self.on_field()))
        self.auto_btn = JButton("Auto from this image", actionPerformed=safe(lambda e: self.set_auto()))
        self.auto_all_btn = JButton("Auto from all images",
                                    actionPerformed=safe(lambda e: self.app.auto_from_sample(self)))
        self.auto_all_btn.setToolTipText("Auto on up to %d of this channel's images spread over its list;"
                                         " median min, 75th percentile max" % AUTO_SAMPLE)
        self.full_btn = JButton("Full range", actionPerformed=safe(lambda e: self.set_full()))
        self.log_cb = JCheckBox("Log histogram", True, actionPerformed=safe(lambda e: self.on_log()))
        self.fixed_rb = JRadioButton("One range for all images", True,
                                     actionPerformed=safe(lambda e: self.on_mode()))
        self.auto_rb = JRadioButton("Each image auto-scaled", False,
                                    actionPerformed=safe(lambda e: self.on_mode()))
        group = ButtonGroup()
        group.add(self.fixed_rb)
        group.add(self.auto_rb)

        self.lut_combo = combo(self.app.luts)
        self.lut_combo.setPreferredSize(Dimension(160, 24))
        if lut_name not in self.app.luts:      # e.g. a LUT not installed in this Fiji
            lut_name = ([l for l in DEFAULT_LUTS if l in self.app.luts] or ["Grays"])[0]
        self.lut_combo.setSelectedItem(lut_name)
        self.lut_combo.addActionListener(_On(lambda e: (self.refresh(), self.app.update_tab_icons())))
        self.invert_cb = JCheckBox("Invert", invert, actionPerformed=safe(
            lambda e: (self.refresh(), self.app.update_tab_icons())))

        self.panel = JPanel()
        self.panel.setBackground(Color.WHITE)
        self.panel.setBorder(BorderFactory.createEmptyBorder(2, 0, 4, 0))
        self.panel.setLayout(BoxLayout(self.panel, BoxLayout.Y_AXIS))
        for part in [
            row(self.fixed_rb),
            row(self.auto_rb),
            row(self.hist),
            row(self.file_label),
            row(label("Min", 30), self.min_slider, self.min_field),
            row(label("Max", 30), self.max_slider, self.max_field),
            split(self.auto_btn, self.full_btn),
            stretch(self.auto_all_btn, 28),
            row(self.log_cb),
            row(label("LUT", 30), self.lut_combo, self.invert_cb),
            self.outline_section,
        ]:
            part.setAlignmentX(0.0)
            self.panel.add(part)
        self.panel.add(Box.createVerticalGlue())
        self.set_range_controls_enabled(False)

    # --- what the main window tells this channel
    def show_file_count(self, term, n):
        """Setup row: how many files this channel's term picked up."""
        self.state_label.setText("Inactive: type its file name part." if term is None
                                 else "Single channel: every file is used." if term == ""
                                 else "%d files" % n)

    def show_sample_size(self, n):
        self.auto_all_btn.setText("Auto from %d %s images" % (min(n, AUTO_SAMPLE), self.name()[:12]))

    # --- settings
    def name(self):
        return self.name_field.getText().strip() or "Channel"

    def is_outline(self):
        return self.outline_cb.isSelected()

    def rebuild_targets(self, image_channels):
        """One tickbox per image channel + Composite. New targets start ticked."""
        if self.pending_targets is not None:
            return                # saved targets not restored yet (start-up)
        known = getattr(self, "known_targets", set())
        self.targets_row.removeAll()
        self.target_boxes = []
        for t in list(image_channels) + ["composite"]:
            if t not in known:
                self.targets.add(t)
            label_ = "Composite" if t == "composite" else t.name()
            cb = JCheckBox(label_, t in self.targets)
            cb.addActionListener(_On(lambda e, t=t, cb=cb: self.app.on_target(self, t, cb)))
            self.targets_row.add(cb)
            self.target_boxes.append(cb)
        self.known_targets = set(list(image_channels) + ["composite"])
        self.targets = set(t for t in self.targets if t in self.known_targets)
        relayout(self.targets_row)

    def term(self):
        return self.term_field.getText().strip()

    def lut(self):
        return get_lut(str(self.lut_combo.getSelectedItem()), self.invert_cb.isSelected())

    def auto_for(self, ip):
        return auto_range_for(ip, self.is_outline())

    def _cached(self, render):
        """render(ip, lo, hi, lut), redone only when the image, range or LUT changed."""
        key = (render, self.image_id, self.lo, self.hi, str(self.lut_combo.getSelectedItem()),
               self.invert_cb.isSelected())
        hit = self._cache.get(render)
        if hit is None or hit[0] != key:
            hit = self._cache[render] = (key, render(self.ip, self.lo, self.hi, self.lut()))
        return hit[1]

    def rgb_layer(self):
        """This channel rendered in its LUT and range (for the live composite)."""
        return self._cached(render_rgb)

    def outline_layer(self):
        """This outline layer as RGB with black background."""
        return self._cached(outline_rgb)

    # --- image
    def release(self):
        """Window closed: let go of this channel's image and rendered layers."""
        self.imp = self.ip = None
        self._cache = {}
        self.hist.set_counts(None)

    def needs_auto(self):
        """Will the next image need an Auto range? (read in the background with it)"""
        return self.auto_rb.isSelected() or (self.lo is None and self.saved_range is None)

    def load(self, path):
        """Read and show this channel's file at once (None = no file in this set).
        Browsing uses read_image in the background + apply_read instead."""
        self.apply_read(path, read_image(path, self.needs_auto(), self.is_outline())
                        if path else None)

    def apply_read(self, path, r):
        """Use a file read by read_image (None = missing or unreadable). Swing thread.
        The shared image window is updated by the main window, not here."""
        self.path = path
        if path:
            self.file_label.set_note(os.path.basename(path), ellipsis=True)
        else:
            self.file_label.set_note("No file in this image set")
        self.image_id += 1
        self._cache = {}                     # layers of the previous file: not kept
        if r is None:
            self.imp, self.ip = None, None
            self.hist.set_counts(None)
            self.hist.message = ("No file for this channel in this image set" if not path
                                 else "Could not open " + os.path.basename(path))
            self.hist.repaint()
            self.set_range_controls_enabled(False)
            return
        old_bits = self.bit_depth
        self.imp, self.ip, self.bit_depth = r["imp"], r["ip"], r["bits"]
        if self.imp.getProperty("plate_studio_planes") and not self.planes_said:
            self.planes_said = True        # once per channel (each export log lists them)
            self.app.say("%s: %s has %s planes; the first one is used (also for other "
                         "multi-plane files)." % (self.name(), os.path.basename(path),
                                                  self.imp.getProperty("plate_studio_planes")))
        auto = lambda: r["auto"] if r["auto"] is not None else self.auto_for(self.ip)
        if self.auto_rb.isSelected():
            self.lo, self.hi = auto()
        elif self.held_range is not None and self.held_range[2] == self.bit_depth:
            self.lo, self.hi = self.held_range[:2]          # back to the usual bit depth
            self.held_range = None
        elif self.held_range is not None:
            self.lo, self.hi = auto()                       # still another bit depth
        elif self.lo is not None and old_bits != self.bit_depth:
            self.held_range = (self.lo, self.hi, old_bits)  # as the export: Auto for an
            self.lo, self.hi = auto()                       # image of another bit depth
            self.app.say("%s: %s is %d-bit, the range was set on %d-bit images: Auto used for "
                         "it (as in the export)." % (self.name(), os.path.basename(path),
                                                     self.bit_depth, old_bits))
        elif self.lo is None:
            saved, self.saved_range = self.saved_range, None
            if saved is not None and saved[2] in (None, self.bit_depth):
                self.lo, self.hi = saved[0], saved[1]          # reuse saved / loaded range
            else:
                self.lo, self.hi = auto()
                if saved is not None:
                    self.app.say("%s: saved range was for %s-bit images, these are %d-bit: "
                                 "Auto range used." % (self.name(), saved[2], self.bit_depth))
        self.hist.set_counts(r["counts"])
        self.hist.hmin, self.hist.hmax = r["hmin"], r["hmax"]
        if self.bit_depth in (8, 24):
            self.hist.hmin, self.hist.hmax = 0.0, 256.0
        self.axis_lo, self.axis_hi = r["full"]
        self.set_range_controls_enabled(self.fixed_rb.isSelected())
        self.refresh(redraw=False)        # the main window redraws once for all channels

    # --- range + LUT
    def to_slider(self, v):
        span = (self.axis_hi - self.axis_lo) or 1.0
        return int(round((v - self.axis_lo) / span * SLIDER_STEPS))

    def from_slider(self, s):
        v = self.axis_lo + (self.axis_hi - self.axis_lo) * s / float(SLIDER_STEPS)
        return v if self.bit_depth == 32 else float(int(round(v)))

    def refresh(self, redraw=True):
        """Push lo/hi/LUT to sliders, fields and histogram, then (redraw=True) to the
        image window if this channel is the one displayed."""
        if self.ip is None or self.lo is None:
            return
        self.axis_lo = min(self.axis_lo, self.lo)
        self.axis_hi = max(self.axis_hi, self.hi)
        self.updating = True
        self.min_slider.setValue(self.to_slider(self.lo))
        self.max_slider.setValue(self.to_slider(self.hi))
        self.min_field.setText(fmt(self.lo, self.bit_depth))
        self.max_field.setText(fmt(self.hi, self.bit_depth))
        self.updating = False

        lut = self.lut()
        h = self.hist
        h.axis_lo, h.axis_hi, h.lo, h.hi, h.lut = self.axis_lo, self.axis_hi, self.lo, self.hi, lut
        h.repaint()

        if redraw:
            self.app.channel_changed(self)

    def on_slider(self, event):
        if self.updating or self.ip is None:
            return
        lo = self.from_slider(self.min_slider.getValue())
        hi = self.from_slider(self.max_slider.getValue())
        if hi <= lo:   # keep min below max: push the other handle
            gap = 0.001 if self.bit_depth == 32 else 1.0
            if event.getSource() == self.min_slider:
                hi = lo + gap
            else:
                lo = hi - gap
        self.lo, self.hi = lo, hi
        self.refresh()

    def on_field(self):
        """Use the min and max typed; False (old values put back) if they are not usable."""
        try:
            lo = parse_number(self.min_field.getText())
            hi = parse_number(self.max_field.getText())
        except ValueError:
            self.app.say("Min and max must be numbers.")
            self.refresh()
            return False
        if hi <= lo:
            self.app.say("Max must be larger than min.")
            self.refresh()
            return False
        self.lo, self.hi = lo, hi
        self.refresh()
        return True

    def commit_fields(self):
        """Use a min or max typed without pressing Enter (called before an export).
        False if it is not usable (on_field has said why and put the old value back)."""
        if self.ip is None or self.lo is None or not self.fixed_rb.isSelected():
            return True
        typed = (self.min_field.getText().strip(), self.max_field.getText().strip())
        if typed == (fmt(self.lo, self.bit_depth), fmt(self.hi, self.bit_depth)):
            return True
        return self.on_field()

    def set_auto(self):
        if self.ip is not None:
            self.lo, self.hi = self.auto_for(self.ip)
            self.refresh()

    def set_full(self):
        if self.ip is not None:
            self.lo, self.hi = full_range(self.ip)
            self.refresh()

    def on_log(self):
        self.hist.log_scale = self.log_cb.isSelected()
        self.hist.repaint()

    def on_mode(self):
        auto = self.auto_rb.isSelected()
        self.held_range = None
        self.set_range_controls_enabled(not auto and self.ip is not None)
        if auto:
            self.set_auto()

    def set_range_controls_enabled(self, enabled):
        for c in (self.min_slider, self.max_slider, self.min_field, self.max_field,
                  self.auto_btn, self.auto_all_btn, self.full_btn):
            c.setEnabled(enabled)
