"""Swing building blocks: error reporting, layout helpers, histogram, plate and image viewer."""

import math
import os
import traceback

from ij import IJ
from ij.util import Java2
from jarray import array
from java.awt import (BasicStroke, BorderLayout, Color, Cursor, Dimension, FlowLayout, Font,
                      GridLayout, LayoutManager, RenderingHints)
from java.awt.event import ActionListener, ComponentAdapter, MouseAdapter, WindowAdapter
from java.awt.image import BufferedImage
from java.io import File
from java.lang import Integer, Exception as JavaException, Runnable, String
from javax.swing import (BorderFactory, BoxLayout, DefaultListModel, Icon, JButton, JCheckBox,
                         JComboBox, JFileChooser, JLabel, JList, JPanel, JRadioButton,
                         JScrollPane, JTextField, ListSelectionModel, Scrollable, SwingUtilities)
from javax.swing.event import ChangeListener, ListSelectionListener

from plate_studio_parts.config import APP_NAME, VERSION
from plate_studio_parts.core import (ViewTransform, clean_path, existing_folder_above,
                                     html_escape, middle_ellipsis)


# ========================================
#  Small Swing helpers
# ========================================
_ERRORS = {"say": None}     # set to the main window's status function at start
WINDOW_TITLE = APP_NAME + " v" + VERSION


def report_error(where):
    """Never fail silently: full details to the Fiji Log window, a short line in
    the status bar. Call from inside an 'except' block."""
    details = traceback.format_exc()
    try:
        IJ.log("%s - error in %s:\n%s" % (APP_NAME, where, details))
        last = [l for l in details.strip().split("\n") if l.strip()][-1].strip()
        say = _ERRORS["say"]
        if say is not None:
            msg = "Error in %s: %s (details in the Fiji Log window)" % (where, last)
            if SwingUtilities.isEventDispatchThread():
                say(msg)
            else:                          # from the export/scan thread: hand over to Swing
                SwingUtilities.invokeLater(_Run(lambda: say(msg)))
    except (Exception, JavaException):
        pass


def safe(fn, where=None):
    """Wrap a button/slider/tab handler so any error is reported (see report_error)."""
    def wrapper(*args):
        try:
            return fn(*args)
        except (Exception, JavaException):
            name = where or getattr(fn, "__name__", "")
            report_error(name if name and not name.startswith("<") else "this action")
    return wrapper


class _Run(Runnable):
    def __init__(self, fn):
        self.fn = fn

    def run(self):
        safe(self.fn)()


class _On(ActionListener, ChangeListener, ListSelectionListener):
    """One listener for menus, sliders, tabs and lists; errors are reported."""
    def __init__(self, fn):
        self.fn = safe(fn)

    def actionPerformed(self, event):
        self.fn(event)

    def stateChanged(self, event):
        self.fn(event)

    def valueChanged(self, event):
        self.fn(event)


class _OnClose(WindowAdapter):
    def __init__(self, fn):
        self.fn = safe(fn)

    def windowClosing(self, event):
        self.fn()


def on_ui(fn):
    """Run fn on the Swing thread (needed when called from the export thread)."""
    SwingUtilities.invokeLater(_Run(fn))


BG = Color(0xF3, 0xF3, 0xF3)          # window background
LINE = Color(0xD6, 0xD6, 0xD6)        # card borders
ACCENT = Color(0x2F, 0x63, 0xB5)      # step numbers, primary button
MUTED = Color(0x5C, 0x5C, 0x5C)       # hints
HIDDEN = Color(0xC9, 0xD8, 0xEE)      # plate: well with images, hidden
CURRENT = Color(0xE8, 0x89, 0x0C)     # plate: ring around the well shown
WARN = Color(0xB0, 0x6A, 0x00)        # plate: a channel is missing in this well


