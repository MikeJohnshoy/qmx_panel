"""The large frequency display. Each digit can be tuned on its own: point at a
digit and turn the mouse wheel, or click it and use the Up and Down keys (Left
and Right move to another digit). Digits tune by their place value, so the
digit under the pointer changes by 1, 10, 100 ... Hz and the rest carry.
A double-click anywhere on the display calls on_open. With on_click, a click
calls that instead of choosing a digit (the small line for the other VFO)."""
import tkinter as tk
import tkinter.font as tkfont

from . import theme
from .bands import digit_places, format_frequency

PLACEHOLDER = "-.---.---"
HINT = "double-click: go to, presets"
HINT_MS = 700


class FreqDisplay(tk.Frame):
    def __init__(self, master, on_step, font, on_open=None, on_click=None, **kw):
        kw.setdefault("padx", 14)
        super().__init__(master, bg=theme.INSET, **kw)
        # A font's line box leaves much more room above the digits than they need,
        # and how much differs between systems, so the height comes from the ascent.
        ascent = tkfont.Font(font=font).metrics("ascent")
        self.margin = round(ascent * 0.22)
        self.cap = round(ascent * 0.72)      # about the height of a digit
        self.row = tk.Frame(self, bg=theme.INSET)
        self.row.place(x=0, y=self.margin + self.cap - ascent - 3)   # 3: the label's border and padding
        self.row.bind("<Configure>", lambda e: self.config(width=e.width + 28,
                                                           height=self.cap + 2 * self.margin))
        self.on_step = on_step               # called with (place, direction)
        self.on_open = on_open
        self.on_click = on_click
        self.hint_text = HINT
        self.color = None                    # None: the usual digit color
        self.hint = None                     # the hint window while it shows
        self.hint_wait = None
        self.font = font
        self.text = None
        self.labels = []                     # (label, place or None)
        self.hover = None                    # place under the pointer
        self.selected = None                 # place chosen by a click
        self.dim = False                     # shown in muted colors (RIT off, for the RX display)
        self.configure(takefocus=True, highlightthickness=0)
        self.bind("<Up>", lambda _e: self._key_step(1))
        self.bind("<Down>", lambda _e: self._key_step(-1))
        self.bind("<Left>", lambda _e: self._move(1))
        self.bind("<Right>", lambda _e: self._move(-1))
        self.set(None)
        if on_open:
            for w in (self, self.row):
                self._bind_open(w)
                if on_click:
                    w.bind("<Button-1>", lambda _e: self.on_click(), add="+")

    def _bind_open(self, w):
        w.configure(cursor="hand2")
        w.bind("<Double-Button-1>", self._open, add="+")
        w.bind("<Enter>", self._hint_later, add="+")
        w.bind("<Leave>", self._hint_off, add="+")

    def _open(self, _e=None):
        self._hint_off()
        self.on_open()

    def _hint_later(self, _e=None):
        self._hint_off()
        self.hint_wait = self.after(HINT_MS, self._hint_show)

    def _hint_off(self, _e=None):
        if self.hint_wait is not None:
            self.after_cancel(self.hint_wait)
            self.hint_wait = None
        if self.hint is not None:
            self.hint.destroy()
            self.hint = None

    def _hint_show(self):
        self.hint_wait = None
        x, y = self.winfo_pointerxy()
        self.hint = tk.Toplevel(self)
        self.hint.wm_overrideredirect(True)
        tk.Label(self.hint, text=self.hint_text, justify="left", bg=theme.TILE_HI, fg=theme.TEXT, padx=6, pady=2).pack()
        self.hint.geometry(f"+{x + 14}+{y + 18}")

    def set(self, hz):
        text = format_frequency(hz) if hz is not None else PLACEHOLDER
        if text == self.text:
            return
        if self.text is None or digit_places(text) != [p for _l, p in self.labels]:
            self._build(text)
        for (lbl, _p), c in zip(self.labels, text):
            lbl.config(text=c)
        self.text = text

    def _build(self, text):
        for lbl, _p in self.labels:
            lbl.destroy()
        self.labels = []
        for c, place in zip(text, digit_places(text)):
            lbl = tk.Label(self.row, text=c, font=self.font, bg=theme.INSET, fg=theme.TRACE, padx=1)
            lbl.pack(side="left")
            if place is not None:
                lbl.bind("<Enter>", lambda _e, p=place: self._enter(p))
                lbl.bind("<Leave>", lambda _e: self._enter(None))
                if not self.on_click:
                    lbl.bind("<Button-1>", lambda _e, p=place: self._pick(p))
                lbl.bind("<MouseWheel>", lambda e, p=place: self.on_step(p, 1 if e.delta > 0 else -1))
                lbl.bind("<Button-4>", lambda _e, p=place: self.on_step(p, 1))
                lbl.bind("<Button-5>", lambda _e, p=place: self.on_step(p, -1))
            if self.on_open:
                self._bind_open(lbl)
            if self.on_click:
                lbl.bind("<Button-1>", lambda _e: self.on_click(), add="+")
            self.labels.append((lbl, place))
        self._paint()

    def _enter(self, place):
        self.hover = place
        self._paint()

    def _pick(self, place):
        self.selected = place
        self.focus_set()
        self._paint()

    def _key_step(self, direction):
        if self.selected is not None:
            self.on_step(self.selected, direction)

    def _move(self, delta):
        """Select the digit one place higher (delta 1) or lower (-1)."""
        places = [p for _l, p in self.labels if p is not None]
        if not places:
            return
        cur = self.selected if self.selected is not None else 0
        self.selected = min(max(cur + delta, min(places)), max(places))
        self._paint()

    def set_color(self, color):
        if color != self.color:
            self.color = color
            self._paint()

    def set_dim(self, dim):
        if dim != self.dim:
            self.dim = dim
            self._paint()

    def _paint(self):
        rest = self.color or (theme.DIM if self.dim else theme.TRACE)
        for lbl, place in self.labels:
            if place is not None and place == self.hover:
                lbl.config(bg=theme.TILE_HI, fg=theme.TEXT)
            elif place is not None and place == self.selected:
                lbl.config(bg=theme.ACCENT, fg=theme.ACCENT_INK)
            else:
                lbl.config(bg=theme.INSET, fg=rest)
