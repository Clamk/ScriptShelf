"""ImageJ functions: LUTs, display range, rendering, merging, outlines, scale bar, saving."""

from ij import IJ, ImagePlus
from ij.gui import ImageRoi, Overlay, Roi, TextRoi
from ij.io import FileOpener, FileSaver, Opener
from ij.measure import Measurements
from ij.plugin import ContrastEnhancer, LutLoader
from ij.process import Blitter, ByteProcessor, ColorProcessor, ImageProcessor, ImageStatistics, LUT
from jarray import zeros
from java.awt import Color, Font
from java.lang import Exception as JavaException
from java.util import Arrays

from plate_studio_parts.config import AUTO_SATURATION, FALLBACK_LUTS, MICRON


BLEND_MODES = [Blitter.ADD, Blitter.MAX]


# ========================================
#  Image functions: LUTs, display range, rendering, scale bar, saving
# ========================================
def available_luts():
    """LUT names from Fiji's Image > Lookup Tables menu, Grays first."""
    try:
        names = [str(n) for n in IJ.getLuts()]
    except (Exception, JavaException):
        names = []
    if not names:
        names = list(FALLBACK_LUTS)
    names = [n for n in names if n.lower() != "grays"]
    return ["Grays"] + names


_LUT_CACHE = {}


def get_lut(name, invert=False):
    """LUT object for a menu name (cached: LUT files are read from disk only once)."""
    key = (name, invert)
    if key not in _LUT_CACHE:
        _LUT_CACHE[key] = _make_lut(name, invert)
    return _LUT_CACHE[key]


def _make_lut(name, invert):
    """Falls back to Grays if the LUT can't be found."""
    cm = LutLoader.getLut(name)
    if cm is None:   # e.g. "Red/Green" is stored internally as "redgreen"
        cm = LutLoader.getLut(name.lower().replace("/", "").replace(" ", ""))
    if cm is None:
        cm = LutLoader.getLut("grays")
    lut = LUT(cm, 0, 0)          # 0,0 = don't touch the display range
    if invert:
        lut = lut.createInvertedLut()
    return lut


def tiff_planes(path):
    """(number of planes, header info) of a TIFF, reading only its header;
    (1, None) for other files or when the header can't be read."""
    if not path.lower().endswith((".tif", ".tiff")):
        return 1, None
    try:
        info = Opener.getTiffFileInfo(path)
        if info is None or len(info) == 0:
            return 1, None
        return max(len(info), int(info[0].nImages)), info[0]
    except (Exception, JavaException):
        return 1, None


def open_tiff(fi, planes):
    """A TIFF from its header already read (one read per file, as IJ.openImage
    does inside); of a multi-plane TIFF only plane 1 is read. None on failure."""
    try:
        if planes > 1:
            fi = fi.clone()
            fi.nImages = 1
        imp = FileOpener(fi).openImage()
    except (Exception, JavaException):
        return None
    if imp is not None and planes > 1:
        imp.setProperty("plate_studio_planes", str(planes))
    return imp


def open_image(path):
    """Open an image. One file = one channel: of a multi-plane file only plane 1 is
    used (and, for TIFF, only plane 1 is read). A colour image whose 3 channels are
    identical (grey stored as RGB, common in PNG exports) becomes 8-bit grey, so
    range and LUT apply."""
    planes, fi = tiff_planes(path)
    imp = open_tiff(fi, planes) if fi is not None else None
    if imp is None:
        imp = IJ.openImage(path)          # other formats, or a TIFF FileOpener can't read
    if imp is not None and imp.getStackSize() > 1:
        # one file = one channel: keep the first plane only, so the window, the
        # composite and every export use the same pixels (a CompositeImage would
        # otherwise bring its own channels and LUTs into the viewer)
        planes = imp.getStackSize()
        first = ImagePlus(imp.getTitle(), imp.getStack().getProcessor(1).duplicate())
        first.setCalibration(imp.getCalibration())
        first.setProperty("plate_studio_planes", str(planes))
        imp = first
    if imp is not None and imp.getBitDepth() == 24 and imp.getStackSize() == 1:
        cp = imp.getProcessor()
        w, h = cp.getWidth(), cp.getHeight()
        r, g, b = zeros(w * h, 'b'), zeros(w * h, 'b'), zeros(w * h, 'b')
        cp.getRGB(r, g, b)
        if Arrays.equals(r, g) and Arrays.equals(g, b):
            gray = ImagePlus(imp.getTitle(), ByteProcessor(w, h, r))
            gray.setCalibration(imp.getCalibration())
            gray.setProperty("plate_studio_planes", imp.getProperty("plate_studio_planes"))
            return gray
    return imp


