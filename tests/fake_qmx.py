"""A fake QMX serial port: CAT, plus terminal menus drawn like a real QMX+
(firmware 1_04_010): nested boxes, each one row down and one column right of
its parent, with reverse-video titles; the selected name is reverse video;
values sit in a column to the right; every key repaints the whole screen. One
Ctrl-Q leaves one level, nothing is drawn for Ctrl-Q at the main menu, the
selection of every list is remembered, and Up and Down wrap."""
import json
import re
from pathlib import Path

DATA = Path(__file__).resolve().parent / "data" / "fake_menu_1_04_010.json"
MAIN = ["Configuration", "Hardware tests", "PC and CAT", "System", "Exit terminal"]
HW = ["Audio filter sweep", "RF filter sweep", "Image sweep", "SWR measurement",
      "LPF filter sweep", "PA mod test", "Test ADC I/Q", "SSB Calibration", "Diagnostics"]
UP, DOWN, ENTER, QUIT, BKSP = b"\x1b[A", b"\x1b[B", b"\r", b"\x11", b"\x7f"
RIGHT, LEFT = b"\x1b[C", b"\x1b[D"
CHOICES = (["IAMBIC A", "IAMBIC B", "Ultimatic", "Straight"], ["NO", "YES"],
           ["OFF", "ON"], ["DISABLED", "ENABLED"])
REV, OFF = "\x1b[7m", "\x1b[0m"
TX_WORDS = ("sweep", "pa mod", "adc", "calibration")


