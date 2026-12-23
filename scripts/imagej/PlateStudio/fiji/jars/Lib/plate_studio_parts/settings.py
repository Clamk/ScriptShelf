"""The settings record: written in each export log, reloaded by 'Load settings...'."""

import codecs
import json
import os

from jarray import array
from java.io import File
from java.lang import String
from javax.swing import JFileChooser
from javax.swing.filechooser import FileNameExtensionFilter

from plate_studio_parts.config import (BLEND_LABELS, DEFAULT_LUTS, DEFAULT_SETTINGS,
                                       FORMATS, VERSION)
from plate_studio_parts.core import existing_folder_above
from plate_studio_parts.ui import with_system_look


class SettingsMixin(object):
    """Part of PlateStudio (see app.py)."""

    # --- settings record
    def settings_record(self):
        """Everything needed to redo a figure the same way (saved in each export log)."""
        return {"version": VERSION,
                "import": self.import_field.getText(), "export": self.export_field.getText(),
                "recursive": bool(self.recursive_cb.isSelected()),
                "extensions": self.ext_field.getText(),
                "channels": [ch.to_dict() for ch in self.channels],
                "blend": self.blend_combo.getSelectedIndex(),
                "comp_export": bool(self.comp_export_cb.isSelected()),
                "exclude": self.exclude_field.getText(), "hidden": sorted(self.hidden),
                "sb_on": bool(self.sb_cb.isSelected()), "sb_len": self.sb_len.getText().strip(),
                "sb_px": self.sb_px.getText().strip(),
                "sb_label": bool(self.sb_label_cb.isSelected()),
                "sb_pos": str(self.sb_pos.getSelectedItem()),
                "sb_color": str(self.sb_color.getSelectedItem()),
                "format": self.format_combo.getSelectedIndex(),
                "subfolders": bool(self.subfolder_cb.isSelected()),
                "suffix": self.suffix_field.getText().strip()}

    def apply_settings(self, d, folders):
        """Fill the window from a settings record (an export log, or {} = defaults); folders=False
        keeps the current import/export folders (when reusing a log)."""
        m = dict(DEFAULT_SETTINGS)
        m.update(d)
        if folders:
            self.import_field.setText(m["import"])
            self.export_field.setText(m["export"])
            self.recursive_cb.setSelected(bool(m["recursive"]))
            self.ext_field.setText(m["extensions"])
        for field, key in ((self.exclude_field, "exclude"),
                           (self.sb_len, "sb_len"), (self.sb_px, "sb_px"),
                           (self.suffix_field, "suffix")):
            field.setText(u"%s" % (m[key],))
        for box, key in ((self.sb_cb, "sb_on"), (self.sb_label_cb, "sb_label"),
                         (self.comp_export_cb, "comp_export"), (self.subfolder_cb, "subfolders")):
            box.setSelected(bool(m[key]))
        self.hidden = set(str(w) for w in (m["hidden"] or []))
        self.sb_pos.setSelectedItem(m["sb_pos"])
        self.sb_color.setSelectedItem(m["sb_color"])
        self.blend_combo.setSelectedIndex(min(int(m["blend"]), len(BLEND_LABELS) - 1))
        self.format_combo.setSelectedIndex(min(int(m["format"]), len(FORMATS) - 1))
        self.set_channels(m["channels"] or [{"name": "Channel 1", "lut": DEFAULT_LUTS[0]}],
                          regroup=False)

    def choose_settings_log(self):
        def ask():
            chooser = JFileChooser()
            chooser.setDialogTitle("Choose an export log (export_log_....txt)")
            chooser.setFileFilter(FileNameExtensionFilter("Export logs (*.txt)", array(["txt"], String)))
            start = existing_folder_above(self.export_field.getText())
            if start:
                chooser.setCurrentDirectory(File(start))
            if chooser.showOpenDialog(self.frame) == JFileChooser.APPROVE_OPTION:
                return chooser.getSelectedFile().getAbsolutePath()
        path = with_system_look(ask)
        if path:
            self.load_settings_log(path)

    def load_settings_log(self, path):
        """Reuse the channels, ranges, LUTs, weights, outlines, scale bar and export
        options recorded in an export log (v2.5 or later)."""
        f = codecs.open(path, "r", "utf-8")
        try:
            lines = [l for l in f.read().split("\n") if l.startswith("SETTINGS: ")]
        finally:
            f.close()
        if not lines:
            self.say("No settings in %s (only logs from v2.5 on can be reused)."
                     % os.path.basename(path))
            return
        self.index = -1                    # ranges apply from the first image shown
        self.apply_settings(json.loads(lines[-1][len("SETTINGS: "):]), folders=False)
        self.hidden_from_log = bool(self.hidden)
        if self.root is not None:
            self.apply_filter()
        else:
            self.regroup()
        self.update_header()
        self.say("Settings loaded from %s (%d channels)."
                 % (os.path.basename(path), len(self.channels)))
