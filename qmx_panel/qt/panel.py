"""The Radio tab: the radio's front panel. Frequency, band, mode, power, transmit
state, panadapter and meters, driven by a RadioLink."""
import time

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QKeySequence, QShortcut, QTextCursor
from PySide6.QtWidgets import (QFrame, QGridLayout, QHBoxLayout, QLineEdit, QPlainTextEdit, QVBoxLayout,
                               QWidget)

from .. import colors as c, macros
from ..bands import BANDS, band_ft8, band_of, stepped
from ..engine import RadioAudio
from ..link import KEYER_MODES, MESSAGE_MAX, MIC_GAIN_MAX, MIC_GAIN_MIN, MODES, RIT_MAX, RIT_STEPS
from ..settings import Settings
from .dialogs import FilterWindow, SaveMessageWindow, VfoWindow, ask
from .panadapter import PanadapterView, check
from .style import mono, set_property
from .widgets import ClickLabel, Combo, FreqDisplay, SegmentMeter, button, label, plain

CW_MODES = (3, 7)                        # CW and CWR
SSB_MODES = (1, 2)                       # MD: LSB, USB
BAND_NAMES = tuple(f"{name} m" for name, *_ in BANDS)
MODE_CODES = {name: code for code, name in MODES.items()}
SWAP_MS = 300                            # how long a click on the other VFO waits for a second one
SM_FULL = 80                             # dB: the right end of the S-meter bar
POLL_MS = 150
NOTE_SECONDS = 6


def _step_text(hz):
    return f"{hz // 1000} kHz" if hz >= 1000 else f"{hz} Hz"


def _enable(widget, on):
    if widget.isEnabled() != on:
        widget.setEnabled(on)


def _show(widget, on):
    if widget.isHidden() == on:
        widget.setVisible(on)


def _text(widget, text):
    if widget.text() != text:
        widget.setText(text)


def _color(widget, color):
    style = f"color: {color};"
    if widget.styleSheet() != style:
        widget.setStyleSheet(style)


class OtherLine(QFrame):
    """The line under the large display, with the other VFO."""

    def __init__(self, clicked, opened):
        super().__init__()
        self.setObjectName("otherVfo")
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.clicked, self.opened = clicked, opened

    def mousePressEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton:
            self.clicked()

    def mouseDoubleClickEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton:
            self.opened()


class Head(QWidget):
    """"VFO A  RX TX" beside the large display; a double-click opens its window."""

    def __init__(self, opened):
        super().__init__()
        self.opened = opened

    def mouseDoubleClickEvent(self, _e):
        self.opened()


