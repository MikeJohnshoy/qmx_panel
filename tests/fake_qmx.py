"""A fake QMX serial port: CAT, plus a terminal menu built from the sample tree.
The screen layout is a GUESS (see term.py); real captures will replace it."""
import json
from pathlib import Path

DATA = Path(__file__).resolve().parent.parent / "data" / "menu_sample_1_02_000a.json"
MAIN = ["Configuration", "Band configuration", "Hardware tests",
        "PC and CAT", "System", "Exit terminal"]
UP, DOWN, ENTER, QUIT = b"\x1b[A", b"\x1b[B", b"\r", b"\x11"


class FakeQMX:
    def __init__(self, firmware="1_04_004", extra_group=None):
        self.state = {"FA": "00007041910", "MD": "3", "Q9": "1"}
        self.tree = json.loads(DATA.read_text())["root"]
        self.fw = firmware
        self.out = b""
        self.term = False
        self.path = []          # names entered below the main menu
        self.idx = 0
        self.keys = []          # every byte string received in terminal mode
        self.entered = []       # every menu entered
        self.state_after_menu = None
        self.timeout = 0

    # --- serial API used by qmx_panel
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
        if data == b"\r":
            self.term, self.path, self.idx = True, [], 0
            self.keys.append(data)
            self._draw()
            return
        c = data.decode()
        assert c.endswith(";"), c
        c = c[:-1]
        if c == "ID": r = "ID020"
        elif c in self.state: r = c + self.state[c]
        elif c.startswith("Q9 "): self.state["Q9"] = c[3]; r = None
        elif c[:2] in ("FA", "MD"): self.state[c[:2]] = c[2:]; r = None
        else: r = None
        if r: self.out += (r + ";").encode()

    # --- terminal
    def _items(self):
        if not self.path:
            return [(m, None) for m in MAIN]
        if self.path[0] != "Configuration":
            return [("(not simulated)", None)]
        n = self.tree
        for name in self.path[1:]:
            n = next(c for c in n["children"] if c["name"] == name)
        return [(c["name"], c.get("value")) for c in n.get("children", [])]

    def _term_key(self, k):
        items = self._items()
        if k == UP: self.idx = max(0, self.idx - 1)
        elif k == DOWN: self.idx = min(len(items) - 1, self.idx + 1)
        elif k == QUIT:
            if self.path: self.path.pop(); self.idx = 0
        elif k == ENTER:
            name, val = items[self.idx]
            if not self.path:
                if name == "Exit terminal":
                    self.term = False
                    self.out = b"\x1b[2J\x1b[H"
                    return
                self.path, self.idx = [name], 0
                self.entered.append(tuple(self.path))
                if name == "Hardware tests":
                    self.state["FA"] = "00001840100"       # the Tab5-reported side effect
            elif val is None and self.path[0] == "Configuration":
                self.path.append(name); self.idx = 0
                self.entered.append(tuple(self.path))
        self._draw()

    def _draw(self):
        items = self._items()
        title = " > ".join(self.path) if self.path else "QMX terminal"
        lines = [title, ""]
        top = max(0, self.idx - 17)
        view = items[top:top + 18]
        out = "\x1b[2J\x1b[H" + "\r\n".join(lines) + "\r\n"
        for i, (n, v) in enumerate(view):
            text = f"{n:<26}{v if v is not None else ''}".ljust(60)
            out += ("\x1b[7m" + text + "\x1b[0m" if top + i == self.idx else text) + "\r\n"
        out += f"\x1b[24;1HQMX {self.fw}  QRP Labs"
        self.out += out.encode()