def auto_range(ip, stats=None):
    """Display range Fiji's 'Auto' (Enhance Contrast) would choose, saturating
    AUTO_SATURATION %. Pixels are not copied: the range is computed on the image and
    its previous display range put back (only an RGB image, whose pixels the range
    would change, is copied)."""
    work = ip.duplicate() if ip.getBitDepth() == 24 else ip
    before = (ip.getMin(), ip.getMax())
    try:
        if stats is not None:
            ContrastEnhancer().stretchHistogram(work, AUTO_SATURATION, stats)
        else:
            ContrastEnhancer().stretchHistogram(work, AUTO_SATURATION)
        lo, hi = work.getMin(), work.getMax()
    finally:
        if work is ip:
            ip.setMinAndMax(before[0], before[1])
    if hi <= lo:
        return full_range(ip)
    return lo, hi


def auto_range_for(ip, outline):
    """Per-image range: saturated Auto for images, full min-max for outline/label
    images (so no label shares the top colour)."""
    return full_range(ip) if outline else auto_range(ip)


def read_image(path, need_auto, outline):
    """The slow part of showing a channel file, safe to run in a background thread:
    open it, one statistics pass (histogram + min/max), and its Auto range if needed.
    Returns None if the file can't be opened."""
    imp = open_image(path)
    if imp is None:
        return None
    ip = imp.getProcessor()
    bits = imp.getBitDepth()
    stats = ImageStatistics.getStatistics(ip, Measurements.MIN_MAX, None)
    if bits in (8, 24):
        full = (0.0, 255.0)
    else:
        full = (stats.min, stats.max) if stats.max > stats.min else (stats.min, stats.min + 1)
    auto = None
    if need_auto:
        auto = full if outline else auto_range(ip, stats)
    # (stats.histogram is shadowed by a method in Jython: use getHistogram())
    return {"imp": imp, "ip": ip, "bits": bits, "counts": list(stats.getHistogram()),
            "hmin": stats.histMin, "hmax": stats.histMax, "full": full, "auto": auto}


def full_range(ip):
    """8-bit/RGB: 0-255. 16/32-bit: darkest to brightest pixel of this image."""
    if ip.getBitDepth() in (8, 24):
        return 0.0, 255.0
    stats = ImageStatistics.getStatistics(ip, Measurements.MIN_MAX, None)
    if stats.max <= stats.min:
        return stats.min, stats.min + 1
    return stats.min, stats.max


def render_rgb(ip, lo, hi, lut):
    """RGB copy of the image exactly as Fiji draws it on screen
    (same display range, same LUT). Original pixels are not changed."""
    ip2 = ip.duplicate()
    if ip2.getBitDepth() == 24:      # already colour: only the range applies
        ip2.setMinAndMax(lo, hi)
        return ip2
    ip2.setLut(lut)
    ip2.setMinAndMax(lo, hi)
    return ColorProcessor(ip2.createImage())


def merge_rgb(layers, mode):
    """Blend RGB layers of the same size: Blitter.ADD (sum, clipped at 255 per
    colour) or Blitter.MAX (brightest wins). Returns a new ColorProcessor."""
    out = layers[0].duplicate()
    for cp in layers[1:]:
        out.copyBits(cp, 0, 0, mode)
    return out


