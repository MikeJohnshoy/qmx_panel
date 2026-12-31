"""The Terminal tab: the QMX's own terminal applications. The logic, the
transmit guard and the idle watchdog are in terminal_core; this draws the
24 x 80 screen and passes on the keys."""
import time

from PySide6.QtCore import QEvent, QSize, Qt, QTimer
from PySide6.QtGui import QColor, QFont, QFontMetricsF, QPainter
from PySide6.QtWidgets import QApplication, QFileDialog, QHBoxLayout, QMessageBox, QVBoxLayout, QWidget

from .. import colors as c
from ..term import QUIT
from ..terminal_core import TerminalController, key_to_bytes
from .style import mono, set_property
from .widgets import button, label

WARNING = ("This opens the QMX's terminal applications. CAT stops answering while it is "
           "open, so WSJT-X, Log4OM and TCI pause.\n\n"
           "The Hardware tests transmit and sweep; use a dummy load. Factory reset and "
           "Update firmware are also here. Leaving this tab, closing the window, or two "
           "minutes without a keystroke closes the terminal.\n\nOpen it?")
ROWS, COLS = 24, 80
# Qt's key codes by the names key_to_bytes knows them by
KEY_NAMES = {Qt.Key.Key_Up: "Up", Qt.Key.Key_Down: "Down", Qt.Key.Key_Left: "Left",
             Qt.Key.Key_Right: "Right", Qt.Key.Key_Return: "Return", Qt.Key.Key_Enter: "KP_Enter",
             Qt.Key.Key_Backspace: "BackSpace", Qt.Key.Key_Escape: "Escape", Qt.Key.Key_Q: "q"}


def confirm_open(parent):
    ok, cancel = QMessageBox.StandardButton.Ok, QMessageBox.StandardButton.Cancel
    return QMessageBox.question(parent, "Open terminal", WARNING, ok | cancel, cancel) == ok


def color_of(name, default):
    """A terminal color (a name, or six hex digits) as the panel shows it."""
    if name == "default":
        return default
    return c.ANSI.get(name, "#" + name if len(name) == 6 else default)


class Screen(QWidget):
    """The radio's screen as a fixed grid: each character in its own cell."""

    def __init__(self, on_key):
        super().__init__()
        self.on_key = on_key
        self.rows = []                   # as TerminalController.runs() gives them
        self.setFont(mono(12))
        metrics = QFontMetricsF(self.font())
        self.cell_w = max(1, round(metrics.horizontalAdvance("M")))
        self.cell_h = max(1, round(metrics.lineSpacing()))
        self.ascent = metrics.ascent()
        self.setFixedSize(COLS * self.cell_w + 4, ROWS * self.cell_h + 4)
        self.setFocusPolicy(Qt.FocusPolicy.ClickFocus)

    def sizeHint(self):
        return QSize(COLS * self.cell_w + 4, ROWS * self.cell_h + 4)

    def show_rows(self, rows):
        self.rows = rows
        self.update()

    def text(self):
        return "\n".join("".join(run[0] for run in row) for row in self.rows)

    def event(self, e):
        if e.type() == QEvent.Type.ShortcutOverride:
            e.accept()                   # every key belongs to the radio while this has the keyboard
            return True
        if e.type() == QEvent.Type.KeyPress:
            self.on_key(e)               # here, so that Tab does not move the keyboard elsewhere
            return True
        return super().event(e)

    def focusInEvent(self, e):
        self.update()

    def focusOutEvent(self, e):
        self.update()

    def paintEvent(self, _e):
        p = QPainter(self)
        p.fillRect(self.rect(), QColor(c.INSET))
        p.setPen(QColor(c.ACCENT if self.hasFocus() else c.LINE))
        p.drawRect(0, 0, self.width() - 1, self.height() - 1)
        plain = QFont(self.font())
        bold = QFont(self.font())
        bold.setBold(True)
        for y, row in enumerate(self.rows):
            top, col = 2 + y * self.cell_h, 0
            for data, fg, bg, is_bold, reverse in row:
                f, b = color_of(fg, c.TEXT), color_of(bg, c.INSET)
                if reverse:
                    f, b = b, f
                if b != c.INSET:
                    p.fillRect(2 + col * self.cell_w, top, len(data) * self.cell_w, self.cell_h, QColor(b))
                p.setFont(bold if is_bold else plain)
                p.setPen(QColor(f))
                for char in data:
                    if char != " ":
                        p.drawText(2 + col * self.cell_w, round(top + self.ascent), char)
                    col += 1


