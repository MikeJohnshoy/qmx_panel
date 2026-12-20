"""The QMX terminal applications screen (80x24) driven from a serial port.

ASSUMPTIONS, to be checked against real captures (tools/qmx_term_capture.py):
the highlighted row is drawn in reverse video, and Up/Down do not wrap.
Never type printable characters here: that edits values.
"""
import re
import time

import pyte

UP, DOWN, RIGHT, LEFT = b"\x1b[A", b"\x1b[B", b"\x1b[C", b"\x1b[D"
ENTER, QUIT = b"\r", b"\x11"          # Enter, Ctrl-Q
FW_RE = re.compile(r"\b(\d_\d\d_\d{3}[a-z]?)\b")


class TermError(Exception):
    pass


class TermSession:
    def __init__(self, ser, rows=24, cols=80, quiet=0.15, wait=1.0):
        self.ser, self.rows, self.cols = ser, rows, cols
        self.quiet, self.wait = quiet, wait
        self.screen = pyte.Screen(cols, rows)
        self.stream = pyte.ByteStream(self.screen)
        self.log = []                  # (key, screen lines) for captures
        self.raw = bytearray()         # every byte received, for captures
        self.active = False

    def pump(self):
        end = time.monotonic() + self.wait
        last = time.monotonic()
        while True:
            data = self.ser.read(4096)
            now = time.monotonic()
            if data:
                self.raw += data
                self.stream.feed(data)
                last = now
            elif now - last >= self.quiet:
                break
            if now >= end:
                break

    def key(self, k):
        self.ser.write(k)
        self.ser.flush()
        self.pump()
        self.log.append((k, self.lines()))

    def lines(self):
        return [l.rstrip() for l in self.screen.display]

    def snapshot(self):
        """Screen text plus the highlighted row: moving the highlight alone
        changes the screen state."""
        h = self.highlighted()
        return (tuple(self.lines()), h[0] if h else None)

    def highlighted(self):
        """(row, text) of the highlighted row, or None."""
        rows = []
        for y in range(self.rows):
            line = self.screen.buffer[y]
            if any(line[x].reverse for x in range(self.cols)):
                rows.append(y)
        if len(rows) > 1:               # ignore a reverse-video title/status bar
            inner = [y for y in rows if 0 < y < self.rows - 1]
            rows = inner or rows
        if not rows:
            return None
        return rows[0], self.lines()[rows[0]].strip()

    def firmware(self):
        m = FW_RE.search("\n".join(self.lines()))
        return m.group(1) if m else None

    def enter(self):
        self.ser.reset_input_buffer()
        self.active = True
        self.key(ENTER)
        if not any(self.lines()):
            raise TermError("no terminal screen after Enter")

    def leave(self):
        """Back to CAT mode. Safe to call at any depth; returns True if CAT answers."""
        if not self.active:
            return True
        for _ in range(6):
            self.key(QUIT)
        prev = None
        for _ in range(40):
            h = self.highlighted()
            if h and "exit terminal" in h[1].lower():
                self.key(ENTER)
                break
            snap = self.snapshot()
            if snap == prev:
                break
            prev = snap
            self.key(DOWN)
        self.active = False
        return self.cat_answers()

    def cat_answers(self):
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