# ========================================
#  Layout: sizes always come from the content *now*, never stored when built
#  (content arrives later: channels, fields, file names). Only widths of the
#  side columns are fixed (config.py).
# ========================================
class WrapLayout(LayoutManager):
    """Left-aligned FlowLayout whose height includes the extra lines it wraps onto, so a
    row too wide for its card grows taller instead of hiding its last controls.
    (Placement itself is done by a FlowLayout; this only reports the right size.)"""
    def __init__(self, hgap=5, vgap=2):
        self.flow = FlowLayout(FlowLayout.LEFT, hgap, vgap)
        self.hgap, self.vgap = hgap, vgap
        self.reported = None          # height last given to the card (see layoutContainer)

    def addLayoutComponent(self, name, component):
        pass

    def removeLayoutComponent(self, component):
        pass

    def preferredLayoutSize(self, target):
        d = self.lines_size(target, True)
        self.reported = d.height
        return d

    def minimumLayoutSize(self, target):
        return self.lines_size(target, False)

    def lines_size(self, target, preferred):
        """Size when laid out at the row's current width (one line until it has one).
        Lines break exactly where FlowLayout breaks them."""
        ins = target.getInsets()
        hgap, vgap = self.hgap, self.vgap
        room = (target.getWidth() or Integer.MAX_VALUE // 2) - ins.left - ins.right - 2 * hgap
        width = height = line_w = line_h = 0
        for c in target.getComponents():
            if not c.isVisible():
                continue
            d = c.getPreferredSize() if preferred else c.getMinimumSize()
            if line_w and line_w + d.width > room:        # FlowLayout starts a new line
                width, height = max(width, line_w), height + line_h + vgap
                line_w = line_h = 0
            line_w += (hgap if line_w else 0) + d.width
            line_h = max(line_h, d.height)
        width, height = max(width, line_w), height + line_h
        return Dimension(width + ins.left + ins.right + 2 * hgap,
                         height + ins.top + ins.bottom + 2 * vgap)

    def layoutContainer(self, target):
        self.flow.layoutContainer(target)
        # Its height was asked before its width was known: if it now needs another number
        # of lines, ask for a new layout (once: then both agree; a row squeezed by a
        # too-short window does not loop, as 'reported' does not change)
        if target.getWidth() and self.lines_size(target, True).height != self.reported:
            SwingUtilities.invokeLater(_Run(target.revalidate))


class _Fit(JPanel):
    """Panel never taller than its content now: spare height in a card goes to the part
    meant to grow (image, plate filler, file list), and it grows when content is added."""
    def getMaximumSize(self):
        return Dimension(Integer.MAX_VALUE, self.getPreferredSize().height)


class _Bar(JPanel):
    """One component, full width, fixed height (buttons, Previous/Next, button pairs)."""
    def __init__(self, component, height):
        JPanel.__init__(self, BorderLayout())
        self.bar_height = height
        self.setOpaque(False)
        self.setAlignmentX(0.0)
        self.add(component, BorderLayout.CENTER)

    def getPreferredSize(self):
        return Dimension(self.getComponent(0).getPreferredSize().width,
                         getattr(self, "bar_height", 30))

    def getMaximumSize(self):
        return Dimension(Integer.MAX_VALUE, getattr(self, "bar_height", 30))


class Column(JPanel, Scrollable):
    """Column of cards with a fixed width; its height is always its content's height.
    In a scroll pane it takes the visible width and scrolls when taller than the window."""
    def __init__(self, width):
        JPanel.__init__(self)
        self.column_width = width
        self.setOpaque(False)
        self.setLayout(BoxLayout(self, BoxLayout.Y_AXIS))

    def getPreferredSize(self):
        return Dimension(getattr(self, "column_width", 300),
                         self.getLayout().preferredLayoutSize(self).height)

    def getMaximumSize(self):
        return Dimension(getattr(self, "column_width", 300), Integer.MAX_VALUE)

    def getPreferredScrollableViewportSize(self):
        return self.getPreferredSize()

    def getScrollableUnitIncrement(self, visible, orientation, direction):
        return 16

    def getScrollableBlockIncrement(self, visible, orientation, direction):
        return max(16, visible.height - 32)

    def getScrollableTracksViewportWidth(self):
        return True

    def getScrollableTracksViewportHeight(self):
        """Fill the window when shorter than it; scroll when taller."""
        parent = self.getParent()
        return parent is not None and parent.getHeight() > self.getPreferredSize().height


def relayout(*components):
    """Content of these changed (tickboxes added/removed...): lay the window out again."""
    for c in components:
        c.revalidate()
        c.repaint()


def row(*components):
    """One line of controls (more lines if they don't fit the width)."""
    p = _Fit(WrapLayout())
    p.setOpaque(False)
    for c in components:
        if isinstance(c, (JLabel, JCheckBox, JRadioButton)):
            c.setOpaque(False)
        p.add(c)
    p.setAlignmentX(0.0)
    return p


def section(title, rows):
    """Group of rows, no border (title kept for readability of the code)."""
    p = _Fit()
    p.setOpaque(False)
    p.setLayout(BoxLayout(p, BoxLayout.Y_AXIS))
    for r in rows:
        if not isinstance(r, JPanel):
            r = row(r)
        r.setAlignmentX(0.0)
        p.add(r)
    p.setAlignmentX(0.0)
    return p


def card(step, title, parts, grow=False):
    """White card with a numbered header: '1  PLATE'. Parts are rows or any component.
    grow=True: the card takes the column's spare height (given to its growing part)."""
    p = JPanel() if grow else _Fit()
    p.setLayout(BoxLayout(p, BoxLayout.Y_AXIS))
    p.setBackground(Color.WHITE)
    p.setBorder(BorderFactory.createCompoundBorder(
        BorderFactory.createLineBorder(LINE), BorderFactory.createEmptyBorder(8, 10, 10, 10)))
    head = JLabel("<html><b><font color='#2f63b5'>%s</font>&nbsp;&nbsp;%s</b></html>"
                  % (step, title.upper()))
    head.setBorder(BorderFactory.createEmptyBorder(0, 4, 6, 0))
    p.add(head)
    head.setAlignmentX(0.0)
    for part in parts:
        if not isinstance(part, JPanel) and not isinstance(part, JScrollPane):
            part = row(part)
        part.setAlignmentX(0.0)
        p.add(part)
    p.setAlignmentX(0.0)
    return p


def fit_panel(layout):
    """Plain panel with a layout, never taller than its content (e.g. a bottom bar)."""
    p = _Fit(layout)
    p.setOpaque(False)
    return p


def stretch(component, height):
    """Component as wide as its card, of a fixed height."""
    return _Bar(component, height)


class Note(JLabel):
    """Hint text set later (merge details, file name...) in a narrow column: wraps onto
    more lines within its width (ellipsis=True: long single words such as file names are
    shortened in the middle instead); the full text is its tooltip."""
    def __init__(self, width, italic=True):
        JLabel.__init__(self, " ")
        self.wrap_width = width
        if italic:
            self.setFont(self.getFont().deriveFont(Font.ITALIC, 11.0))
            self.setForeground(MUTED)
        else:
            self.setFont(self.getFont().deriveFont(Font.BOLD))

    def set_note(self, text, ellipsis=False, extra=""):
        """extra: plain text added after (not shortened)."""
        shown = middle_ellipsis(text, self.wrap_width // 7) if ellipsis else text
        if not (shown + extra).strip():
            self.setText(" ")
            self.setToolTipText(None)
            return
        self.setText("<html><div style='width:%dpx'>%s%s</div></html>"
                     % (self.wrap_width, html_escape(shown), html_escape(extra)))
        self.setToolTipText(text + extra if shown != text else None)   # shortened: full text


class _Primary(JButton):
    """The one emphasised action: blue, drawn here (Windows ignores button colours)."""
    def paintComponent(self, g):
        g.setColor(ACCENT if self.isEnabled() else LINE)
        g.fillRoundRect(0, 0, self.getWidth(), self.getHeight(), 6, 6)
        self.super__paintComponent(g)


def primary(text, action):
    b = _Primary(text)
    b.addActionListener(_On(action))
    b.setContentAreaFilled(False)
    b.setBorderPainted(False)
    b.setForeground(Color.WHITE)
    b.setFocusPainted(False)
    b.setFont(b.getFont().deriveFont(Font.BOLD))
    return b


def file_list(height, width=300):
    """Monospaced single-selection list in a scroll pane: (list, scroll)."""
    l = JList(DefaultListModel())
    l.setSelectionMode(ListSelectionModel.SINGLE_SELECTION)
    l.setFont(Font("Monospaced", Font.PLAIN, 12))
    sc = JScrollPane(l)
    sc.setAlignmentX(0.0)
    sc.setPreferredSize(Dimension(width, height))
    sc.setMaximumSize(Dimension(Integer.MAX_VALUE, height if height < 200 else Integer.MAX_VALUE))
    return l, sc


def split(*components):
    """Components side by side, equal widths, full width."""
    p = JPanel(GridLayout(1, len(components), 6, 0))
    p.setOpaque(False)
    for c in components:
        p.add(c)
    return stretch(p, 30)


class _Dot(Icon):
    """Small colour dot for a channel tab (hollow for an outline layer)."""
    def __init__(self, color, hollow):
        self.color, self.hollow = color, hollow

    def paintIcon(self, c, g, x, y):
        if not self.hollow:
            g.setColor(self.color)
            g.fillOval(x, y + 1, 9, 9)
        g.setColor(Color.GRAY)
        g.drawOval(x, y + 1, 9, 9)

    def getIconWidth(self):
        return 11

    def getIconHeight(self):
        return 11


def filler():
    """Empty space that takes up the leftover height of a card."""
    p = JPanel()
    p.setOpaque(False)
    return p


def combo(items):
    return JComboBox(array(items, String))


def label(text, width=95):
    """Label with a fixed width, so fields line up."""
    l = JLabel(text)
    l.setPreferredSize(Dimension(width, l.getPreferredSize().height))
    return l


def hint(text):
    h = JLabel(text)
    h.setFont(h.getFont().deriveFont(Font.ITALIC, 11.0))
    h.setForeground(MUTED)
    return h


def with_system_look(fn):
    """Run fn with the Windows look for file dialogs (as Fiji's own dialogs)."""
    saved_laf = Java2.getLookAndFeel()
    Java2.setSystemLookAndFeel()
    try:
        return fn()
    finally:
        Java2.setLookAndFeel(saved_laf)


def choose_folder(parent, title, start_text, must_exist, default=""):
    """Folder picker with a box to paste a path. (The Windows folder dialog Fiji uses
    has only a 'Look in' drop-down, so pasting a path there is awkward.)
    default: folder it opens in when start_text gives none (ignored if unreachable).
    Returns the chosen folder, or None if cancelled."""
    return with_system_look(lambda: _choose_folder(parent, title, start_text, must_exist, default))


def _choose_folder(parent, title, start_text, must_exist, default):
    chooser = JFileChooser()
    chooser.setDialogTitle(title)
    chooser.setFileSelectionMode(JFileChooser.DIRECTORIES_ONLY)
    chooser.setApproveButtonText("Select")
    start = existing_folder_above(start_text)
    if not start and default and os.path.isdir(default):
        start = default
    if start:
        chooser.setCurrentDirectory(File(start))

    msg = hint(" ")
    field = JTextField(clean_path(start_text), 22)

    def accept(event):
        path = clean_path(field.getText())
        if not path:
            return
        if must_exist and not os.path.isdir(path):
            msg.setText("Folder not found")
            return
        chooser.setSelectedFile(File(path))
        chooser.approveSelection()
    field.addActionListener(_On(accept))

    inner = JPanel(GridLayout(3, 1, 0, 4))
    inner.add(JLabel("Or paste a path, then Enter:"))
    inner.add(field)
    inner.add(msg)
    accessory = JPanel(BorderLayout())
    accessory.add(inner, BorderLayout.NORTH)
    accessory.setBorder(BorderFactory.createEmptyBorder(0, 8, 0, 0))
    chooser.setAccessory(accessory)

    if chooser.showOpenDialog(parent) == JFileChooser.APPROVE_OPTION:
        return chooser.getSelectedFile().getAbsolutePath()
    return None


# ========================================
#  Histogram panel: grey histogram, blue min/max markers, LUT colour bar below
# ========================================
class HistogramPanel(JPanel):
    """Grey histogram, blue min/max markers, LUT colour bar below. What it draws is
    worked out only when its inputs change (slider drags repaint often)."""
    RAMP = 14  # height of the colour bar in pixels

    def __init__(self):
        JPanel.__init__(self)
        self.setPreferredSize(Dimension(340, 120))
        self.setBackground(Color.WHITE)
        self.counts = None
        self.hmin, self.hmax = 0.0, 1.0       # value range the histogram covers
        self.axis_lo, self.axis_hi = 0.0, 1.0  # value range of the x axis
        self.lo, self.hi = 0.0, 1.0            # current display range
        self.lut = None
        self.log_scale = True
        self.message = "No image loaded"
        self._bars = (None, [])                # (inputs, [(x, y, w, h)])
        self._ramp = (None, None)              # (inputs, 1-pixel-high colour image)

    def set_counts(self, counts):
        self.counts = counts
        self._bars = (None, [])

    def x_of(self, value, width):
        span = self.axis_hi - self.axis_lo
        if span <= 0:
            return 0
        return int(round((value - self.axis_lo) / span * (width - 1)))

    def bars(self, w, plot_h):
        key = (id(self.counts), self.log_scale, w, plot_h, self.hmin, self.hmax,
               self.axis_lo, self.axis_hi)
        if self._bars[0] != key:
            values = [math.log(c + 1) if self.log_scale else float(c) for c in self.counts]
            top = max(values) or 1.0
            bin_w = (self.hmax - self.hmin) / float(len(values))
            rects = []
            for i, v in enumerate(values):
                if v > 0:
                    x0 = self.x_of(self.hmin + i * bin_w, w)
                    x1 = max(x0 + 1, self.x_of(self.hmin + (i + 1) * bin_w, w))
                    bar = int(v / top * (plot_h - 2))
                    rects.append((x0, plot_h - bar, x1 - x0, bar))
            self._bars = (key, rects)
        return self._bars[1]

    def ramp(self, w):
        """Colour each pixel value gets on screen / in the export, as a w x 1 image."""
        key = (w, self.axis_lo, self.axis_hi, self.lo, self.hi, id(self.lut))
        if self._ramp[0] != key:
            img = BufferedImage(max(w, 1), 1, BufferedImage.TYPE_INT_RGB)
            span = self.axis_hi - self.axis_lo
            rng = (self.hi - self.lo) or 1.0
            for x in range(w):
                v = self.axis_lo + span * x / float(max(w - 1, 1))
                idx = min(255, max(0, int((v - self.lo) / rng * 255 + 0.5)))
                img.setRGB(x, 0, self.lut.getRGB(idx))
            self._ramp = (key, img)
        return self._ramp[1]

    def paintComponent(self, g):
        self.super__paintComponent(g)
        w, h = self.getWidth(), self.getHeight()
        plot_h = h - self.RAMP - 4
        if self.counts is None:
            g.setColor(Color.GRAY)
            g.drawString(self.message, 10, plot_h // 2)
            return
        g.setColor(BAR_GREY)
        for x, y, bw, bh in self.bars(w, plot_h):
            g.fillRect(x, y, bw, bh)
        if self.lut is not None:
            g.drawImage(self.ramp(w), 0, h - self.RAMP, w, self.RAMP, None)
        g.setColor(MARKER_BLUE)
        for v in (self.lo, self.hi):
            x = self.x_of(v, w)
            g.drawLine(x, 0, x, plot_h)
        g.setColor(Color.LIGHT_GRAY)
        g.drawRect(0, 0, w - 1, plot_h)


BAR_GREY = Color(120, 120, 120)
MARKER_BLUE = Color(0, 110, 210)


# ========================================
#  Plate map: click a well to go to it, right-click (or drag) to show / hide
# ========================================
class _PlateMouse(MouseAdapter):
    def __init__(self, plate):
        self.plate = plate

    def mousePressed(self, event):
        safe(self.plate.on_press, "plate")(event)

    def mouseDragged(self, event):
        safe(self.plate.on_drag, "plate")(event)

    def mouseReleased(self, event):
        safe(self.plate.on_release, "plate")(event)


class PlatePanel(JPanel):
    """One circle per well: blue = shown, light blue = hidden, white = no images.
    Orange ring = well on screen; small amber dot = a channel missing there."""
    LABEL = 18      # room for row letters / column numbers

    def __init__(self, app):
        JPanel.__init__(self)
        self.app = app
        self.rows, self.cols = 8, 12
        self.info = {}          # well -> [number of image sets, a channel missing?]
        self.hidden = set()
        self.current = None
        self.message = "Choose a folder in Setup."
        self.drag = None        # (hide?, wells done) during a right-button drag
        self.setBackground(Color.WHITE)
        self.setToolTipText("")
        mouse = _PlateMouse(self)
        self.addMouseListener(mouse)
        self.addMouseMotionListener(mouse)
        self.set_shape(8, 12)

    def set_shape(self, rows, cols):
        self.rows, self.cols = rows, cols
        size = Dimension(self.LABEL + cols * self.cell() + 2, self.LABEL + rows * self.cell() + 2)
        self.setPreferredSize(size)
        self.setMaximumSize(size)
        self.revalidate()                  # its row follows (sizes come from content)

    def cell(self):
        return 22 if self.cols <= 12 else 11

    def well_at(self, x, y):
        c, x, y = self.cell(), x - self.LABEL, y - self.LABEL
        if x < 0 or y < 0 or x // c >= self.cols or y // c >= self.rows:
            return None
        return "%s%02d" % (chr(65 + y // c), x // c + 1)

    def shows_hidden(self, w):
        """Hidden on screen: as decided, or as the drag in progress will make it."""
        if self.drag is not None and w in self.drag[1]:
            return self.drag[0]
        return w in self.hidden

    def getToolTipText(self, event=None):
        if event is None:              # Swing also asks without a mouse position
            return None
        w = self.well_at(event.getX(), event.getY())
        if w is None:
            return None
        if w not in self.info:
            return "%s: no images" % w
        n, missing = self.info[w]
        return "%s: %d image set%s%s - %s" % (w, n, "" if n == 1 else "s",
                                             ", a channel missing" if missing else "",
                                             "hidden" if self.shows_hidden(w) else "shown")

    def on_press(self, event):
        w = self.well_at(event.getX(), event.getY())
        if w not in self.info:
            return
        if SwingUtilities.isRightMouseButton(event) or event.isControlDown():
            self.drag = (w not in self.hidden, set([w]))    # (hide?, wells crossed)
            self.repaint()
        else:
            self.app.go_to_well(w)

    def on_drag(self, event):
        """Right-drag: only marks the wells crossed; nothing loads until release."""
        w = self.well_at(event.getX(), event.getY())
        if self.drag is not None and w in self.info and w not in self.drag[1]:
            self.drag[1].add(w)
            self.repaint()

    def on_release(self, event):
        if self.drag is not None:
            hide, wells = self.drag
            self.drag = None
            self.app.set_wells_hidden(sorted(wells), hide)    # one update for the whole drag

    def paintComponent(self, g):
        self.super__paintComponent(g)
        g.setRenderingHint(RenderingHints.KEY_ANTIALIASING, RenderingHints.VALUE_ANTIALIAS_ON)
        if not self.info:
            g.setColor(MUTED)
            g.drawString(self.message, 4, 20)
            return
        c, L = self.cell(), self.LABEL
        d = c - 4
        g.setFont(Font("SansSerif", Font.PLAIN, 10 if c > 20 else 8))
        g.setColor(MUTED)
        for col in range(self.cols):
            g.drawString(str(col + 1), L + col * c + (c // 2 - 3 if col < 9 else c // 2 - 6), 12)
        for r in range(self.rows):
            g.drawString(chr(65 + r), 4, L + r * c + c // 2 + 4)
        for r in range(self.rows):
            for col in range(self.cols):
                w = "%s%02d" % (chr(65 + r), col + 1)
                x, y = L + col * c + 2, L + r * c + 2
                if w in self.info:
                    g.setColor(HIDDEN if self.shows_hidden(w) else ACCENT)
                    g.fillOval(x, y, d, d)
                    if self.info[w][1]:
                        g.setColor(WARN)
                        g.fillOval(x + d - d // 3, y, d // 3 + 1, d // 3 + 1)
                else:
                    g.setColor(Color.WHITE)
                    g.fillOval(x, y, d, d)
                    g.setColor(LINE)
                    g.drawOval(x, y, d, d)
                if w == self.current:
                    g.setColor(CURRENT)
                    g.setStroke(BasicStroke(2.0))
                    g.drawOval(x - 2, y - 2, d + 3, d + 3)
                    g.setStroke(BasicStroke(1.0))


# ========================================
#  Image viewer inside the main window: drag to pan, scroll to zoom
# ========================================
class _ViewMouse(MouseAdapter):
    def __init__(self, view):
        self.view = view

    def mousePressed(self, event):
        safe(self.view.on_press, "image viewer")(event)

    def mouseDragged(self, event):
        safe(self.view.on_drag, "image viewer")(event)

    def mouseReleased(self, event):
        self.view.drag = None

    def mouseMoved(self, event):
        safe(self.view.on_move, "image viewer")(event)

    def mouseExited(self, event):
        safe(self.view.report, "image viewer")(None)

    def mouseClicked(self, event):
        if event.getClickCount() == 2:
            safe(self.view.zoom_at, "image viewer")(2.0, event.getX(), event.getY())

    def mouseWheelMoved(self, event):
        safe(self.view.on_wheel, "image viewer")(event)


class _ViewResize(ComponentAdapter):
    def __init__(self, view):
        self.view = view

    def componentResized(self, event):
        safe(self.view.on_resize, "image viewer")()


class ViewerPanel(JPanel):
    """Shows one picture (a java.awt Image of what an export would write). Drag to pan,
    scroll or double-click to zoom; the zoom/pan maths is ViewTransform (core.py).
    on_pixel(x, y or None) reports the image pixel under the mouse; on_zoom() a change."""
    WHEEL_STEP = 1.25

    def __init__(self, on_pixel=None, on_zoom=None):
        JPanel.__init__(self)
        self.t = ViewTransform()
        self.image = None
        self.levels = []          # the image, then halves of it (drawn when zoomed out)
        self.message = "No image yet: choose a folder in Setup."
        self.drag = None
        self.on_pixel, self.on_zoom = on_pixel, on_zoom
        self.setBackground(Color.BLACK)
        self.setPreferredSize(Dimension(560, 480))
        self.setCursor(Cursor.getPredefinedCursor(Cursor.MOVE_CURSOR))
        mouse = _ViewMouse(self)
        self.addMouseListener(mouse)
        self.addMouseMotionListener(mouse)
        self.addMouseWheelListener(mouse)
        self.addComponentListener(_ViewResize(self))

    def set_image(self, image, width, height):
        self.image, self.message = image, None
        self.levels = [image]
        self.t.set_viewport(self.getWidth(), self.getHeight())
        self.t.set_image_size(width, height)
        self.zoomed()

    def show_message(self, text):
        """Nothing to show (no set, channel missing...): black with a line of text."""
        self.image, self.message = None, text
        self.levels = []
        self.repaint()

    # --- zoom and pan
    def zoomed(self):
        if self.on_zoom is not None:
            self.on_zoom()
        self.repaint()

    def zoom_at(self, factor, x, y):
        self.t.zoom_at(factor, x, y)
        self.zoomed()

    def zoom_by(self, factor):
        self.t.zoom_centre(factor)
        self.zoomed()

    def fit(self):
        self.t.fit()
        self.zoomed()

    def one_to_one(self):
        self.t.set_zoom(1.0)
        self.zoomed()

    def on_resize(self):
        self.t.set_viewport(self.getWidth(), self.getHeight())
        self.zoomed()

    def on_press(self, event):
        self.drag = (event.getX(), event.getY())

    def on_drag(self, event):
        if self.drag is not None:
            x, y = event.getX(), event.getY()
            self.t.pan(x - self.drag[0], y - self.drag[1])
            self.drag = (x, y)
            self.repaint()
        self.on_move(event)

    def on_wheel(self, event):
        steps = event.getPreciseWheelRotation()      # trackpads give fractions
        self.zoom_at(self.WHEEL_STEP ** (-steps), event.getX(), event.getY())

    def on_move(self, event):
        self.report(self.t.to_image(event.getX(), event.getY()) if self.image is not None else None)

    def report(self, pixel):
        if self.on_pixel is not None:
            self.on_pixel(pixel)

    def paintComponent(self, g):
        self.super__paintComponent(g)
        if self.image is None:
            g.setColor(Color(0xBB, 0xBB, 0xBB))
            g.drawString(self.message or "", 14, 24)
            return
        img = self.level_for_zoom()
        (sx0, sy0, sx1, sy1), (dx0, dy0, dx1, dy1) = self.t.visible(img.getWidth(None),
                                                                      img.getHeight(None))
        if sx1 <= sx0 or sy1 <= sy0:
            return
        g.setRenderingHint(RenderingHints.KEY_INTERPOLATION,
                           RenderingHints.VALUE_INTERPOLATION_NEAREST_NEIGHBOR if self.t.z >= 1
                           else RenderingHints.VALUE_INTERPOLATION_BILINEAR)
        g.drawImage(img, dx0, dy0, dx1, dy1, sx0, sy0, sx1, sy1, None)

    def level_for_zoom(self):
        """Zoomed out, a picture is drawn from a copy halved as many times as needed (each
        halving averages 2 x 2 pixels), so thin outlines and single bright pixels stay
        visible instead of being skipped; made once per image and kept until the next."""
        level = 0
        while self.t.z * (2 ** (level + 1)) <= 1.0:
            level += 1
            if level >= len(self.levels):
                prev = self.levels[-1]
                w, h = prev.getWidth(None), prev.getHeight(None)
                if w < 2 or h < 2:
                    return prev
                half = BufferedImage(w // 2, h // 2, BufferedImage.TYPE_INT_RGB)
                g = half.createGraphics()
                g.setRenderingHint(RenderingHints.KEY_INTERPOLATION,
                                   RenderingHints.VALUE_INTERPOLATION_BILINEAR)
                g.drawImage(prev, 0, 0, w // 2, h // 2, 0, 0, (w // 2) * 2, (h // 2) * 2, None)
                g.dispose()
                self.levels.append(half)
        return self.levels[level]
