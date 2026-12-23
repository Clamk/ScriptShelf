"""The built-in image viewer: channel or composite, outlines, scale bar; 'Auto from N images'."""

import os

from ij import ImagePlus
from ij.gui import Overlay
from java.lang import Thread
from javax.swing import Timer as SwingTimer

from plate_studio_parts.config import AUTO_SAMPLE, MICRON
from plate_studio_parts.core import fmt, pooled_range, positive_number, sample_evenly
from plate_studio_parts.imaging import (BLEND_MODES, auto_range_for, file_pixel_size_um,
                                        merge_rgb, open_image, outline_roi,
                                        scale_bar_overlay, weighted)
from plate_studio_parts.ui import _On, _Run, on_ui


class DisplayMixin(object):
    """Part of PlateStudio (see app.py)."""

    def auto_from_sample(self, ch):
        """'Auto from N images': one range for this channel from image sets spread
        over the whole list (background thread; the window stays usable)."""
        if ch not in self.channels or not self.keys:
            return
        c = self.channels.index(ch)
        paths = [self.sets[k][c] for k in self.keys if c in self.sets[k]]
        if not paths:
            self.say("%s: no file for this channel in the list." % ch.name())
            return
        sample = sample_evenly(paths, AUTO_SAMPLE)
        outline = ch.is_outline()
        self.say("%s: computing a range from %d image sets..." % (ch.name(), len(sample)))

        def work():
            ranges, bits = [], set()
            for p in sample:
                imp = open_image(p)
                if imp is not None:
                    bits.add(imp.getBitDepth())
                    ranges.append(auto_range_for(imp.getProcessor(), outline))
            if not ranges:
                on_ui(lambda: self.say("%s: could not open the sampled images." % ch.name()))
                return
            lo, hi = pooled_range(ranges, outline)

            def apply_():
                if ch not in self.channels:
                    return
                mixed = ("" if len(bits) < 2 else "  Images of different bit depths (%s) in the "
                         "list: check this range." % ", ".join(str(b) for b in sorted(bits)))
                one_depth = list(bits)[0] if len(bits) == 1 else None
                ch.fixed_rb.setSelected(True)
                ch.set_range_controls_enabled(ch.ip is not None)
                ch.held_range = None       # replaced by the range just computed
                if ch.ip is None:          # not on screen: keep it for when it is
                    ch.lo, ch.hi = None, None
                    ch.saved_range = (lo, hi, one_depth)
                elif one_depth not in (None, ch.bit_depth):   # the image on screen is the odd
                    ch.held_range = (lo, hi, one_depth)       # one out: it keeps its Auto range
                else:
                    ch.lo, ch.hi = lo, hi
                    ch.refresh()
                depth = one_depth or ch.bit_depth
                self.say("%s: range %s - %s from %d image sets (same for all images).%s"
                         % (ch.name(), fmt(lo, depth), fmt(hi, depth), len(ranges), mixed))
            on_ui(apply_)
        Thread(_Run(work)).start()

    # --- composite
    def composite_possible(self):
        """A composite needs at least two active image channels (outline layers don't count)."""
        return len([1 for ch, t in zip(self.channels, self.active_terms())
                    if t is not None and not ch.is_outline()]) >= 2

    def blend_mode(self):
        return BLEND_MODES[self.blend_combo.getSelectedIndex()]

    def selected_channel(self):
        """The channel whose tab is open, or None when the Composite tab is open."""
        i = self.tabs.getSelectedIndex()
        return self.channels[i] if 0 <= i < len(self.channels) else None

    # --- what the viewer shows: exactly what an export of this tab would write
    def show_selected(self):
        """Draw what the selected tab stands for (a channel or the composite) in the
        viewer, with its outlines and scale bar. Called on navigation and tab change;
        settings changes go through redraw_soon."""
        if self.closed:
            return
        imp, title, overlay = self.compose_view()
        self.view_title.setText(title)
        self.view_title.setToolTipText(title)        # in full, if the window is narrow
        self.view_overlay = overlay          # what is drawn on top (kept small: no pixels)
        if imp is None:
            self.view.show_message(title)
        else:
            ip = imp.getProcessor()
            if overlay is not None:             # burned in as the export does (drawOverlay)
                if self.selected_channel() is not None:
                    ip = ip.duplicate()         # a channel's rendering is cached: draw on a copy
                ip.drawOverlay(overlay)
            self.view.set_image(ip.getBufferedImage(), imp.getWidth(), imp.getHeight())
        self.update_readout(None)

    def compose_view(self, raw=False):
        """(image, title, overlay) for the selected tab, or (None, message, None).
        The image is RGB as displayed; raw=True gives a channel's original pixels with its
        LUT and range set instead (for 'Open in Fiji'). The overlay is set on the image."""
        if self.index < 0:
            return None, "No image set", None
        key = self.keys[self.index]
        ch = self.selected_channel()
        if ch is None:
            imp, title = self.merged_view(key)
        elif ch.imp is None or ch.lo is None:
            return None, "%s: missing (%s)" % (ch.name(), key), None
        else:
            title = "%s: %s" % (ch.name(), os.path.basename(ch.path))
            if raw:
                imp = ch.imp.duplicate()
                if imp.getBitDepth() != 24:      # RGB: a range would change its pixels
                    imp.setLut(ch.lut())
                    imp.setDisplayRange(ch.lo, ch.hi)
            else:
                imp = ImagePlus(title, ch.rgb_layer())     # cached rendering, not copied
                imp.setCalibration(ch.imp.getCalibration())
        if imp is None:
            return None, title, None
        overlay = self.view_overlays(imp)
        imp.setOverlay(overlay)
        return imp, title, overlay

    def merged_view(self, key):
        """The composite of the current image set: (image or None, title)."""
        if not self.composite_possible():
            self.comp_info.set_note("Add a second channel (with its own term) to make a composite.")
            return None, "Composite: needs two channels"
        layers, used, first = [], [], None
        skipped = ""
        for ch in self.image_channels():
            if not ch.include_cb.isSelected() or ch.ip is None or ch.lo is None:
                continue
            rgb = ch.rgb_layer()
            if ch.weight() != 100:
                rgb = weighted(rgb.duplicate(), ch.weight())   # keep the cached layer intact
            if layers and (rgb.getWidth() != layers[0].getWidth()
                           or rgb.getHeight() != layers[0].getHeight()):
                skipped = "  (%s skipped: different image size)" % ch.name()
                continue
            layers.append(rgb)
            used.append(ch.name() if ch.weight() == 100 else "%s x%d%%" % (ch.name(), ch.weight()))
            if first is None:
                first = ch
        if not layers:
            self.comp_info.set_note("No channel to merge in this image set.")
            return None, "Composite: nothing to merge (%s)" % key
        self.comp_info.set_note("Merged: " + ", ".join(used) + skipped)
        imp = ImagePlus("Composite", merge_rgb(layers, self.blend_mode()))
        imp.setCalibration(first.imp.getCalibration())
        return imp, "Composite: " + key

    def redraw_soon(self):
        """Range, LUT, outline or scale bar changed: redraw once the changes pause
        (dragging a slider sends many; each redraw renders the full image)."""
        if getattr(self, "redraw_timer", None) is None:
            self.redraw_timer = SwingTimer(60, _On(lambda e: self.show_selected()))
            self.redraw_timer.setRepeats(False)
        if not self.redraw_timer.isRunning():
            self.redraw_timer.start()

    def channel_changed(self, ch):
        """A channel's range or LUT changed: redraw if it is on screen (its own tab, or
        the composite / an outline drawn on what is shown)."""
        shown = self.selected_channel()
        if shown is ch or shown is None or (ch.is_outline() and shown in ch.targets):
            self.redraw_soon()

    def composite_changed_soon(self):
        """Weight slider dragged: redraw the composite at most every 80 ms."""
        if getattr(self, "comp_timer", None) is None:
            self.comp_timer = SwingTimer(80, _On(lambda e: self.composite_changed()))
            self.comp_timer.setRepeats(False)
        if not self.comp_timer.isRunning():
            self.comp_timer.start()

    def composite_changed(self):
        """Merge settings changed: redraw if the Composite tab is open."""
        if self.selected_channel() is None and self.index >= 0:
            self.show_selected()

    # --- viewer tools: readout, zoom label, open a copy in Fiji
    def update_readout(self, pixel):
        """Pixel under the mouse: position and value of each channel shown."""
        if pixel is None or self.index < 0:
            self.view_readout.setText(" ")
            return
        x, y = pixel
        shown = self.selected_channel()
        chans = [shown] if shown is not None else [c for c in self.image_channels()
                                                     if c.include_cb.isSelected()]
        values = ["%s %s" % (c.name(), fmt(c.ip.getPixelValue(x, y), c.bit_depth))
                  for c in chans if c.ip is not None
                  and x < c.ip.getWidth() and y < c.ip.getHeight()]
        self.view_readout.setText("x %d  y %d    %s" % (x, y, "   ".join(values)))

    def update_zoom_label(self):
        self.zoom_label.setText("%d %%" % self.view.t.percent())

    def open_in_fiji(self):
        """A copy of what is shown, as an ordinary Fiji image (measure, save, etc.).
        A channel keeps its original pixels; the composite is RGB. Not closed with the tool."""
        imp, title, overlay = self.compose_view(raw=True)
        if imp is None:
            self.say("Nothing to open: " + title)
            return
        imp.setTitle(title)
        imp.show()
        self.say("Opened a copy in Fiji: " + title)

    # --- scale bar
    def entered_pixel_size(self):
        """Pixel size typed by the user (micrometres), or None if empty/invalid."""
        return positive_number(self.sb_px.getText())

    def scale_bar_length(self):
        return positive_number(self.sb_len.getText())

    def scale_bar_problem(self):
        """Why the scale bar settings can't be used, or None if they can."""
        if self.scale_bar_length() is None:
            return "Scale bar: length must be a positive number."
        if self.sb_px.getText().strip() and self.entered_pixel_size() is None:
            return "Scale bar: pixel size must be a positive number (e.g. 0.645)."
        return None

    def update_pixel_size_info(self):
        shown = [ch for ch in self.channels if ch.imp is not None]
        if shown:
            file_px = file_pixel_size_um(shown[0].imp.getCalibration())
            info = ("File: no pixel size" if file_px is None
                    else u"File: %.4g %s / pixel" % (file_px, MICRON))
            if self.entered_pixel_size() is not None:
                info += " (entered value used)"
            self.sb_info.set_note(info)

    def refresh_scale_bars(self):
        """Scale bar settings changed: redraw it on the image."""
        self.bar_warned = None               # a problem with the new settings is said again
        self.view_sb_cb.setSelected(self.sb_cb.isSelected())
        self.update_pixel_size_info()
        self.refresh_overlays()

    def refresh_overlays(self):
        if self.index >= 0:
            self.redraw_soon()

    def view_overlays(self, v):
        """Outlines (for the tab shown) + scale bar, as an Overlay, or None."""
        overlay = Overlay()
        shown = self.selected_channel()
        target = "composite" if shown is None else shown
        if shown is None or not shown.is_outline():
            for layer in self.outline_layers():
                if (target in layer.targets and layer.ip is not None and layer.lo is not None
                        and layer.ip.getWidth() == v.getWidth()
                        and layer.ip.getHeight() == v.getHeight()):
                    overlay.add(outline_roi(layer.outline_layer()))
        bar = self.scale_bar_rois(v)
        if bar is not None:
            for i in range(bar.size()):
                overlay.add(bar.get(i))
        return overlay if overlay.size() else None

    def scale_bar_rois(self, v):
        """Scale bar overlay for an image, or None."""
        if not self.sb_cb.isSelected():
            return None
        problem = self.scale_bar_problem()
        px = self.entered_pixel_size() or file_pixel_size_um(v.getCalibration())
        if problem or px is None:
            self.bar_warning(problem or "Scale bar: this file has no pixel size, enter one "
                                        "under Scale bar.")
            return None
        length = self.scale_bar_length()
        overlay = scale_bar_overlay(v.getWidth(), v.getHeight(), px, length,
                                    str(self.sb_pos.getSelectedItem()),
                                    str(self.sb_color.getSelectedItem()),
                                    self.sb_label_cb.isSelected())
        if overlay is None:
            self.bar_warning("Scale bar: %g %s is longer than the image, choose a shorter length."
                             % (length, MICRON))
        else:
            self.bar_warned = None
        return overlay

    def bar_warning(self, text):
        """Say a scale-bar problem once, not at every redraw (slider drags redraw often
        and would hide every other message in the status bar)."""
        if text != getattr(self, "bar_warned", None):
            self.bar_warned = text
            self.say(text)
