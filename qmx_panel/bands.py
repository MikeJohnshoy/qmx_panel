"""Amateur bands (ITU Region 2 edges, in Hz) and the FT8 dial frequency each
band button jumps to. Used for labels and band buttons only: the radio
enforces its own band limits."""

# name, low edge, high edge, FT8 dial frequency
BANDS = (
    ("160", 1_800_000, 2_000_000, 1_840_000),
    ("80", 3_500_000, 4_000_000, 3_573_000),
    ("60", 5_330_500, 5_403_500, 5_357_000),
    ("40", 7_000_000, 7_300_000, 7_074_000),
    ("30", 10_100_000, 10_150_000, 10_136_000),
    ("20", 14_000_000, 14_350_000, 14_074_000),
    ("17", 18_068_000, 18_168_000, 18_100_000),
    ("15", 21_000_000, 21_450_000, 21_074_000),
    ("12", 24_890_000, 24_990_000, 24_915_000),
    ("10", 28_000_000, 29_700_000, 28_074_000),
    ("6", 50_000_000, 54_000_000, 50_313_000),
)

MIN_HZ, MAX_HZ = 1_000_000, 60_000_000        # the panel refuses frequencies outside this


def band_of(hz):
    """Name of the amateur band holding hz, or None."""
    for name, lo, hi, _ in BANDS:
        if lo <= hz <= hi:
            return name
    return None


def band_ft8(name):
    for n, _, _, ft8 in BANDS:
        if n == name:
            return ft8
    raise KeyError(name)


def parse_frequency(text):
    """'7034.7' (kHz), '7.0347' (MHz), '7,034,700' or '7034700 Hz' -> Hz.
    A number under 100 is MHz, under 100000 is kHz, otherwise Hz. Raises
    ValueError for text that is not a number or is outside MIN_HZ..MAX_HZ."""
    t = text.strip().lower().replace(",", "").replace("_", "").replace(" ", "")
    unit = None
    for suffix, u in (("mhz", 1e6), ("khz", 1e3), ("hz", 1.0)):
        if t.endswith(suffix):
            t, unit = t[:-len(suffix)], u
            break
    t = t.replace(".", "", t.count(".") - 1) if t.count(".") > 1 else t   # 7.034.700
    v = float(t)
    if unit is None:
        unit = 1e6 if v < 100 else 1e3 if v < 100_000 else 1.0
    hz = int(round(v * unit))
    if not MIN_HZ <= hz <= MAX_HZ:
        raise ValueError(f"{hz} Hz is outside {MIN_HZ / 1e6:g} to {MAX_HZ / 1e6:g} MHz")
    return hz


def format_frequency(hz):
    """7034700 -> '7.034.700'."""
    s = f"{hz:,}".replace(",", ".")
    return s


def digit_places(text):
    """For a display text such as '7.074.000', the place exponent of each
    character (0 for the last digit), or None for a separator."""
    places, n = [], sum(c.isdigit() for c in text)
    for c in text:
        if c.isdigit():
            n -= 1
            places.append(n)
        else:
            places.append(None)
    return places


def stepped(hz, place, direction):
    """hz with the digit of this place moved one step up (direction 1) or down."""
    return hz + (10 ** place if direction > 0 else -(10 ** place))
