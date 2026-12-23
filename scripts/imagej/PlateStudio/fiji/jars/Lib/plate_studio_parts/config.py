"""Settings you may edit: window layout, defaults, export formats.

Plate Studio - pick wells and fields of a plate, view each channel with
its own display range and LUT, merge channels, export with that rendering.
Jython = Python 2.7 syntax. Notes: README.md. Version: VERSION below."""


# ========================================
#  LAYOUT - edit this block to rearrange the main window
# ========================================
# Each inner list is one column; panels are stacked top to bottom.
# Panel names: "plate", "viewer" (the image), "display", "scalebar", "export"
# The column with "viewer" takes the free width; the others keep a fixed width,
# and scroll when taller than the window (except the plate column).
LAYOUT = [
    ["plate"],
    ["viewer"],
    ["display", "scalebar", "export"],
]
SIDE_WIDTH = 330        # width of the columns without "viewer" and "plate" (pixels)
PLATE_WIDTH = 330       # width of the column with the plate
SIDE_HEIGHT = 640       # starting height of a scrolling side column
NOTE_WIDTH = SIDE_WIDTH - 50       # texts in the side column wrap at this width (pixels)
MERGE_NAME_WIDTH = 105             # widest channel name next to a composite weight slider

# ========================================
#  DEFAULTS
# ========================================
# Optional: folder where Setup's "Browse..." starts when none is typed yet. Empty = the
# Windows default. Example: IMAGE_FOLDER = r"D:\Images" (keep the r before the quotes).
# Not scanned by itself; ignored if it can't be reached.
IMAGE_FOLDER = ""
# Subfolder proposed when the export folder chosen holds the original images
EXPORT_SUBFOLDER = "Plate Studio export"
DEFAULT_EXTENSIONS = "tif, tiff, png, jpg"
AUTO_SATURATION = 0.35   # % saturated for "Auto" (as Process > Enhance Contrast; not B&C's Auto)
SLIDER_STEPS = 1000      # resolution of the min/max sliders
AUTO_SAMPLE = 12         # image sets sampled by "Auto from N images" (per channel)
MAX_CHANNELS = 7
# LUT a new channel starts with: colour-blind-safe order (no red/green pair)
DEFAULT_LUTS = ["Cyan", "Magenta", "Yellow", "Green", "Blue", "Red", "Grays"]
# Menu entry: Plugins > CR > Plate Studio, i.e. the starter is
# scripts/Plugins/<MENU_FOLDER>/Plate_Studio.py (Fiji sorts the Plugins menu itself).
# Moving it means moving that file and changing MENU_FOLDER (the old place is then
# offered for removal at start, see below).
MENU_FOLDER = "CR"
STARTER = "Plate_Studio.py"

# Up to 4.1.3 this tool was called "Report Image Browser". Its files, if still in Fiji,
# are offered for removal at start (else the Plugins menu shows both tools), as is a
# Plate Studio starter outside MENU_FOLDER (4.2 had it directly in Plugins).
OLD_NAME = "Report Image Browser"
OLD_STARTER = "Report_Image_Browser.py"            # in scripts/Plugins (or one subfolder)
OLD_PROGRAM = ["jars/Lib/report_image_browser.py", "jars/Lib/report_image_browser$py.class",
               "jars/Lib/report_image_browser_parts"]
OLD_PREF = "report_image_browser.settings"   # settings saved by v2.x-3.0, erased at start
VERSION = "4.2.2"
APP_NAME = "Plate Studio"   # shown in the window title, Setup, Log window and export logs
                            # (the menu entry comes from the starter's file name)

# Every setting the export log records and "Load settings..." can reload; these are
# the values each start begins with (nothing is remembered between sessions).
DEFAULT_SETTINGS = {
    "import": "", "export": "", "recursive": True, "extensions": DEFAULT_EXTENSIONS,
    "exclude": "", "hidden": [],
    "sb_on": False, "sb_len": "50", "sb_px": "", "sb_label": True,
    "sb_pos": "Lower right", "sb_color": "White",
    "blend": 0, "comp_export": True, "format": 0, "subfolders": False, "suffix": "",
    "channels": [],
}
FOLDER_SETTINGS = ("import", "export", "recursive", "extensions")   # not taken from logs

# Export formats: (label in menu, file extension, rendered-as-seen?)
#   rendered = True  -> RGB image with LUT + range "burned in" (what you see)
#   rendered = False -> original pixel values kept; LUT + range stored as display info
#   (a composite is always an RGB image, whatever the format)
FORMATS = [
    ("PNG - as displayed (recommended for reports)", "png", True),
    ("TIFF - as displayed (RGB)", "tif", True),
    ("JPEG - as displayed (smaller, slight quality loss)", "jpg", True),
    ("TIFF - original pixel values + LUT/range", "tif", False),
]

MICRON = u"\u00b5m"
SCALEBAR_POSITIONS = ["Lower right", "Lower left", "Upper right", "Upper left"]
SCALEBAR_COLORS = ["White", "Black"]
BLEND_LABELS = ["Add (like Fiji 'Composite Sum')", "Max (brightest channel wins)"]

FALLBACK_LUTS = ["Grays", "Fire", "Ice", "Spectrum", "3-3-2 RGB", "Red", "Green",
                 "Blue", "Cyan", "Magenta", "Yellow", "Red/Green"]
