"""The QMX+'s CW filters: two filters (300 Hz and 500 Hz wide) that can be
cascaded give 54 valid pairs of passband and center, in Hz."""

TABLE = {
    50: (625, 675, 725, 775, 825),
    100: (600, 650, 700, 750, 800, 850),
    150: (575, 625, 675, 725, 775, 825, 875),
    200: (550, 600, 650, 700, 750, 800, 850, 900),
    250: (525, 575, 625, 675, 725, 775, 825, 875, 925),
    300: (500, 550, 600, 650, 700, 750, 800, 850, 900, 950),
    400: (600, 700, 800, 900),
    500: (550, 650, 750, 850, 950),
}
PASSBANDS = tuple(TABLE)
CENTER_MIN, CENTER_MAX = 500, 950


def pairs():
    return [(p, c) for p, cs in TABLE.items() for c in cs]


def valid(passband, center):
    return center in TABLE.get(passband, ())


# Layout of the filter map: one row per passband, one column per 25 Hz of center.
LEFT, TOP, CELL_W, CELL_H = 44, 20, 26, 22
COLUMNS = (CENTER_MAX - CENTER_MIN) // 25 + 1
WIDTH = LEFT + COLUMNS * CELL_W + 8
HEIGHT = TOP + len(PASSBANDS) * CELL_H + 6


def dot_position(passband, center):
    """Pixel position (x, y) of the dot for a pair."""
    col = (center - CENTER_MIN) // 25
    row = PASSBANDS.index(passband)
    return LEFT + col * CELL_W + CELL_W // 2, TOP + row * CELL_H + CELL_H // 2


def nearest_pair(x, y, reach=CELL_H):
    """The valid pair whose dot is closest to (x, y), or None if none is within
    reach pixels."""
    best, best_d = None, reach * reach + 1
    for p, c in pairs():
        px, py = dot_position(p, c)
        d = (px - x) ** 2 + (py - y) ** 2
        if d < best_d:
            best, best_d = (p, c), d
    return best
