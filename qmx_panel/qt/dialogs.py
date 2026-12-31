"""The small windows of the Radio tab: a VFO's "go to" and presets, the CW filter
map and "Save to radio"."""
import time

from PySide6.QtCore import QPoint, QRectF, Qt, QTimer
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import (QDialog, QHBoxLayout, QLineEdit, QListWidget, QMessageBox, QVBoxLayout,
                               QWidget)

from .. import colors as c, filters
from ..bands import format_frequency, parse_frequency
from .style import mono
from .widgets import button, label

PENDING_SECONDS = 4


def preset_text(n, hz):
    what = "..." if hz is None else "(empty)" if hz == 0 else format_frequency(hz)
    return f"{n:2d}  {what}"


def ask(parent, title, question):
    """A yes/no question; No is the default."""
    yes, no = QMessageBox.StandardButton.Yes, QMessageBox.StandardButton.No
    return QMessageBox.question(parent, title, question, yes | no, no) == yes


def place(window, x, y):
    """Move window to (x, y) on the screen, kept wholly on it."""
    window.adjustSize()
    area = window.screen().availableGeometry()
    x = max(area.left(), min(x, area.right() - window.width() - 8))
    y = max(area.top(), min(y, area.bottom() - window.height() - 40))
    window.move(x, y)


class VfoWindow(QDialog):
    """Go to a frequency, or load or save one of the radio's presets, for a VFO."""

    def __init__(self, panel, vfo):
        super().__init__(panel)
        self.panel, self.link, self.vfo = panel, panel.link, vfo
        self.rows = None
        self.setWindowTitle(f"VFO {vfo}")
        lay = QVBoxLayout(self)
        lay.addWidget(label(f"VFO {vfo}", font=mono(14, True)))
        line = QHBoxLayout()
        lay.addLayout(line)
        line.addWidget(label("Go to", muted=True))
        self.entry = QLineEdit()
        self.entry.setFont(mono(13))
        self.entry.setFixedWidth(140)
        self.entry.returnPressed.connect(self.go_to)
        line.addWidget(self.entry)
        line.addWidget(button("Set", self.go_to))
        line.addWidget(label("kHz or MHz", muted=True))
        line.addStretch(1)
        lay.addWidget(label("Presets (double-click to load)", muted=True))
        self.listbox = QListWidget()
        self.listbox.setFont(mono(12))
        self.listbox.setMinimumHeight(16 * 20 + 6)
        self.listbox.itemActivated.connect(lambda _item: self.load())   # double-click or Enter
        lay.addWidget(self.listbox)
        buttons = QHBoxLayout()
        lay.addLayout(buttons)
        buttons.addWidget(button("Load", self.load))
        buttons.addWidget(button(f"Save VFO {vfo} here", self.save))
        buttons.addStretch(1)
        buttons.addWidget(button("Close", self.close))
        self.message = label("", muted=True)
        self.message.setWordWrap(True)
        lay.addWidget(self.message)
        self.show_memories(self.link.status())
        self.link.read_memories()
        over = panel.big_disp
        at = over.mapToGlobal(QPoint(over.width() + 12, 0))
        place(self, at.x(), at.y())
        self.show()
        self.activateWindow()
        self.entry.setFocus()

    def show_memories(self, st):
        rows = [preset_text(n, hz) for n, hz in enumerate(st.presets, 1)]
        if rows == self.rows:
            return
        self.rows = rows
        chosen, top = self.listbox.currentRow(), self.listbox.verticalScrollBar().value()
        self.listbox.clear()
        self.listbox.addItems(rows)
        if chosen >= 0:
            self.listbox.setCurrentRow(chosen)
        self.listbox.verticalScrollBar().setValue(top)

    def say(self, text):
        self.message.setText(text)

    def go_to(self):
        try:
            hz = parse_frequency(self.entry.text())
        except ValueError as e:
            self.say(f"Not a frequency: {e}")
            return
        self._tune(hz)

    def load(self):
        n = self.listbox.currentRow()
        hz = None if n < 0 else self.link.status().presets[n]
        if not hz:
            self.say("Choose a preset that holds a frequency.")
            return
        self._tune(hz)

    def _tune(self, hz):
        problem = self.panel.tune(hz, self.vfo)
        if problem:
            self.say(problem)            # stay open so it can be corrected
        else:
            self.close()

    def save(self):
        n = self.listbox.currentRow()
        hz = self.panel.shown(self.vfo)
        if n < 0 or hz is None:
            self.say("Choose the preset to save to.")
            return
        old = self.link.status().presets[n]
        replacing = f", replacing {format_frequency(old)}" if old else ""
        if not ask(self, "Save preset", f"Save {format_frequency(hz)} to preset {n + 1} "
                                        f"in the radio{replacing}?"):
            return
        try:
            self.link.save_preset(n + 1, hz)
        except ValueError as e:
            self.say(str(e))

    def reject(self):                    # Escape
        self.link.stop_cw()              # Escape stops CW from any of the panel's windows
        self.close()

    def closeEvent(self, e):
        if self.panel.vfo_window is self:
            self.panel.vfo_window = None
        super().closeEvent(e)


