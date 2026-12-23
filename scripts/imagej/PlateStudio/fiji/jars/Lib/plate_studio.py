"""Plate Studio - entry point (Plugins > CR > Plate Studio runs launch()).

The program is the folder plate_studio_parts/ next to this file:
  config        settings you may edit (layout, defaults, export formats)
  core          pure functions: files, channels, wells, names, ranges, zoom/pan
  imaging       ImageJ: LUTs, ranges, rendering, scale bar, saving
  ui            Swing building blocks, histogram, plate and image viewer
  channel       one channel (Setup row, tab, Display page)
  setup_window  Setup window, folder scan
  browse        image sets, plate, fields, Previous / Next
  display       what the built-in image shows, composite, scale bar, Auto from N
  settings      settings record (export log, Load settings...)
  export        export queue, worker, log
  app           main window, start-up
"""
import sys

PACKAGE = "plate_studio_parts"
PARTS = ["config", "core", "imaging", "ui", "channel", "setup_window", "browse", "display",
         "settings", "export", "app"]            # each part only uses parts listed before it
TITLE = "Plate Studio v"


def window_open():
    """True (and brings it forward) if the program's window is already open."""
    from java.awt import Frame
    for f in Frame.getFrames():
        if f.isVisible() and str(f.getTitle()).startswith(TITLE):
            f.toFront()
            return True
    return False


def launch():
    """Bring the open window forward, or load the program fresh and start it.
    Parts are reloaded only when no window is open, so an update needs no Fiji
    restart and a running window is never disturbed."""
    if window_open():
        from ij import IJ
        IJ.showStatus("Plate Studio is already open.")
        return
    try:
        fresh = reload                           # Jython (Python 2)
    except NameError:
        from importlib import reload as fresh    # CPython, for the tests
    for name in PARTS:                           # dependencies first
        full = PACKAGE + "." + name
        if full in sys.modules:
            fresh(sys.modules[full])
        else:
            __import__(full)
    sys.modules[PACKAGE + ".app"].launch()
