"""The QMX terminal applications screen (80x24) over a serial port.

Facts below were measured on real radios by the Tab5 panadapter author
(SteffenLav/qmx-panadapter, main/qmx_term.c) and are used here, not guessed:
  * menus are drawn as nested boxes; a box title is reverse video inside a
    border row ('+---Main menu---+'); the SELECTED item is a reverse-video row
    that is not a border row
  * one Ctrl-Q leaves ONE level; what Ctrl-Q does at the main menu is unknown,
    so it is never sent there
  * a CR while the radio is still in its menus is an Enter on the selected
    item, so open() probes first and sends no CR to a live menu
  * the radio repaints in two stages: wait for ~300 ms of silence
  * Backspace is 0x7F (0x08 does nothing)
  * a row with a value is edited where it stands: with it selected, Right and
    Left step the value (a list cycles, a number moves by the row's own step)
    and the radio redraws only that value, not the screen; Ctrl-Q leaves the
    list
  * the radio remembers the selection, so after a clean exit the next open
    starts on "Exit terminal"; one Down steps off it
Never type printable characters from automation: that edits values.
"""
import re
import threading
import time
from dataclasses import dataclass
from typing import Optional

import pyte

UP, DOWN, RIGHT, LEFT = b"\x1b[A", b"\x1b[B", b"\x1b[C", b"\x1b[D"
ENTER, QUIT, BKSP, ESC = b"\r", b"\x11", b"\x7f", b"\x1b"
FW_RE = re.compile(r"(?<!\d)(\d_\d\d_\d{3}[a-z]?)\b")


def clean_row(text):
    """Row text without box-drawing leftovers (outer boxes show through)."""
    return re.sub(r"^[+\-| ]+|[+\-| ]+$", "", text)


class TermError(Exception):
    pass


def split_item(text):
    """'Keyer mode      Ultimatic' -> ('Keyer mode', 'Ultimatic'); a row with
    no value gives (name, None)."""
    parts = re.split(r"\s{2,}", text.strip(), maxsplit=1)
    return parts[0], (parts[1].strip() if len(parts) > 1 else None)


@dataclass
class Level:
    """The innermost open box: its title, the rows visible in it as
    (name, value), and the index of the selected row (None if not seen).
    complete is False when the box has no bottom border on screen."""
    title: str
    rows: list
    sel: Optional[int]
    complete: bool
    editable: bool = False      # the selected row is a value (the radio shows its cursor)

    def selected(self):
        return self.rows[self.sel] if self.sel is not None else None