def weighted(rgb, weight_pct):
    """Scale an RGB layer's brightness for the merge (100 = unchanged, clipped at 255)."""
    if weight_pct != 100:
        rgb.multiply(weight_pct / 100.0)
    return rgb


def outline_rgb(ip, lo, hi, lut):
    """Outline image -> RGB layer whose background (pixel value 0) is black, so it
    can be drawn with black transparent. A colour image is used as is; a grey or
    label image takes its tab's LUT and range, and its 0 pixels are forced to black
    whatever the LUT (an inverted LUT would otherwise paint them white)."""
    if ip.getBitDepth() == 24:
        return ip.duplicate()
    rgb = render_rgb(ip, lo, hi, lut)
    t = ip.duplicate()
    top = max(1.0, t.maxValue())
    t.setThreshold(1e-9 if ip.getBitDepth() == 32 else 1, top, ImageProcessor.NO_LUT_UPDATE)
    mask = t.createMask()                       # 255 where the outline image is not 0
    mc = ColorProcessor(ip.getWidth(), ip.getHeight())
    for c in (1, 2, 3):
        mc.setChannel(c, mask)
    rgb.copyBits(mc, 0, 0, Blitter.AND)
    return rgb


def outline_roi(rgb):
    """Overlay element showing an outline layer, black = transparent."""
    roi = ImageRoi(0, 0, rgb)
    roi.setZeroTransparent(True)
    return roi


def file_pixel_size_um(cal):
    """Pixel width in micrometres from the image's own calibration, or None."""
    if cal is None or not cal.scaled():
        return None
    unit = cal.getUnit().lower().replace(u"\u00b5", "u").replace(u"\u03bc", "u")
    factor = {"um": 1.0, "micron": 1.0, "microns": 1.0, "micrometer": 1.0,
              "nm": 0.001, "mm": 1000.0}.get(unit)
    if factor is None:
        return None
    return cal.pixelWidth * factor


def scale_bar_overlay(width, height, pixel_um, length_um, position, color_name, show_label):
    """Overlay holding a scale bar (and its label), sized relative to the image.
    Returns None if the bar is longer than the image."""
    color = Color.WHITE if color_name == "White" else Color.BLACK
    bar_w = max(1, int(round(length_um / pixel_um)))
    thick = max(3, int(round(width * 0.012)))
    margin = int(round(width * 0.03))
    if bar_w > width - 2 * margin:
        return None                 # bar would not fit inside the image
    font = Font("SansSerif", Font.BOLD, max(12, int(round(width * 0.035))))
    bx = width - margin - bar_w if position.endswith("right") else margin

    text, lw, lh = None, 0, 0
    if show_label:
        text = TextRoi(0, 0, u"%g %s" % (length_um, MICRON), font)
        lw, lh = text.getBounds().width, text.getBounds().height
    if position.startswith("Lower"):
        by = height - margin - thick
        ly = by - lh
    else:
        ly = margin
        by = margin + lh

    overlay = Overlay()
    bar = Roi(bx, by, bar_w, thick)
    bar.setFillColor(color)
    overlay.add(bar)
    if text is not None:
        lx = int(round(bx + bar_w / 2.0 - lw / 2.0))
        lx = min(max(lx, 0), max(width - lw, 0))   # keep the label inside the image
        text.setLocation(lx, ly)
        text.setStrokeColor(color)
        text.setAntialiased(True)
        overlay.add(text)
    return overlay


def save_image(imp, path, ext):
    saver = FileSaver(imp)
    if ext == "png":
        return saver.saveAsPng(path)
    if ext == "jpg":
        return saver.saveAsJpeg(path)
    if imp.getStackSize() > 1:
        return saver.saveAsTiffStack(path)
    return saver.saveAsTiff(path)