class FakeQMX:
    def __init__(self, firmware="1_04_010"):
        self.pend = b""
        self.state = {"FA": "00007041910", "FB": "00007100000", "MD": "3", "Q9": "1", "TQ": "0", "SM": "0123", "KS": "012", "RR": "6"}
        self.rit = 0                       # RIT offset in Hz
        self.rit_on = False
        self.rit_relative = False          # "CAT RU and RD": RU and RD move the offset instead of setting it
        self.if_format = True              # False: IF is not understood
        self.mm = {"cw|cw passband": "300", "cw|cw center": "700", "cw|cw keyer|keyer mode": "Ultimatic",
                   "ssb|microphone|gain": "50"}   # menu rows by lower-case path
        for n in range(1, 17):
            self.mm[f"presets|preset {n}"] = "7034700" if n == 1 else "0"
        for n in range(1, 13):
            self.mm[f"messages|message {n}"] = ""
        self.tb = ""                       # decoded CW waiting to be read with TB
        self.keyed_text = []               # CW texts sent with KY
        self.ky_state = "0"                # the reply to KY; (2 = nothing sending)
        self.mm_sets = []                  # (path, value) from MM sets
        self.cat_log = []                  # every CAT command received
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
        self.edits_made = []           # (path, row, new value) by Right/Left
        self.clip_long_lists = False   # long lists drawn without a bottom border
        self.value_cell = None         # (row, col) of the selected value as last drawn

    # ---- serial API
    power = True
    keyed_text = ()                    # set per radio below
    vfo = "A"                          # "A", "B" or "S" (split)
    def open(self): pass
    def close(self): pass
    def flush(self): pass
    def reset_input_buffer(self): self.out = b""

    @property
    def in_waiting(self):
        return len(self.out)

    def read(self, n):
        d, self.out = self.out[:n], self.out[n:]
        return d

    def write(self, data):
        if not self.power:             # switched off: nothing is heard
            return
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
        self.cat_log.append(c)
        if c == "ID": r = "ID020"
        elif c in ("TX", "RX"): self.state["TQ"] = "1" if c == "TX" else "0"
        elif c in ("BU", "BD"):
            self.state["FA"] = "%011d" % (int(self.state["FA"]) + (1 if c == "BU" else -1) * 1_000_000)
        elif c == "FW": r = "FW" + {"3": "0300", "6": "3200"}.get(self.state["MD"], "2500")
        elif c == "PC": r = "PC56" if self.state["TQ"] == "1" else "PC00"
        elif c == "SW": r = "SW111" if self.state["TQ"] == "1" else "SW"
        elif c == "MU": pass
        elif c.startswith("KY "): self.keyed_text.append(c[3:])
        elif c == "KY": r = "KY" + self.ky_state
        elif c in ("FR0", "FR1", "FR2"): self.vfo = "ABS"[int(c[2])]
        elif c == "FR": r = "FR1" if self.vfo == "B" else "FR0"
        elif c == "SP": r = "SP1" if self.vfo == "S" else "SP0"
        elif c == "PS0": self.power = False
        elif c == "TB":
            r = f"TB0{len(self.tb[:40]):02d}{self.tb[:40]}"
            self.tb = self.tb[40:]
        elif c.startswith("MM") and "=" in c:
            path, value = c[2:].split("=", 1)
            self.mm_sets.append((path, value))
            self.mm[path.lower()] = value
            self.out += b"\x1b[1;"                 # the radio repaints its screen when a menu value changes
        elif c.startswith("MM"):
            v = self.mm.get(c[2:].lower())
            r = "?" if v is None else "MM" + v
        elif c == "IF":
            if self.if_format:
                r = (f"IF{self.state['FA']}     {self.rit:+05d}{int(self.rit_on)}00000{self.state['TQ']}"
                     f"{self.state['MD']}00000 ")
        elif c == "RT": r = "RT" + str(int(self.rit_on))
        elif c in ("RT0", "RT1"): self.rit_on = c == "RT1"
        elif c == "RC": self.rit, self.rit_on = 0, False
        elif c[:2] in ("RU", "RD") and c[2:].isdigit():
            n = int(c[2:]) * (1 if c[1] == "U" else -1)
            self.rit = max(-9999, min(9999, self.rit + n if self.rit_relative else n))
        elif c in self.state: r = c + self.state[c]
        elif c.startswith("Q9 "): self.state["Q9"] = c[3]
        elif c[:2] in ("FA", "FB", "MD", "KS", "RR"): self.state[c[:2]] = c[2:]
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
        return [(c["name"], c.get("value")) for c in n.get("children", [])] or [("(empty)", "")]

    def _term_key(self, k):
        key = tuple(self.path)
        items = self._items(self.path)
        i = self.sel.get(key, 0)
        if k == UP: i = (i - 1) % len(items)
        elif k == DOWN:
            i = (i + 1) % len(items)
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
        elif k in (RIGHT, LEFT):
            self._step(items[i], 1 if k == RIGHT else -1)
            return                                  # only the value is redrawn
        elif len(k) == 1 and k != BKSP:
            self.edits.append(k)
        self.sel[key] = i
        self._draw()

    def _step(self, item, d):
        """Right/Left on a selected value: a list cycles, a number moves by 50
        (100 and over) or 1; the radio redraws only the value."""
        name, val = item
        if not self.value_cell or not val or self.path[:1] != ["Configuration"]:
            return
        new = val
        for ch in CHOICES:
            if val in ch:
                new = ch[(ch.index(val) + d) % len(ch)]
        m = re.fullmatch(r"(-?\d+)(\D*)", val)
        if m and new == val:
            n = int(m.group(1))
            new = str(n + d * (50 if abs(n) >= 100 else 1)) + m.group(2)
        node = self.tree
        for p in self.path[1:]:
            node = next(c for c in node["children"] if c["name"] == p)
        next(c for c in node["children"] if c["name"] == name)["value"] = new
        self.edits_made.append((tuple(self.path), name, new))
        y, x = self.value_cell
        self.out += f"\x1b[{y + 1};{x + 1}H{REV}{new.ljust(len(val))}{OFF}".encode()

    def _draw(self):
        rows = [[" "] * 80 for _ in range(24)]
        rev = [[False] * 80 for _ in range(24)]
        cursor = None                           # shown only on a selected value
        self.value_cell = None

        def put(r, c, text, r7=False):
            for j, ch in enumerate(text):
                if c + j < 80:
                    rows[r][c + j] = ch
                    rev[r][c + j] = r7

        for depth in range(len(self.path) + 1):
            path = self.path[:depth]
            title = "Main menu" if depth == 0 else path[-1]
            items = self._items(path)
            has_values = any(v is not None for _, v in items)
            top, left = 1 + depth, 1 + depth
            width = 41 if has_values else (20 if depth == 0 else 22)
            room = 19 - top                           # keep the bottom border above the footer
            shown = min(len(items), room)
            bottom = top + shown + 3
            put(top, left, "+" + "-" * (width - 2) + "+")
            put(top, left + 1, "---")
            put(top, left + 4, title, True)
            for r in range(1, bottom - top):
                put(top + r, left, "|" + " " * (width - 2) + "|")
            if not (self.clip_long_lists and len(items) > shown):
                put(bottom, left, "+" + "-" * (width - 2) + "+")
            s = self.sel.get(tuple(path), 0)
            first = min(max(0, s - shown + 1), len(items) - shown)
            for j, (n, v) in enumerate(items[first:first + shown]):
                y = top + 2 + j
                chosen = first + j == s and depth == len(self.path)
                put(y, left + 2, f" {n:<20}" if has_values else f" {n:<{width - 5}}",
                    chosen and v is None)
                if v is not None:                   # a row with a value shows the selection on the value
                    put(y, left + 23, v, chosen)
                    if chosen:
                        cursor = (y, left + 23 + len(v))
                        self.value_cell = (y, left + 23)
        put(23, 0, f" QMX v{self.fw}   QRP Labs, 2026 ")
        out = "\x1b[2J\x1b[H\x1b[?25l"
        for r in range(24):
            line, on = "", False
            for c in range(80):
                if rev[r][c] != on:
                    line += REV if rev[r][c] else OFF
                    on = rev[r][c]
                line += rows[r][c]
            out += f"\x1b[{r + 1};1H" + line + OFF
        if cursor:
            out += f"\x1b[{cursor[0] + 1};{cursor[1] + 1}H\x1b[?25h"
        self.out += out.encode()