class TermSession:
    def __init__(self, ser, rows=24, cols=80, quiet=0.3, wait=1.5):
        self.ser, self.rows, self.cols = ser, rows, cols
        self.quiet, self.wait = quiet, wait
        self.screen = pyte.Screen(cols, rows)
        self.stream = pyte.ByteStream(self.screen)
        self.lock = threading.RLock()
        self.log = []                  # (key, screen lines) for captures
        self.raw = bytearray()         # every byte received
        self.active = False
        self.drawn = False             # a menu has been seen this session
        self.last_rx = 0.0

    # ---- reading
    def _feed(self, data):
        with self.lock:
            self.raw += data
            self.stream.feed(data)
            self.last_rx = time.monotonic()

    def poll(self):
        """Read what is waiting, once. For a background reader thread."""
        data = self.ser.read(4096)
        if data:
            self._feed(data)
        return bool(data)

    def pump(self, quiet=None):
        """Read until the radio has been quiet for self.quiet (or self.wait)."""
        quiet = self.quiet if quiet is None else quiet
        end = time.monotonic() + self.wait
        last = time.monotonic()
        while True:
            now = time.monotonic()
            if self.poll():
                last = now
            elif now - last >= quiet:
                break
            if now >= end:
                break
        if not self.blank():
            self.drawn = True

    def write(self, data):
        self.ser.write(data)
        self.ser.flush()

    def key(self, k, quiet=None):
        self.write(k)
        self.pump(quiet)
        self.log.append((k, self.lines()))

    # ---- screen
    def lines(self):
        with self.lock:
            return [l.rstrip() for l in self.screen.display]

    def blank(self):
        return not any(self.lines())

    def _rev_row(self, y):
        line = self.screen.buffer[y]
        return any(line[x].reverse and line[x].data.strip() for x in range(self.cols))

    def _title_rows(self):
        """Rows holding a box title: reverse text right after '+---'. A
        selected value next to a border fragment of a box underneath is not
        a title."""
        rows = []
        for y in range(self.rows):
            xs = [x for x in range(self.cols)
                  if self.screen.buffer[y][x].reverse
                  and self.screen.buffer[y][x].data.strip()]
            if not xs:
                continue
            line = self.screen.display[y]
            if line[max(0, xs[0] - 4):xs[0]] == "+---":
                rows.append(y)
        return rows

    def box_count(self):
        """Open boxes: reverse-video titles in border rows."""
        with self.lock:
            return len(self._title_rows())

    def selected(self):
        """(row, text) of the selected menu item, or None. A row with a value
        shows the selection on the value."""
        with self.lock:
            titles = set(self._title_rows())
            ls = self.lines()
            for y in range(self.rows):
                if y not in titles and self._rev_row(y):
                    return y, clean_row(ls[y])
        return None

    highlighted = selected

    def level(self):
        """The innermost box on screen, read from its own columns so the
        borders of the boxes around it are not mistaken for text. None if no
        box is drawn."""
        with self.lock:
            titles = self._title_rows()
            if not titles:
                return None
            top, buf = titles[-1], self.screen.buffer
            xs = [x for x in range(self.cols)
                  if buf[top][x].reverse and buf[top][x].data.strip()]
            left = self.screen.display[top].rfind("+", 0, xs[0])
            if left < 0:
                return None
            title = self.screen.display[top][xs[0]:xs[-1] + 1].strip()
            # The right edge comes from the bottom border: a title as wide as
            # the box overwrites the top right corner.
            bottom, right = None, None
            for y in range(top + 1, self.rows):
                m = re.match(r"\+-+\+", self.screen.display[y][left:])
                if m:
                    bottom, right = y, left + m.end() - 1
                    break
            if right is None:
                right = self.screen.display[top].find("+", xs[-1])
            if right < 0:
                right = min(self.cols - 1, xs[-1] + 4)
            rows, ys, sel, complete = [], [], None, False
            for y in range(top + 1, self.rows):
                line = self.screen.display[y]
                if y == bottom:
                    complete = True
                    break
                inner = line[left + 1:right]
                if not inner.strip():
                    continue
                if any(buf[y][x].reverse and buf[y][x].data.strip()
                       for x in range(left + 1, right)):
                    sel = len(rows)
                rows.append(split_item(inner))
                ys.append(y)
            cursor = self.screen.cursor
            editable = not cursor.hidden
            if sel is None and editable and cursor.y in ys:
                sel = ys.index(cursor.y)         # selected value is empty: only the cursor marks it
            return Level(title, rows, sel, complete, editable and sel is not None)

    def find_row(self, text):
        text = text.lower()
        with self.lock:
            for y, l in enumerate(self.lines()):
                if text in l.lower():
                    return y
        return -1

    def snapshot(self):
        s = self.selected()
        return (tuple(self.lines()), s[0] if s else None)

    def at_main_menu(self):
        return self.find_row("Exit terminal") >= 0 and self.box_count() == 1

    def firmware(self):
        m = FW_RE.search("\n".join(self.lines()))
        return m.group(1) if m else None

    # ---- opening and closing
    def probe(self):
        """Is the radio already in its menus? Sends Ctrl-Q, then Up if that drew
        nothing: harmless on CAT (ignored) and never typed into a value. Do this
        BEFORE any CAT query: 'ID;' sent into a menu is typed into a field."""
        self.ser.reset_input_buffer()
        n = len(self.raw)
        self.write(QUIT)
        self.pump()
        if len(self.raw) == n or self.blank():
            n = len(self.raw)
            self.write(UP)
            self.pump()
        return len(self.raw) > n and not self.blank()

    def enter(self, live=None):
        """Open the terminal. Returns 'opened' or 'resumed' (the radio was
        already in its menus; no CR sent). Raises TermError if no menu appears.
        Pass live=<result of probe()> if probe() was already called."""
        self.active = True
        if live is None:
            live = self.probe()
        how = "resumed"
        if live:
            self.back_to_main()
        else:
            how = "opened"
            for _ in range(4):
                self.write(ENTER)
                self.pump()
                if not self.blank():
                    break
            else:
                self.active = False
                raise TermError("the radio drew no menu after a CR")
        sel, ex = self.selected(), self.find_row("Exit terminal")
        if sel and ex >= 0 and sel[0] == ex:
            self.key(DOWN)               # step off the door
        self.log.append((b"<open:%s>" % how.encode(), self.lines()))
        return how

    def back_to_main(self):
        for i in range(5):
            if self.at_main_menu():
                return True
            if self.box_count() <= 1:    # repaint in progress: wait, send nothing
                self.pump()
                continue
            self.key(QUIT)
        return self.at_main_menu()

    def leave(self):
        """Back to CAT mode. Returns True if CAT answers afterwards."""
        if not self.active:
            return True
        try:
            if self.blank() and self.drawn:
                pass                      # the radio already cleared its screen
            elif self.blank():
                self.key(ENTER)           # never drawn: a CR draws the menu
            if not self.blank():
                if not self.back_to_main():
                    return False          # send nothing more blind
                for _ in range(8):
                    target, sel = self.find_row("Exit terminal"), self.selected()
                    if target >= 0 and sel and sel[0] == target:
                        self.key(ENTER)
                        break
                    if target < 0 or not sel:
                        self.pump()
                        continue
                    self.key(DOWN if sel[0] < target else UP)
                else:
                    return False
                if not self.blank():
                    return False
        finally:
            pass
        self.active = False
        return self.cat_answers()

    def cat_answers(self):
        self.ser.reset_input_buffer()
        self.ser.write(b";")
        self.ser.flush()
        time.sleep(0.1)
        self.ser.reset_input_buffer()
        self.ser.write(b"ID;")
        self.ser.flush()
        end = time.monotonic() + 1.0
        buf = b""
        while time.monotonic() < end:
            buf += self.ser.read(64)
            if b"ID" in buf and b";" in buf:
                return True
        return False