class FilterMap(QWidget):
    """A dot for each of the QMX+'s CW filters, passbands down, centers across."""

    def __init__(self, on_pick):
        super().__init__()
        self.on_pick = on_pick
        self.current = None
        self.wanted = None
        self.wanted_until = 0.0
        self.setFixedSize(filters.WIDTH, filters.HEIGHT)

    def set_current(self, passband, center):
        pair = (passband, center) if passband and center else None
        changed = pair != self.current
        self.current = pair
        if self.wanted and (pair == self.wanted or time.monotonic() >= self.wanted_until):
            self.wanted = None
            changed = True
        if changed:
            self.update()

    def mousePressEvent(self, e):
        pair = filters.nearest_pair(e.position().x(), e.position().y())
        if pair:
            self.wanted = pair
            self.wanted_until = time.monotonic() + PENDING_SECONDS
            self.update()
            self.on_pick(*pair)

    def paintEvent(self, _e):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.fillRect(self.rect(), QColor(c.INSET))
        p.setFont(mono(9))

        def dot(pair, radius, fill, outline, width=1):
            x, y = filters.dot_position(*pair)
            p.setPen(QPen(QColor(outline), width))
            p.setBrush(QColor(fill) if fill else Qt.BrushStyle.NoBrush)
            p.drawEllipse(QRectF(x - radius, y - radius, 2 * radius, 2 * radius))

        p.setPen(QColor(c.MUTED))
        for center in range(filters.CENTER_MIN, filters.CENTER_MAX + 1, 100):
            x, _ = filters.dot_position(300, center)
            p.drawText(x - 25, 0, 50, 18, Qt.AlignmentFlag.AlignCenter, str(center))
        for passband in filters.PASSBANDS:
            _, y = filters.dot_position(passband, filters.TABLE[passband][0])
            p.drawText(0, y - 9, filters.LEFT - 8, 18,
                       Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter, str(passband))
        for pair in filters.pairs():
            dot(pair, 4, c.TILE, c.LINE)
        if self.wanted and self.wanted != self.current:
            dot(self.wanted, 8, None, c.AMBER, 2)
        if self.current:
            dot(self.current, 7, c.ACCENT, c.TEXT, 2)


class FilterWindow(QDialog):
    """The filter map in a small window; choosing a filter closes it."""

    def __init__(self, panel, under):
        super().__init__(panel)
        self.panel = panel
        self.setWindowTitle("CW filter")
        lay = QVBoxLayout(self)
        lay.addWidget(label("Click a dot: passband (Hz) down, center (Hz) across"))
        self.map = FilterMap(self._pick)
        lay.addWidget(self.map)
        st = panel.link.status()
        self.map.set_current(st.cw_passband, st.cw_center)
        self.adjustSize()
        at = under.mapToGlobal(QPoint(under.width() - self.width(), under.height() + 4))
        place(self, at.x(), at.y())
        self.show()

    def _pick(self, passband, center):
        self.panel.pick_filter(passband, center)
        QTimer.singleShot(250, self.close)

    def closeEvent(self, e):
        if self.panel.filter_win is self:
            self.panel.filter_win = None
        super().closeEvent(e)


class SaveMessageWindow(QDialog):
    """The radio's messages: click the one to replace with text."""

    def __init__(self, panel, text, rows, above):
        super().__init__(panel)
        self.panel = panel
        self.setWindowTitle("Save to radio")
        lay = QVBoxLayout(self)
        lay.setSpacing(2)
        lay.addWidget(label(f"Save \"{text}\" as which message?"))
        for n, row in enumerate(rows, 1):
            lay.addWidget(button(row, lambda n=n: panel.save_message(n, text)))
        foot = QHBoxLayout()
        foot.addStretch(1)
        foot.addWidget(button("Cancel", self.close))
        lay.addLayout(foot)
        self.adjustSize()                # open just above the button that asked
        at = above.mapToGlobal(QPoint(above.width() - self.width(), -self.height() - 40))
        place(self, at.x(), at.y())
        self.show()

    def closeEvent(self, e):
        if self.panel.save_win is self:
            self.panel.save_win = None
        super().closeEvent(e)