class PanelView(QWidget):
    def __init__(self, link, power_off=None, listen_device="", settings=None):
        super().__init__()
        self.link = link
        self.settings = settings or Settings(path=None)
        self.power_off = power_off           # called by the Pwr button, after the question
        self.tx_ok = False                   # Allow transmit as a plain value, for other threads
        self.filter_check = None             # (clicked pair, deadline) until the radio shows it
        self.tci = None                      # a TciServer, set by the window
        self.tci_text = ""
        self.vfo_window = self.filter_win = self.save_win = None
        self.note_text, self.note_until = "", 0.0
        self.last_in_band = {}               # band name -> last frequency used there
        self.targets = {}                    # "A"/"B" -> (Hz, deadline): a request the radio has not shown yet
        self.vfo_target = None               # ("A", "B" or "S", deadline), likewise
        self.rit_target = None               # (offset, deadline), likewise
        self.keyer_target = None             # (mode, deadline), likewise
        self.mic_target = None               # (dB, deadline), likewise
        self.clicked_vfo = None              # (the VFO the small line showed, the one before) at the click
        self.rit_step_hz = 100
        self.event_seen = 0                  # the last event from the link that was shown
        self.decode_shown = ""
        self.radio = RadioAudio(link, self.tune, tune_rx=self._rx_to, listen_device=listen_device,
                                spot_on=self.settings["spot"])
        self.swap_timer = QTimer(self)       # the pending switch after a click on the small line
        self.swap_timer.setSingleShot(True)
        self.swap_timer.timeout.connect(lambda: self.choose_vfo(self.clicked_vfo[0]))

        lay = QVBoxLayout(self)
        lay.setContentsMargins(12, 6, 12, 8)
        lay.setSpacing(6)
        self._build_top(lay)
        self._build_panadapter(lay)
        self._build_cw(lay)
        self._build_bottom(lay)
        lay.addStretch(1)

        escape = QShortcut(QKeySequence(Qt.Key.Key_Escape), self)
        escape.activated.connect(self._escape)
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.refresh)
        self.timer.start(POLL_MS)

    # ---- building
    def _build_top(self, lay):
        top = QHBoxLayout()
        lay.addLayout(top)

        side = QVBoxLayout()
        top.addLayout(side)
        self.band_box = Combo(BAND_NAMES)
        self.mode_box = Combo(MODES.values())
        for box in (self.band_box, self.mode_box):
            box.setFont(mono(16, True))
            box.setMinimumWidth(110)
            side.addWidget(box)
        side.addStretch(1)
        self.band_box.textActivated.connect(lambda t: self.jump(t.split()[0]))
        self.mode_box.textActivated.connect(self._mode_chosen)
        top.addSpacing(10)

        middle = QGridLayout()
        middle.setVerticalSpacing(4)
        top.addLayout(middle)
        head = Head(lambda: self.open_vfo(self.rx_vfo()))
        h = QVBoxLayout(head)
        h.setContentsMargins(0, 0, 0, 0)
        self.vfo_name = label("VFO A", font=mono(11, True))
        self.vfo_use = label("", font=mono(11), muted=True)
        h.addStretch(1)  # space above
            for w in (self.vfo_name, self.vfo_use):
            w.setAlignment(Qt.AlignmentFlag.AlignRight)
            h.addWidget(w)
        h.addStretch(1)  # space below
        head.setFixedWidth(64)
        middle.addWidget(head, 0, 0)
        self.big_disp = FreqDisplay(lambda place, d: self.digit_tune(self.rx_vfo(), place, d), mono(48, True),
                                    on_open=lambda: self.open_vfo(self.rx_vfo()))
        middle.addWidget(self.big_disp, 0, 1, Qt.AlignmentFlag.AlignLeft)

        self.other_line = OtherLine(self._other_clicked, self._other_opened)
        o = QHBoxLayout(self.other_line)
        o.setContentsMargins(4, 1, 4, 1)
        self.other_name = label("B", font=mono(11, True), color=c.MUTED)
        self.other_name.setFixedWidth(52)
        self.other_name.setAlignment(Qt.AlignmentFlag.AlignCenter)
        o.addWidget(self.other_name)
        self.other_disp = FreqDisplay(lambda place, d: self.digit_tune(self.other_vfo(), place, d), mono(18, True),
                                      on_open=self._other_opened, on_click=self._other_clicked)
        o.addWidget(self.other_disp)
        o.addStretch(1)
        middle.addWidget(self.other_line, 1, 0, 1, 2)

        rit = QHBoxLayout()
        middle.addLayout(rit, 2, 0, 1, 2)
        rit.addStretch(1)
        rit.addWidget(label("RIT", muted=True))
        minus = button("-", lambda: self.rit_step(-1), width=44)
        rit.addWidget(minus)
        self.rit_lbl = ClickLabel("-")
        self.rit_lbl.setFont(mono(18, True))
        self.rit_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.rit_lbl.setCursor(Qt.CursorShape.PointingHandCursor)
        self.rit_lbl.setFixedWidth(136)
        self.rit_lbl.clicked.connect(self.rit_clear)
        self.rit_lbl.turned.connect(self.rit_step)
        rit.addWidget(self.rit_lbl)
        plus = button("+", lambda: self.rit_step(1), width=44)
        rit.addWidget(plus)
        self.rit_step_box = Combo([_step_text(h) for h in RIT_STEPS.values()])
        self.rit_step_box.show_text("100 Hz")
        self.rit_step_box.textActivated.connect(self._rit_step_chosen)
        rit.addWidget(self.rit_step_box)
        rit.addStretch(1)
        self.rit_buttons = (minus, plus, self.rit_step_box)

        top.addSpacing(10)
        keys = QGridLayout()
        keys.setSpacing(4)
        self.vfo_btns = {}
        for col, (key, text) in enumerate((("A", "VFO A"), ("B", "VFO B"), ("S", "Split"))):
            b = button(text, lambda v=key: self.choose_vfo(v), width=80)
            keys.addWidget(b, 0, col)
            self.vfo_btns[key] = b
        for col, (text, action) in enumerate((("A \u2192 B", lambda: self.link.copy_vfo("A")),
                                              ("B \u2192 A", lambda: self.link.copy_vfo("B")),
                                              ("Swap", self.link.swap_vfos))):
            keys.addWidget(button(text, action, width=80), 1, col)
        keys.setRowStretch(2, 1)
        top.addLayout(keys)
        top.addStretch(1)

        power = QVBoxLayout()
        top.addLayout(power)
        self.pwr_btn = button("\u25cf Pwr", self.ask_power_off, width=96)
        self.pwr_btn.setFont(mono(14, True))
        power.addWidget(self.pwr_btn)
        self.state_lbl = label("", font=mono(18, True))
        self.tx_lbl = label("", font=mono(13), color=c.TX_RED)       # power and SWR while transmitting
        for w in (self.state_lbl, self.tx_lbl):
            w.setAlignment(Qt.AlignmentFlag.AlignHCenter)
            power.addWidget(w)
        power.addStretch(1)

    def _build_panadapter(self, lay):
        self.panadapter = PanadapterView(self.radio, spot_changed=lambda on: self.settings.set("spot", on))
        lay.addWidget(self.panadapter)
        row = QHBoxLayout()                  # S-meter and filter, right above the spectrum
        self.panadapter.above.addLayout(row)
        row.addWidget(label("S-meter"))
        self.sm_bar = SegmentMeter(SM_FULL)
        row.addWidget(self.sm_bar)
        self.sm_lbl = label("-", font=mono(13))
        row.addWidget(self.sm_lbl)
        row.addStretch(1)
        self.filter_btn = button("CW filter...", self.open_filter_popup)
        row.addWidget(self.filter_btn)
        row.addSpacing(12)
        row.addWidget(label("Filter", muted=True))
        self.filter_lbl = label("-", font=mono(13))
        row.addWidget(self.filter_lbl)

    def _build_cw(self, lay):
        """The radio's CW decoder, then CW text and macros: shown in CW and CWR."""
        self.decode_box = QWidget()
        d = QHBoxLayout(self.decode_box)
        d.setContentsMargins(0, 0, 0, 0)
        d.addWidget(label("CW decode", muted=True), 0, Qt.AlignmentFlag.AlignTop)
        self.decode_txt = QPlainTextEdit()
        self.decode_txt.setReadOnly(True)
        self.decode_txt.setFocusPolicy(Qt.FocusPolicy.ClickFocus)
        self.decode_txt.setFont(mono(12))
        metrics = self.decode_txt.fontMetrics()
        self.decode_txt.setFixedHeight(3 * metrics.lineSpacing() + 12)
        d.addWidget(self.decode_txt, 1)
        d.addWidget(button("Clear", self._decode_clear, width=72), 0, Qt.AlignmentFlag.AlignTop)
        lay.addWidget(self.decode_box)

        self.send_box = QWidget()
        s = QVBoxLayout(self.send_box)
        s.setContentsMargins(0, 0, 0, 0)
        s.setSpacing(4)
        line = QHBoxLayout()
        s.addLayout(line)
        line.addWidget(label("CW send", muted=True))
        self.message_box = Combo(opening=self.link.read_memories)
        self.message_box.setFixedWidth(220)
        self.message_box.setMaxVisibleItems(12)
        self.message_box.activated.connect(self._message_chosen)
        line.addWidget(self.message_box)
        self.entry = QLineEdit()
        self.entry.setFont(mono(12))
        self.entry.returnPressed.connect(lambda: self.send_cw(self.entry.text()))
        line.addWidget(self.entry, 1)
        send = button("Send", lambda: self.send_cw(self.entry.text()), width=72)
        line.addWidget(send)
        line.addWidget(button("Stop", self.link.stop_cw, width=72))
        self.save_msg_btn = button("Save to radio...", self.open_save_message)
        line.addWidget(self.save_msg_btn)
        keys = QHBoxLayout()
        keys.setSpacing(4)
        s.addLayout(keys)
        self.macro_btns = []
        for i in range(macros.MACRO_COUNT):
            b = button("", lambda n=i: self.send_macro(n))
            keys.addWidget(b, 1)
            self.macro_btns.append(b)
        self.send_btns = [send] + self.macro_btns
        lay.addWidget(self.send_box)
        self.decode_box.hide()
        self.send_box.hide()

    def _build_bottom(self, lay):
        """Keyer on the left (mic gain in its place in USB and LSB), transmit on the right."""
        row = QHBoxLayout()
        lay.addLayout(row)

        def stepper(title, step, turned=False):
            box = QWidget()
            h = QHBoxLayout(box)
            h.setContentsMargins(0, 0, 0, 0)
            h.addWidget(label(title))
            minus = button("-", lambda: step(-1), width=44)
            h.addWidget(minus)
            value = ClickLabel("-")
            value.setFont(mono(13))
            value.setAlignment(Qt.AlignmentFlag.AlignCenter)
            value.setFixedWidth(90)
            if turned:
                value.turned.connect(step)
            h.addWidget(value)
            plus = button("+", lambda: step(1), width=44)
            h.addWidget(plus)
            return box, h, value, (minus, plus)

        self.cw_box, h, self.wpm_lbl, _ = stepper("Keyer speed", self.wpm_step)
        h.addSpacing(18)
        h.addWidget(label("Keyer", muted=True))
        self.keyer_box = Combo(KEYER_MODES)
        self.keyer_box.textActivated.connect(self._keyer_chosen)
        h.addWidget(self.keyer_box)
        row.addWidget(self.cw_box)
        self.mic_box, _h, self.mic_lbl, self.mic_buttons = stepper("Mic gain", self.mic_step, turned=True)
        row.addWidget(self.mic_box)
        self.mic_box.hide()
        row.addStretch(1)
        self.allow_box = check("Allow transmit", False, self._allow_changed)
        row.addWidget(self.allow_box)
        self.ptt_btn = button("TX", self.toggle_tx, width=96)
        self.ptt_btn.setEnabled(False)
        row.addWidget(self.ptt_btn)

        self.msg_lbl = label("", muted=True)
        lay.addWidget(self.msg_lbl)
        self.tci_lbl = label("", muted=True)
        lay.addWidget(self.tci_lbl)

    # ---- actions
    def note(self, text):
        self.note_text = text
        self.msg_lbl.setText(text)
        self.note_until = time.monotonic() + NOTE_SECONDS

    def ask_power_off(self):
        if self.power_off is None or not self.link.status().connected:
            self.note("the radio is not connected: there is nothing to turn off")
            return
        if ask(self.window(), "Pwr", "Turn the radio off and close the panel?"):
            self.power_off()

    # ---- VFOs
    def vfo_now(self):
        """"A", "B" or "S" as the panel shows it: a request not yet confirmed counts."""
        if self.vfo_target and time.monotonic() < self.vfo_target[1]:
            return self.vfo_target[0]
        self.vfo_target = None
        return self.link.status().vfo or "A"

    def rx_vfo(self):
        return "B" if self.vfo_now() == "B" else "A"

    def other_vfo(self):
        return "A" if self.rx_vfo() == "B" else "B"

    def _other_clicked(self):
        """A click on the small line receives on that VFO. It waits a moment, so
        that a double-click opens the window without switching. In split it does
        nothing: that line is the transmit frequency."""
        if self.swap_timer.isActive():
            return
        self.clicked_vfo = (self.other_vfo(), self.vfo_now(), time.monotonic())
        if self.vfo_now() != "S":
            self.swap_timer.start(SWAP_MS)

    def _other_opened(self):
        """A double-click: the window for the VFO the line showed at the first click."""
        vfo, before, when = self.clicked_vfo or (self.other_vfo(), self.vfo_now(), 0.0)
        if self.swap_timer.isActive():
            self.swap_timer.stop()
        elif time.monotonic() - when < 1.0 and self.vfo_now() != before:
            self.choose_vfo(before)          # a slow double-click had switched already
        self.open_vfo(vfo)

    def shown(self, vfo):
        """A VFO's frequency as the panel shows it, or None."""
        if vfo in self.targets and time.monotonic() < self.targets[vfo][1]:
            return self.targets[vfo][0]
        self.targets.pop(vfo, None)
        st = self.link.status()
        return st.vfo_a if vfo == "A" else st.vfo_b

    def choose_vfo(self, vfo):
        self.link.set_vfo(vfo)
        self.vfo_target = (vfo, time.monotonic() + 1.5)

    def open_vfo(self, vfo):
        """Go to and the presets, for this VFO."""
        if self.vfo_window is not None:
            self.vfo_window.close()
        self.vfo_window = VfoWindow(self, vfo)

    def tune(self, hz, vfo=None):
        """Tune a VFO, by default the one being received on. Returns why not, or None."""
        vfo = vfo or self.rx_vfo()
        try:
            self.link.set_vfo_frequency(vfo, hz)
        except ValueError as e:
            self.note(str(e))
            return str(e)
        self.targets[vfo] = (hz, time.monotonic() + 1.5)
        (self.big_disp if vfo == self.rx_vfo() else self.other_disp).set(hz)

    def digit_tune(self, vfo, place, direction):
        """A digit of a VFO's display was turned: tune by that digit's place value."""
        base = self.shown(vfo)
        if base is not None:
            self.tune(stepped(base, place, direction), vfo)

    def jump(self, band):
        self.tune(self.last_in_band.get(band) or band_ft8(band))

    def _mode_chosen(self, name):
        code = MODE_CODES.get(name)
        if code is not None:
            self.link.set_mode(code)

    # ---- RIT
    def _rit_now(self):
        """(offset, on) as the panel shows them: a request not yet confirmed counts.
        RIT is on only with an offset other than zero."""
        st = self.link.status()
        if self.rit_target and time.monotonic() < self.rit_target[1]:
            return self.rit_target[0], self.rit_target[0] != 0
        self.rit_target = None
        offset = st.rit_hz or 0
        return offset, bool(st.rit_on) and offset != 0

    def _set_rit(self, hz):
        try:
            if hz:
                self.link.set_rit(hz)
            else:
                self.link.clear_rit()
        except ValueError as e:
            self.note(str(e))
            return
        self.rit_target = (hz, time.monotonic() + 1.5)

    def rit_clear(self):
        """A click on the RIT value: zero, which is RIT off."""
        if self.vfo_now() != "S":
            self._set_rit(0)

    def _rx_to(self, rx_hz):
        """Listen at this frequency: the RIT offset from the VFO (the VFO stays where it is)."""
        base = self.shown(self.rx_vfo())
        if base is None:
            return
        offset = rx_hz - base
        if abs(offset) > RIT_MAX:
            self.note(f"RIT reaches {RIT_MAX} Hz either way: tune the VFO instead")
            return
        self._set_rit(offset)

    def rit_step(self, direction):
        if self.vfo_now() == "S":
            return                               # the radio ignores RIT in split
        offset, _on = self._rit_now()
        self._set_rit(max(-RIT_MAX, min(RIT_MAX, offset + direction * self.rit_step_hz)))

    def _rit_step_chosen(self, text):
        self.rit_step_hz = next((h for h in RIT_STEPS.values() if _step_text(h) == text), 100)
        try:
            self.link.set_rit_step(self.rit_step_hz)
        except ValueError as e:
            self.note(str(e))

    # ---- CW filter
    def open_filter_popup(self):
        if self.filter_win is not None:
            self.filter_win.raise_()
            return
        self.filter_win = FilterWindow(self, self.filter_btn)

    def pick_filter(self, passband, center):
        try:
            self.link.set_cw_filter(passband, center)
        except ValueError as e:
            self.note(str(e))
            return
        self.filter_check = ((passband, center), time.monotonic() + 3.0)

    def _check_filter(self, st):
        """Say so if the radio did not end up on the filter that was clicked."""
        if not self.filter_check:
            return
        wanted, deadline = self.filter_check
        shown = (st.cw_passband, st.cw_center)
        if shown == wanted:
            self.filter_check = None
        elif time.monotonic() >= deadline and None not in shown:
            self.filter_check = None
            self.note(f"the radio shows {shown[0]} Hz centered on {shown[1]} Hz, not {wanted[0]} Hz on {wanted[1]} Hz")

    # ---- CW
    def send_cw(self, text):
        """Send text as CW, if Allow transmit is ticked."""
        if not self.tx_ok:
            self.note("tick Allow transmit to send CW")
            return
        if self.link.status().mode not in CW_MODES:
            self.note("CW text is sent in CW or CWR mode")
            return
        try:
            self.link.send_cw(text)
        except ValueError as e:
            self.note(str(e))

    def send_macro(self, i):
        try:
            text = macros.expand(self.settings["macros"][i][1], self.settings["fields"])
        except ValueError as e:
            self.note(str(e))
            return
        self.send_cw(text)

    def _show_send(self):
        for b, (name, _sent) in zip(self.macro_btns, self.settings["macros"]):
            _text(b, plain(name))
        for b in self.send_btns:
            _enable(b, self.tx_ok)

    def _escape(self):
        """Escape on the Radio tab is the CW Stop button."""
        if self.isVisible():
            self.link.stop_cw()

    # ---- the radio's presets and messages
    @staticmethod
    def _message_text(n, text):
        return f"{n:2d}  " + ("..." if text is None else text or "(empty)")

    def _show_memories(self, st):
        values = [self._message_text(n, v) for n, v in enumerate(st.messages, 1)]
        box = self.message_box
        if [box.itemText(i) for i in range(box.count())] != values:
            chosen = box.currentIndex()
            if box.count() == len(values):
                for i, v in enumerate(values):
                    box.setItemText(i, v)
            else:
                box.clear()
                box.addItems(values)
            box.setCurrentIndex(chosen)
        if self.vfo_window is not None:
            self.vfo_window.show_memories(st)
        number, note = st.event
        if number != self.event_seen:
            self.event_seen = number
            if note:
                self.note(note)
                if self.vfo_window is not None:
                    self.vfo_window.say(note)

    def _message_chosen(self, n):
        """Put the chosen message in the text box, ready to send."""
        text = self.link.status().messages[n] if n >= 0 else None
        if text:
            self.entry.setText(text)

    def open_save_message(self):
        try:
            text = macros.cw_text(self.entry.text())
        except ValueError as e:
            self.note(str(e))
            return
        if not 1 <= len(text) <= MESSAGE_MAX:
            self.note(f"type a message of 1 to {MESSAGE_MAX} characters first ({len(text)} now)")
            return
        if self.save_win is not None:
            self.save_win.close()
        rows = [self._message_text(n, held) for n, held in enumerate(self.link.status().messages, 1)]
        self.save_win = SaveMessageWindow(self, text, rows, self.save_msg_btn)

    def save_message(self, n, text):
        old = self.link.status().messages[n - 1]
        if old and old != text and not ask(self.save_win, "Save message", f"Replace message {n}, \"{old}\"?"):
            return
        try:
            self.link.save_message(n, text)
        except ValueError as e:
            self.note(str(e))
        if self.save_win is not None:
            self.save_win.close()

    # ---- CW decode
    def _decode_clear(self):
        self.link.clear_decoded()
        self._show_decoded("")

    def _show_decoded(self, text):
        """Add what is new and drop what the link no longer keeps. The view follows
        the newest text unless the operator has scrolled back."""
        shown = self.decode_shown
        if text == shown:
            return
        self.decode_shown = text
        dropped = next(k for k in range(len(shown) + 1) if text.startswith(shown[k:]))
        bar = self.decode_txt.verticalScrollBar()
        following, at = bar.value() >= bar.maximum(), bar.value()
        cursor = QTextCursor(self.decode_txt.document())
        if dropped:
            lines = bar.maximum()
            cursor.movePosition(QTextCursor.MoveOperation.NextCharacter, QTextCursor.MoveMode.KeepAnchor, dropped)
            cursor.removeSelectedText()
            at = max(0, at - (lines - bar.maximum()))
        cursor.movePosition(QTextCursor.MoveOperation.End)
        cursor.insertText(text[len(shown) - dropped:])
        bar.setValue(bar.maximum() if following else at)

    # ---- keyer and mic gain
    def _keyer_chosen(self, mode):
        try:
            self.link.set_keyer_mode(mode)
        except ValueError as e:
            self.note(str(e))
            return
        self.keyer_target = (mode, time.monotonic() + 3.0)

    def _show_keyer(self, st):
        """The radio's keyer mode, except for 3 s after a choice, until the radio shows it."""
        if self.keyer_target is not None:
            mode, deadline = self.keyer_target
            if st.keyer_mode == mode:
                self.keyer_target = None
            elif time.monotonic() < deadline:
                return
            else:
                self.keyer_target = None
                if st.keyer_mode is not None:
                    self.note(f"the radio shows keyer mode {st.keyer_mode}, not {mode}")
        self.keyer_box.show_text(st.keyer_mode or "")

    def wpm_step(self, delta):
        wpm = self.link.status().wpm
        if wpm is None:
            return
        try:
            self.link.set_wpm(wpm + delta)
        except ValueError as e:
            self.note(str(e))

    def _mic_now(self):
        """The radio's mic gain, or the one just asked for until the radio shows it."""
        gain = self.link.status().mic_gain
        if self.mic_target is not None:
            value, deadline = self.mic_target
            if gain != value and time.monotonic() < deadline:
                return value
            self.mic_target = None
        return gain

    def mic_step(self, delta):
        gain = self._mic_now()
        if gain is None or self.link.status().tx:
            return
        value = max(MIC_GAIN_MIN, min(MIC_GAIN_MAX, gain + delta))
        if value == gain:
            return
        try:
            self.link.set_mic_gain(value)
        except ValueError as e:
            self.note(str(e))
            return
        self.mic_target = (value, time.monotonic() + 3.0)

    # ---- transmit
    def set_allow_tx(self, on):
        self.allow_box.setChecked(on)
        self._allow_changed(on)

    def _allow_changed(self, on):
        self.tx_ok = bool(on)
        self.ptt_btn.setEnabled(self.tx_ok)
        if not on and self.link.running:
            self.link.stop_cw()

    def toggle_tx(self):
        if self.tx_ok:
            self.link.set_tx(not bool(self.link.status().tx))

    # ---- display
    def _show_vfos(self, st):
        """The VFO received on, large; the other on the line under it, which in
        split is the transmit frequency."""
        if self.vfo_target and st.vfo == self.vfo_target[0]:
            self.vfo_target = None
        mode = self.vfo_now()
        rx, other = self.rx_vfo(), self.other_vfo()
        split = mode == "S"
        for name, read in (("A", st.vfo_a), ("B", st.vfo_b)):
            if name in self.targets and self.targets[name][0] == read:
                del self.targets[name]
        self.big_disp.set(self.shown(rx))
        self.other_disp.set(self.shown(other))
        _text(self.vfo_name, f"VFO {rx}")
        _text(self.vfo_use, "RX" if split else "RX TX")
        _text(self.other_name, f"TX {other}" if split else other)
        _color(self.other_name, c.AMBER if split else c.MUTED)
        self.other_disp.set_color(c.AMBER if split else c.MUTED)
        set_property(self.other_line, "split", split)
        hint = (("transmit frequency: wheel to adjust" if split else "click: switch to this VFO")
                + "\ndouble-click: go to, presets")
        if self.other_disp.toolTip() != hint:
            self.other_disp.setToolTip(hint)
        for key, b in self.vfo_btns.items():
            set_property(b, "on", st.vfo is not None and key == mode)

    def _show_rit(self, st):
        offset, on = self._rit_now()
        split = self.vfo_now() == "S"
        for w in self.rit_buttons:
            _enable(w, not split)
        _text(self.rit_lbl, "-" if st.rit_hz is None else f"{offset:+d} Hz")
        style = f"background: {c.INSET}; color: {c.RIT_GREEN if on and not split else c.DIM};"
        if self.rit_lbl.styleSheet() != style:
            self.rit_lbl.setStyleSheet(style)
        if st.rit_step is not None and st.rit_step != self.rit_step_hz:
            self.rit_step_hz = st.rit_step
            self.rit_step_box.show_text(_step_text(st.rit_step))

    def refresh(self):
        st = self.link.status()
        cw = st.mode in CW_MODES
        band = band_of(st.freq) if st.freq else None
        if st.freq is not None and band:
            self.last_in_band[band] = st.freq
        self._show_vfos(st)
        self._show_memories(st)
        self._show_rit(st)
        self.band_box.show_text(f"{band} m" if band else "")
        self.mode_box.show_text(MODES.get(st.mode, ""))
        _show(self.cw_box, cw)
        _show(self.filter_btn, cw)
        _show(self.mic_box, st.mode in SSB_MODES)
        if self.filter_win is not None:
            self.filter_win.map.set_current(st.cw_passband, st.cw_center)
        self._check_filter(st)
        if cw:
            _text(self.filter_lbl, "-" if not (st.cw_passband and st.cw_center)
                  else f"{st.cw_passband} Hz centered on {st.cw_center} Hz")
        else:
            _text(self.filter_lbl, "-" if st.width_hz is None else f"{st.width_hz} Hz wide (the radio's own)")
        _text(self.wpm_lbl, "- WPM" if st.wpm is None else f"{st.wpm} WPM")
        self._show_keyer(st)
        gain = self._mic_now()
        _text(self.mic_lbl, "- dB" if gain is None else f"{gain} dB")
        for b in self.mic_buttons:
            _enable(b, gain is not None and not st.tx)
        _show(self.decode_box, cw)
        _show(self.send_box, cw)
        if cw:
            self._show_decoded(st.decoded)
            self._show_send()
        _color(self.pwr_btn, c.RIT_GREEN if st.connected else c.DIM)
        _text(self.state_lbl, "TX" if st.tx else "RX" if st.tx is not None else "")
        _color(self.state_lbl, c.TX_RED if st.tx else c.RIT_GREEN)
        _text(self.ptt_btn, "Unkey" if st.tx else "TX")
        self.sm_bar.set(st.sm)
        _text(self.sm_lbl, "-" if st.sm is None else f"{st.sm} dB")
        if st.tx:
            p = "-" if st.power_w is None else f"{st.power_w:.1f} W"
            r = "-" if st.swr is None else f"{st.swr:.2f}"
            _text(self.tx_lbl, f"{p}\nSWR {r}")
        else:
            _text(self.tx_lbl, "")
        _text(self.tci_lbl, self.tci.describe() if self.tci else self.tci_text)
        _text(self.msg_lbl, self.note_text if time.monotonic() < self.note_until else st.message)