class TerminalView(QWidget):
    def __init__(self, port_getter):
        super().__init__()
        self.port_getter = port_getter           # () -> COM port name
        self.ctl = None

        lay = QVBoxLayout(self)
        lay.setContentsMargins(8, 8, 8, 8)
        bar = QHBoxLayout()
        lay.addLayout(bar)
        self.open_btn = button("Open terminal", self.open)
        self.close_btn = button("Close terminal", self.close_terminal)
        self.back_btn = button("Back (Ctrl-Q)", self.back)
        self.save_btn = button("Save transcript", self.save)
        for b in (self.open_btn, self.close_btn, self.back_btn):
            bar.addWidget(b)
        bar.addStretch(1)
        bar.addWidget(self.save_btn)
        self.status_lbl = label("Terminal closed. CAT is available.")
        set_property(self.status_lbl, "warn", True)
        self.status_lbl.setWordWrap(True)
        lay.addWidget(self.status_lbl)
        self.screen = Screen(self.on_key)
        lay.addWidget(self.screen, 0, Qt.AlignmentFlag.AlignHCenter)
        lay.addStretch(1)
        self._sync_buttons()
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.tick)
        self.timer.start(60)

    # ---- state
    def say(self, text):
        self.status_lbl.setText(text)

    def _is_open(self):
        return bool(self.ctl and self.ctl.is_open)

    def _sync_buttons(self):
        up = self._is_open()
        self.open_btn.setEnabled(not up)
        for b in (self.close_btn, self.back_btn, self.save_btn):
            b.setEnabled(up)

    def open(self):
        if self._is_open():
            return
        port = self.port_getter()
        if not port:
            self.say("No QMX serial port found.")
            return
        if not confirm_open(self.window()):
            return
        self.ctl = TerminalController(port)
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            self.ctl.open()
        except Exception as e:
            self.say(f"Could not open: {e}")
            self.ctl = None
        else:
            self.say(self.ctl.message + ". CAT is paused.")
            self.screen.setFocus()
        finally:
            QApplication.restoreOverrideCursor()
        self._sync_buttons()

    def close_terminal(self, reason=""):
        """Leave the radio's menus and give the port back."""
        if self._is_open():
            self.ctl.close(reason)
            self.say(self.ctl.message)
            self.render()
        self._sync_buttons()

    def back(self):
        if self._is_open() and self.ctl.sess.box_count() > 1:
            self.ctl.send_key(QUIT)              # never at the main menu

    def save(self):
        if not self._is_open():
            return
        path, _filter = QFileDialog.getSaveFileName(
            self.window(), "Save transcript", time.strftime("qmx_terminal_%Y%m%d_%H%M%S.txt"), "Text (*.txt)")
        if path:
            self.ctl.save_transcript(path)
            self.say(f"Saved {path} and {path}.raw")

    # ---- keys and drawing
    def on_key(self, e):
        if not self._is_open():
            return
        mods = e.modifiers()
        ctrl = bool(mods & Qt.KeyboardModifier.ControlModifier)
        if mods & Qt.KeyboardModifier.AltModifier and not ctrl:
            return
        name = KEY_NAMES.get(e.key(), "")
        data = key_to_bytes(name, e.text(), ctrl=ctrl)
        if data:
            ok, why = self.ctl.send_key(data)
            if not ok:
                self.say(why)

    def tick(self):
        if self._is_open():
            if self.ctl.check_idle():
                self.say(self.ctl.message)
                self.render()
                self._sync_buttons()
            elif self.ctl.dirty:
                self.render()

    def render(self):
        self.screen.show_rows(self.ctl.runs() if self.ctl else [])
