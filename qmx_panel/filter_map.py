"""The CW filter map: a dot for each of the QMX+'s 54 filters, passbands down,
centers across. Click a dot to choose that filter."""
import time
import tkinter as tk

from . import filters, theme

PENDING_SECONDS = 4


class FilterMap(tk.Canvas):
    def __init__(self, master, on_pick, font=None, **kw):
        super().__init__(master, width=filters.WIDTH, height=filters.HEIGHT, bg=theme.INSET,
                         highlightthickness=0, **kw)
        self.on_pick = on_pick
        self.font = font or ("TkDefaultFont", 9)
        self.current = None
        self.wanted = None
        self.wanted_until = 0.0
        self.bind("<Button-1>", self._click)
        self._draw()

    def set_current(self, passband, center):
        pair = (passband, center) if passband and center else None
        changed = pair != self.current
        self.current = pair
        if self.wanted and (pair == self.wanted or time.monotonic() >= self.wanted_until):
            self.wanted = None
            changed = True
        if changed:
            self._draw()

    def _click(self, event):
        pair = filters.nearest_pair(event.x, event.y)
        if pair:
            self.wanted = pair
            self.wanted_until = time.monotonic() + PENDING_SECONDS
            self._draw()
            self.on_pick(*pair)

    def _draw(self):
        self.delete("all")
        for center in range(filters.CENTER_MIN, filters.CENTER_MAX + 1, 100):
            x, _ = filters.dot_position(300, center)
            self.create_text(x, 9, text=str(center), fill=theme.MUTED, font=self.font)
        for p in filters.PASSBANDS:
            _, y = filters.dot_position(p, filters.TABLE[p][0])
            self.create_text(filters.LEFT - 8, y, text=str(p), fill=theme.MUTED, anchor="e", font=self.font)
        for p, c in filters.pairs():
            x, y = filters.dot_position(p, c)
            self.create_oval(x - 4, y - 4, x + 4, y + 4, fill=theme.TILE, outline=theme.LINE)
        if self.wanted and self.wanted != self.current:
            x, y = filters.dot_position(*self.wanted)
            self.create_oval(x - 8, y - 8, x + 8, y + 8, outline=theme.AMBER, width=2)
        if self.current:
            x, y = filters.dot_position(*self.current)
            self.create_oval(x - 7, y - 7, x + 7, y + 7, fill=theme.ACCENT, outline=theme.TEXT, width=2)
