"""A fake QMX serial port: CAT, plus terminal menus drawn the way the Tab5
author measured them (nested boxes with reverse-video titles, reverse selected
row, one Ctrl-Q per level, nothing drawn for Ctrl-Q at the main menu, 0x7F
backspace, selection remembered between sessions)."""
import json
from pathlib import Path

DATA = Path(__file__).resolve().parent.parent / "data" / "menu_sample_1_02_000a.json"
MAIN = ["Configuration", "Band configuration", "Hardware tests",
        "PC and CAT", "System", "Exit terminal"]
HW = ["Audio filter sweep", "RF filter sweep", "Image sweep", "SWR measurement",
      "LPF filter sweep", "PA mod test", "Test ADC I/Q", "SSB Calibration", "Diagnostics"]
UP, DOWN, ENTER, QUIT, BKSP = b"\x1b[A", b"\x1b[B", b"\r", b"\x11", b"\x7f"
REV, OFF = "\x1b[7m", "\x1b[0m"
TX_WORDS = ("sweep", "pa mod", "adc", "calibration")


class FakeQMX:
    def __init__(self, firmware="1_04_004"):
        self.pend = b""
        self.state = {"FA": "00007041910", "MD": "3", "Q9": "1"}
        self.tree = json.loads(DATA.read_text())["root"]
        self.fw = firmware
        self.out = b""
        self.term = False
        self.path = []                 # names entered below the main menu
        self.sel = {(): 0}             # remembered selection per path
        self.keys = []                 # bytes received in terminal mode
        self.entered = []
        self.transmitted = False
        self.edits = []

    # ---- serial API
    def open(self): pass
    def close(self): pass
    def flush(self): pass
    def reset_input_buffer(self): self.out = b""

    def read(self, n):
        d, self.out = self.out[:n], self.out[n:]
        return d

    def write(self, data):
        if self.term:
            self.keys.append(data)
            self._term_key(data)
            return
        if data == b"\r":              # CR in CAT mode opens the terminal
            self.term, self.path = True, []
            self.keys.append(data)
            self._draw()
            return
        if data in (QUIT, UP):         # nothing drawn; the bytes stay in the CAT parser
            self.pend += data
            return
        c = (self.pend + data).decode("latin-1")
        assert c.endswith(";"), c
        self.pend = b""
        c = c[:-1]
        if not c.isprintable():        # junk before the command: no reply
            return
        r = None
        if c == "ID": r = "ID020"
        elif c in self.state: r = c + self.state[c]
        elif c.startswith("Q9 "): self.state["Q9"] = c[3]
        elif c[:2] in ("FA", "MD"): self.state[c[:2]] = c[2:]
        if r: self.out += (r + ";").encode()

    # ---- terminal
    def _items(self, path):
        if not path:
            return [(m, None) for m in MAIN]
        if path[0] == "Hardware tests" and len(path) == 1:
            return [(h, None) for h in HW]
        if path[0] != "Configuration":
            return [("(not simulated)", None)]
        n = self.tree
        for name in path[1:]:
            n = next(c for c in n["children"] if c["name"] == name)
        return [(c["name"], c.get("value")) for c in n.get("children", [])]

    def _term_key(self, k):
        key = tuple(self.path)
        items = self._items(self.path)
        i = self.sel.get(key, 0)
        if k == UP: i = max(0, i - 1)
        elif k == DOWN:
            i = (i + 1) % len(items) if not self.path else min(len(items) - 1, i + 1)   # main menu wraps (measured)
        elif k == QUIT:
            if not self.path:
                return                              # nothing drawn at the main menu
            self.path.pop()
        elif k == ENTER:
            name, val = items[i]
            if not self.path:
                if name == "Exit terminal":
                    self.term = False
                    self.sel[key] = i
                    self.out = b"\x1b[2J\x1b[H"
                    return
                self.path.append(name); self.entered.append(tuple(self.path))
                if name == "Hardware tests":
                    self.state["FA"] = "00001840100"   # the Tab5-reported side effect
            elif val is None and self.path[0] == "Configuration":
                self.path.append(name); self.entered.append(tuple(self.path))
            elif any(w in name.lower() for w in TX_WORDS):
                self.transmitted = True
        elif len(k) == 1 and k != BKSP:
            self.edits.append(k)
        self.sel[key] = i
        self._draw()

    def _draw(self):
        rows = [[" "] * 80 for _ in range(24)]
        rev = [[False] * 80 for _ in range(24)]

        def put(r, c, text, r7=False):
            for j, ch in enumerate(text):
                if c + j < 80:
                    rows[r][c + j] = ch
                    rev[r][c + j] = r7

        for depth in range(len(self.path) + 1):
            path = self.path[:depth]
            title = "Main menu" if depth == 0 else path[-1]
            items = self._items(path)
            top, left, width = 1 + depth, depth, 46
            h = min(len(items), 16) + 2
            put(top, left, "+" + "-" * (width - 2) + "+")
            put(top, left + 3, "---")
            put(top, left + 6, title, True)
            for r in range(1, h):
                put(top + r, left, "|" + " " * (width - 2) + "|")
            put(top + h, left, "+" + "-" * (width - 2) + "+")
            s = self.sel.get(tuple(path), 0)
            first = max(0, s - 15)
            for j, (n, v) in enumerate(items[first:first + 16]):
                text = f" {n:<24}{v if v is not None else ''}"[:width - 2].ljust(width - 2)
                put(top + 1 + j, left + 1, text, first + j == s and depth == len(self.path))
        put(23, 0, f"QMX {self.fw}  QRP Labs")
        out = "\x1b[2J\x1b[H"
        for r in range(24):
            line, on = "", False
            for c in range(80):
                if rev[r][c] != on:
                    line += REV if rev[r][c] else OFF
                    on = rev[r][c]
                line += rows[r][c]
            out += f"\x1b[{r + 1};1H" + line + OFF
        self.out += out.encode()
