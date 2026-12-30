"""The S-meter: a short bar of segments."""
import tkinter as tk

from . import theme

SEGMENTS = 16
SEG_W, GAP, HEIGHT = 9, 3, 16


class SegmentMeter(tk.Canvas):
    """set(value) lights segments in proportion to value / full; None lights none."""

    def __init__(self, master, full):
        super().__init__(master, width=SEGMENTS * (SEG_W + GAP) - GAP, height=HEIGHT,
                         bg=theme.GROUND, highlightthickness=0)
        self.full = full
        self.lit = 0
        self.segments = [self.create_rectangle(i * (SEG_W + GAP), 0, i * (SEG_W + GAP) + SEG_W, HEIGHT,
                                               width=0, fill=theme.PANEL)
                         for i in range(SEGMENTS)]

    def set(self, value):
        share = min(max((value or 0) / self.full, 0.0), 1.0)
        lit = int(share * SEGMENTS + 0.5)
        if lit != self.lit:
            self.lit = lit
            for i, seg in enumerate(self.segments):
                self.itemconfig(seg, fill=theme.ACCENT if i < lit else theme.PANEL)
