"""The panel's own controls: the frequency display, the S-meter, and buttons,
drop-downs and labels that behave as a radio's front panel should."""
from PySide6.QtCore import QRectF, Qt, Signal
from PySide6.QtGui import QColor, QFontMetrics, QPainter
from PySide6.QtWidgets import QComboBox, QLabel, QPushButton, QWidget

from .. import colors as c
from ..bands import digit_places, format_frequency
from .style import set_property

PLACEHOLDER = "-.---.---"
HINT = "double-click: go to, presets"


def plain(text):
    """text as a button shows it: a lone "&" would make a keyboard shortcut (Alt
    and the next letter), which for a macro button would transmit."""
    return text.replace("&", "&&")


def button(text, on_click=None, width=None):
    """A button that never takes the keyboard, so Space or Enter cannot press it
    (or key the transmitter) by accident."""
    b = QPushButton(plain(text))
    b.setFocusPolicy(Qt.FocusPolicy.NoFocus)
    b.setAutoDefault(False)
    if width:
        b.setMinimumWidth(width)
    if on_click:
        b.clicked.connect(lambda _checked=False: on_click())
    return b


def label(text="", font=None, muted=False, color=None):
    lbl = QLabel(text)
    if font:
        lbl.setFont(font)
    if muted:
        set_property(lbl, "muted", True)
    if color:
        lbl.setStyleSheet(f"color: {color};")
    return lbl


class Combo(QComboBox):
    """A drop-down the mouse wheel does not change: scrolling over the panel must
    not change band or mode. opening is called just before the list shows."""

    def __init__(self, items=(), opening=None):
        super().__init__()
        self.addItems(list(items))
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.opening = opening

    def wheelEvent(self, e):
        e.ignore()

    def showPopup(self):
        if self.opening:
            self.opening()
        super().showPopup()

    def show_text(self, text):
        """Choose text ("" or an unknown text chooses nothing), without acting on it."""
        i = self.findText(text)
        if i != self.currentIndex():
            self.setCurrentIndex(i)


class Wheel:
    """Turns wheel movement, fine touchpad movement included, into steps."""

    def __init__(self):
        self.sum = 0

    def steps(self, event):
        self.sum += event.angleDelta().y()
        n = int(self.sum / 120)
        self.sum -= 120 * n
        return n


class ClickLabel(QLabel):
    """A value that is clicked, or turned with the wheel."""
    clicked = Signal()
    turned = Signal(int)                 # +1 or -1

    def __init__(self, text=""):
        super().__init__(text)
        self.wheel = Wheel()

    def mousePressEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton:
            self.clicked.emit()

    def wheelEvent(self, e):
        n = self.wheel.steps(e)
        for _ in range(abs(n)):
            self.turned.emit(1 if n > 0 else -1)
        e.accept()


class FreqDisplay(QWidget):
    """Each digit can be tuned on its own: point at it and turn the wheel, or
    click it and use the Up and Down keys (Left and Right move to another digit).
    Digits tune by their place value. A double-click calls on_open. With
    on_click, a click calls that instead of choosing a digit."""
    PAD = 14                             # left and right of the digits
    CELL = 4                             # added to each character's width

    def __init__(self, on_step, font, on_open=None, on_click=None):
        super().__init__()
        self.on_step, self.on_open, self.on_click = on_step, on_open, on_click
        self.setFont(font)
        self.text = None
        self.cells = []                  # (x, width, character, place or None)
        self.hover = None
        self.selected = None
        self.color = None                # None: the usual digit color
        self.wheel = Wheel()
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.FocusPolicy.ClickFocus)
        if on_open:
            self.setCursor(Qt.CursorShape.PointingHandCursor)
            self.setToolTip(HINT)
        self.set(None)

    def set(self, hz):
        text = format_frequency(hz) if hz is not None else PLACEHOLDER
        if text == self.text:
            return
        self.text = text
        metrics = QFontMetrics(self.font())
        cells, x = [], self.PAD
        for char, place in zip(text, digit_places(text)):
            w = metrics.horizontalAdvance(char) + self.CELL
            cells.append((x, w, char, place))
            x += w
        self.cells = cells
        # The height comes from the ascent: a font's line box leaves much more room
        # above the digits than they need.
        ascent = metrics.ascent()
        margin, cap = round(ascent * 0.22), round(ascent * 0.72)
        self.baseline = margin + cap
        self.setFixedSize(x + self.PAD, cap + 2 * margin)
        self.update()

    def set_color(self, color):
        if color != self.color:
            self.color = color
            self.update()

    def paintEvent(self, _e):
        p = QPainter(self)
        p.fillRect(self.rect(), QColor(c.INSET))
        p.setFont(self.font())
        for x, w, char, place in self.cells:
            fg = self.color or c.TRACE
            if place is not None and place == self.hover:
                p.fillRect(x, 2, w, self.height() - 4, QColor(c.TILE_HI))
                fg = c.TEXT
            elif place is not None and place == self.selected:
                p.fillRect(x, 2, w, self.height() - 4, QColor(c.ACCENT))
                fg = c.ACCENT_INK
            p.setPen(QColor(fg))
            p.drawText(x + self.CELL // 2, self.baseline, char)

    def place_at(self, x):
        return next((place for cx, w, _c, place in self.cells if cx <= x < cx + w), None)

    def mouseMoveEvent(self, e):
        place = self.place_at(e.position().x())
        if place != self.hover:
            self.hover = place
            self.update()

    def leaveEvent(self, _e):
        self.hover = None
        self.update()

    def mousePressEvent(self, e):
        if e.button() != Qt.MouseButton.LeftButton:
            return
        if self.on_click:
            self.on_click()
            return
        place = self.place_at(e.position().x())
        if place is not None:
            self.selected = place
            self.update()

    def mouseDoubleClickEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton and self.on_open:
            self.on_open()

    def wheelEvent(self, e):
        place = self.place_at(e.position().x())
        n = self.wheel.steps(e)
        if place is not None:
            for _ in range(abs(n)):
                self.on_step(place, 1 if n > 0 else -1)
        e.accept()

    def keyPressEvent(self, e):
        places = [place for *_rest, place in self.cells if place is not None]
        key = e.key()
        if key in (Qt.Key.Key_Up, Qt.Key.Key_Down) and self.selected is not None:
            self.on_step(self.selected, 1 if key == Qt.Key.Key_Up else -1)
        elif key in (Qt.Key.Key_Left, Qt.Key.Key_Right) and places:
            cur = self.selected if self.selected is not None else 0
            cur += 1 if key == Qt.Key.Key_Left else -1
            self.selected = min(max(cur, min(places)), max(places))
            self.update()
        else:
            super().keyPressEvent(e)


class SegmentMeter(QWidget):
    """A short bar of segments: set(value) lights them in proportion to value / full."""
    SEGMENTS, SEG_W, GAP, HEIGHT = 16, 9, 3, 16

    def __init__(self, full):
        super().__init__()
        self.full = full
        self.lit = 0
        self.setFixedSize(self.SEGMENTS * (self.SEG_W + self.GAP) - self.GAP, self.HEIGHT)

    def set(self, value):
        share = min(max((value or 0) / self.full, 0.0), 1.0)
        lit = int(share * self.SEGMENTS + 0.5)
        if lit != self.lit:
            self.lit = lit
            self.update()

    def paintEvent(self, _e):
        p = QPainter(self)
        for i in range(self.SEGMENTS):
            p.fillRect(QRectF(i * (self.SEG_W + self.GAP), 0, self.SEG_W, self.HEIGHT),
                       QColor(c.ACCENT if i < self.lit else c.PANEL))
