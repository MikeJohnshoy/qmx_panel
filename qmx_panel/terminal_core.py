"""The terminal tab's logic, with no screen code: open/close the QMX terminal, forward
keys (with the transmit guard), keep the screen, idle watchdog, transcripts."""
import threading
import time

import serial

from . import tx_guard
from .radio import Cat, RadioState
from .term import (BKSP, DOWN, ENTER, ESC, LEFT, QUIT, RIGHT, UP, TermError,
                   TermSession)

IDLE_SECONDS = 120          # same safety net as the Tab5 firmware

_SPECIAL = {"Up": UP, "Down": DOWN, "Left": LEFT, "Right": RIGHT,
            "Return": ENTER, "KP_Enter": ENTER, "BackSpace": BKSP, "Escape": ESC}


def key_to_bytes(keysym, char, ctrl=False):
    """A key press (its name and character) -> bytes for the radio, or None. Backspace is 0x7F (the
    radio ignores 0x08). Only Ctrl-Q is passed as a control key."""
    if keysym in _SPECIAL:
        return _SPECIAL[keysym]
    if ctrl:
        return QUIT if keysym.lower() == "q" else None
    if char and len(char) == 1 and 32 <= ord(char) < 127:
        return char.encode("ascii")
    return None


class TerminalController:
    def __init__(self, port, factory=serial.Serial, idle_seconds=IDLE_SECONDS,
                 term_kw=None):
        self.port, self.factory = port, factory
        self.idle_seconds = idle_seconds
        self.term_kw = term_kw or {}
        self.cat = self.sess = self.state = None
        self.is_open = False
        self.last_key = time.monotonic()
        self.message = ""
        self._stop = threading.Event()
        self._thread = None
        self.dirty = False

    # ---- open / close
    def open(self):
        if self.is_open:
            return
        cat = Cat.open(self.port, self.factory)
        try:
            sess = TermSession(cat.ser, **self.term_kw)
            live = sess.probe()                 # before any CAT query: see term.py
            if live:
                self.state = RadioState(None, None, None)
            else:
                if not cat.alive():
                    raise TermError(f"{self.port} does not answer CAT or show a menu; "
                                    "is another program using the port?")
                self.state = cat.save_state()
            how = sess.enter(live)
        except Exception:
            cat.close()
            raise
        self.cat, self.sess, self.is_open = cat, sess, True
        self.last_key = time.monotonic()
        self.message = "Terminal open" + (" (radio was already in its menus)" if how == "resumed" else "")
        self._stop.clear()
        self._thread = threading.Thread(target=self._reader, daemon=True)
        self._thread.start()
        self.dirty = True

    def _reader(self):
        while not self._stop.is_set():
            try:
                if self.sess.poll():
                    self.dirty = True
                else:
                    time.sleep(0.01)
            except Exception:
                self._stop.set()

    def close(self, reason=""):
        """Leave terminal mode, restore the radio, release the port. Returns
        True if the radio is back on CAT."""
        if not self.is_open:
            return True
        self._stop.set()
        if self._thread:
            self._thread.join(timeout=2)
        ok = False
        try:
            ok = self.sess.leave()
        finally:
            try:
                if ok:
                    self.cat.restore_state(self.state)
            finally:
                self.cat.close()
                self.is_open = False
                self.dirty = True
        self.message = (reason + " " if reason else "") + (
            "Terminal closed; CAT answers and the radio's frequency, mode and I/Q are restored."
            if ok else
            "WARNING: the radio may still be in its menus and not answering CAT. "
            "Press its power knob to restart it, or unplug and replug USB.")
        return ok

    def check_idle(self):
        """Call about once a second. Closes after IDLE_SECONDS without a key."""
        if self.is_open and time.monotonic() - self.last_key > self.idle_seconds:
            self.close("Closed after 2 minutes without a keystroke.")
            return True
        return False

    # ---- keys
    def send_key(self, data):
        """Returns (sent, refusal_reason)."""
        if not self.is_open:
            return False, "terminal is not open"
        self.last_key = time.monotonic()
        sess = self.sess
        if data == ENTER:
            sel = sess.selected()
            why = tx_guard.row_transmits(sel[1] if sel else "")
            if why:
                return False, f"Refused: Enter on '{sel[1]}' can transmit ({why}). Use the radio's own front panel, with a dummy load."
        elif len(data) == 1:
            why = tx_guard.key_transmits(data.decode("ascii", "ignore"), "\n".join(sess.lines()))
            if why:
                return False, f"Refused: {why}."
        sess.write(data)
        return True, ""

    # ---- screen
    def runs(self):
        """24 rows of (text, fg, bg, bold, reverse) runs."""
        if not self.sess:
            return []
        sess = self.sess
        out = []
        with sess.lock:
            for y in range(sess.rows):
                line, row = sess.screen.buffer[y], []
                for x in range(sess.cols):
                    ch = line[x]
                    key = (ch.fg, ch.bg, ch.bold, ch.reverse)
                    if row and row[-1][1:] == key:
                        row[-1] = (row[-1][0] + ch.data,) + key
                    else:
                        row.append((ch.data,) + key)
                out.append(row)
        self.dirty = False
        return out

    def save_transcript(self, path):
        if not self.sess:
            raise TermError("terminal not open")
        with open(path, "w", encoding="utf-8") as f:
            f.write("\n".join(self.sess.lines()) + "\n")
        with open(str(path) + ".raw", "wb") as f:
            f.write(bytes(self.sess.raw))
