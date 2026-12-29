"""The large frequency display. Each digit can be tuned on its own: point at a
digit and turn the mouse wheel, or click it and use the Up and Down keys (Left
and Right move to another digit). Digits tune by their place value, so the
digit under the pointer changes by 1, 10, 100 ... Hz and the rest carry."""
import tkinter as tk
import tkinter.font as tkfont

from . import theme
from .bands import digit_places, format_frequency

PLACEHOLDER = "-.---.---"


class FreqDisplay(tk.Frame):
    def __init__(self, master, on_step, font, **kw):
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
                lbl.bind("<Button-1>", lambda _e, p=place: self._pick(p))
                lbl.bind("<MouseWheel>", lambda e, p=place: self.on_step(p, 1 if e.delta > 0 else -1))
                lbl.bind("<Button-4>", lambda _e, p=place: self.on_step(p, 1))
                lbl.bind("<Button-5>", lambda _e, p=place: self.on_step(p, -1))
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

    def set_dim(self, dim):
        if dim != self.dim:
            self.dim = dim
            self._paint()

    def _paint(self):
        rest = theme.DIM if self.dim else theme.TRACE
        for lbl, place in self.labels:
            if place is not None and place == self.hover:
                lbl.config(bg=theme.TILE_HI, fg=theme.TEXT)
            elif place is not None and place == self.selected:
                lbl.config(bg=theme.ACCENT, fg=theme.ACCENT_INK)
            else:
                lbl.config(bg=theme.INSET, fg=rest)
