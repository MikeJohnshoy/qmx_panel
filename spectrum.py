"""Spectrum and waterfall from the QMX+ I/Q stream. No audio and no Tk in here.

In I/Q mode (Q9 1) the USB sound card sends the receiver's complex baseband at
48 ksps: I on the left channel, Q on the right. The radio's dial frequency
appears DIAL_HZ above the center of that band, and a higher RF frequency is a
higher baseband frequency. So the capture covers the dial minus 36 kHz up to
the dial plus 12 kHz.

In CW and CWR a carrier exactly on the dial appears at the CW offset above (CW)
or below (CWR) the dial, so the dial marker, the passband and click-to-tune
shift by that offset."""
import threading

import numpy as np

RATE = 48000
DIAL_HZ = 12000            # the dial's place in the baseband, Hz above its center
NFFT = 4096                # 11.7 Hz per bin
HOP = NFFT // 2            # new samples per frame: 23 frames a second
# The block length each view uses: the narrow views need finer bins to show
# detail (16384 gives 2.9 Hz per bin, 8192 gives 5.9 Hz).
VIEW_NFFT = {"5 kHz": 16384, "10 kHz": 8192, "24 kHz": 4096}

# Views: (lowest, highest) Hz around the marker (where a signal on the dial
# appears). A view's name is its full width.
VIEWS = {"5 kHz": (-2500, 2500), "10 kHz": (-5000, 5000), "24 kHz": (-12000, 12000)}
DEFAULT_VIEW = "10 kHz"
PEAK_FALL = 0.025          # the peak trace falls this much of the level scale per frame (about 30 dB/s)
CAPTURE_LOW = -36000       # the capture's edges, Hz from the dial
CAPTURE_HIGH = 12000
MAX_ROWS = 4               # waterfall rows added per redraw, at most (one per frame, 23 a second)

MODE_LSB, MODE_USB, MODE_CW, MODE_AM, MODE_DIGI, MODE_CWR = 1, 2, 3, 5, 6, 7


class Spectrum:
    """Turns a stream of complex samples into overlapping power frames.

    A frame is the power of one windowed block in dB relative to a full-scale
    complex tone (0 dB); bin 0 is -rate/2. The display calls take()."""

    def __init__(self, nfft=NFFT, rate=RATE, keep=64, hop=None):
        self.rate, self.keep = rate, keep
        self.hop = hop or nfft // 2
        self._lock = threading.Lock()
        self._work = threading.Lock()
        self._buf = np.zeros(0, dtype=np.complex64)
        self._frames = []
        self.set_nfft(nfft)

    def set_nfft(self, nfft):
        """Use blocks of nfft samples from now on (the hop stays the same). The
        frames kept so far are dropped: their bins are another size."""
        with self._work:
            self.nfft = nfft
            self.window = np.hanning(nfft)
            self._gain = float(np.sum(self.window))
            self._buf = np.zeros(0, dtype=np.complex64)
            with self._lock:
                self._frames = []

    def feed(self, iq):
        """Add samples: a complex array, or a (n, 2) real array with I and Q."""
        iq = np.asarray(iq)
        if not np.iscomplexobj(iq):
            if iq.ndim != 2 or iq.shape[1] != 2:
                raise ValueError("I/Q samples need two columns")
            iq = iq[:, 0] + 1j * iq[:, 1]
        with self._work:
            self._buf = np.concatenate((self._buf, iq.astype(np.complex64)))
            out = []
            while len(self._buf) >= self.nfft:
                block = self._buf[:self.nfft]
                block = block - np.mean(block)                  # no spike at the center
                spec = np.fft.fftshift(np.fft.fft(block * self.window))
                out.append((20 * np.log10(np.abs(spec) / self._gain + 1e-9)).astype(np.float32))
                self._buf = self._buf[self.hop:]
            if out:
                with self._lock:
                    self._frames = (self._frames + out)[-self.keep:]

    def take(self):
        """The frames added since the last call, oldest first."""
        with self._lock:
            frames, self._frames = self._frames, []
        return frames


def view_range(name):
    try:
        return VIEWS[name]
    except KeyError:
        raise ValueError(f"no view named {name!r}") from None


def to_pixels(frame_db, lo, hi, width, rate=RATE):
    """One value per pixel column for lo..hi Hz around the dial. Where a pixel
    covers several bins it shows the strongest; where it covers less than one it
    interpolates."""
    nfft = len(frame_db)
    if not -rate / 2 - DIAL_HZ <= lo < hi <= rate / 2 - DIAL_HZ:
        raise ValueError(f"{lo} to {hi} Hz around the dial is outside the I/Q band")
    per_bin = rate / nfft
    edges = (np.linspace(lo, hi, width + 1) + DIAL_HZ + rate / 2) / per_bin
    if (hi - lo) / width <= per_bin:
        return np.interp((edges[:-1] + edges[1:]) / 2, np.arange(nfft), frame_db).astype(np.float32)
    idx = np.clip(np.round(edges).astype(int), 0, nfft)
    starts = np.minimum(idx[:-1], nfft - 1)
    ends = np.maximum(idx[1:], starts + 1)
    padded = np.append(frame_db, -np.inf)               # reduceat may end at nfft
    marks = np.empty(2 * width, dtype=int)
    marks[0::2], marks[1::2] = starts, ends             # even results: max of starts[i]:ends[i]
    return np.maximum.reduceat(padded, marks)[0::2].astype(np.float32)


class AutoLevel:
    """Keeps the noise floor near the bottom of the color scale: the floor
    follows the median of what is on the screen, slowly."""

    def __init__(self, span_db=55.0, below_db=4.0, rate=0.05):
        self.span, self.below, self.rate = span_db, below_db, rate
        self.floor = None

    def levels(self, px_db):
        median = float(np.median(px_db))
        target = median - self.below
        self.floor = target if self.floor is None else self.floor + self.rate * (target - self.floor)
        return np.clip((px_db - self.floor) / self.span, 0.0, 1.0)


def _lut():
    stops = [0.0, 0.2, 0.45, 0.7, 0.88, 1.0]
    rgb = [(0, 0, 0), (0, 0, 110), (0, 150, 220), (240, 220, 40), (255, 130, 0), (255, 255, 255)]
    x = np.linspace(0, 1, 256)
    return np.stack([np.interp(x, stops, [c[i] for c in rgb]) for i in range(3)],
                    axis=1).astype(np.uint8)


LUT = _lut()


class Waterfall:
    """The newest row on top; each row is a line of levels 0 to 1."""

    def __init__(self, width, height):
        self.rows = np.zeros((height, width), dtype=np.uint8)

    def push(self, levels):
        self.rows[1:] = self.rows[:-1]
        self.rows[0] = np.round(np.asarray(levels) * 255).astype(np.uint8)

    def clear(self):
        self.rows[:] = 0

    def rgb(self):
        return LUT[self.rows]


BACK = (12, 12, 12)
SHADE = (26, 40, 62)
AREA = (28, 78, 118)
LINE = (143, 211, 244)
PEAK = (72, 132, 196)


def trace_rgb(levels, height, shade=None, peak=None, thick=1):
    """The spectrum as a filled trace. shade = (first column, last column) gets
    a lighter background (the receive passband). peak is a second set of levels
    drawn as a line. Both lines are thick pixels."""
    width = len(levels)
    img = np.empty((height, width, 3), dtype=np.uint8)
    img[:] = BACK
    if shade:
        a, b = max(0, int(shade[0])), min(width - 1, int(shade[1]))
        if a <= b:
            img[:, a:b + 1] = SHADE
    top = np.round((1.0 - np.asarray(levels)) * (height - 1)).astype(int)
    rows = np.arange(height)[:, None]
    img[rows > top[None, :]] = AREA
    if peak is not None:
        high = np.round((1.0 - np.asarray(peak)) * (height - 1)).astype(int)
        prev = np.concatenate((high[:1], high[:-1]))        # join the steps into one line
        on = (rows >= np.minimum(high, prev)[None, :]) & (rows < np.maximum(high, prev)[None, :] + thick)
        on &= (np.asarray(peak) > 0)[None, :]
        img[on] = PEAK
    img[(rows >= top[None, :]) & (rows < top[None, :] + thick)] = LINE
    return img


def ppm(img):
    """A binary PPM image, which Tk's PhotoImage reads from data."""
    h, w = img.shape[:2]
    return b"P6\n%d %d\n255\n" % (w, h) + np.ascontiguousarray(img).tobytes()


def passband_marker(mode, width_hz, pitch_hz):
    """(low, high) of the receive passband in Hz from the dial, as the display
    shows it. width_hz is the radio's FW; pitch_hz is the CW center."""
    w = width_hz or 0
    p = pitch_hz or 0
    if mode == MODE_LSB:
        return (-w, 0)
    if mode == MODE_CW:
        return (p - w / 2, p + w / 2)
    if mode == MODE_CWR:
        return (-p - w / 2, -p + w / 2)
    if mode == MODE_AM:
        return (-w / 2, w / 2)
    return (0, w)                                   # USB and DIGI


def tune_shift(mode, cw_offset_hz):
    """Where a signal on the dial frequency appears, in Hz from the dial."""
    if mode == MODE_CW:
        return cw_offset_hz or 0
    if mode == MODE_CWR:
        return -(cw_offset_hz or 0)
    return 0


def click_to_dial(dial_hz, axis_hz, mode, cw_offset_hz, step=10):
    """The dial frequency that puts the signal clicked at axis_hz (Hz from the
    dial) where the radio expects it, rounded to step Hz."""
    new = dial_hz + axis_hz - tune_shift(mode, cw_offset_hz)
    return int(round(new / step)) * step


def pixel_to_axis(x, width, lo, hi):
    """Hz from the dial at pixel column x."""
    return lo + (hi - lo) * (x + 0.5) / width


def axis_to_pixel(axis_hz, width, lo, hi):
    return (axis_hz - lo) / (hi - lo) * width


def ticks(dial_hz, lo, hi, width, min_px=70):
    """Frequency marks: (pixel column, label in kHz) at round absolute frequencies."""
    span = hi - lo
    step = next((s for s in (100, 200, 500, 1000, 2000, 5000, 10000) if s * width / span >= min_px), 10000)
    first = int(np.ceil((dial_hz + lo) / step)) * step
    out = []
    f = first
    while f <= dial_hz + hi:
        out.append((axis_to_pixel(f - dial_hz, width, lo, hi), f"{f / 1000:.1f}"))
        f += step
    return out


class Display:
    """What the panadapter shows: a trace over a waterfall for one view. step()
    takes the frames that arrived since the last call and returns the image."""

    def __init__(self, width=640, trace_height=110, fall_height=150, view=DEFAULT_VIEW):
        self.width, self.trace_height, self.fall_height = width, trace_height, fall_height
        self.base_trace, self.base_fall = trace_height, fall_height
        self.view = view
        self.rows_per_frame = 1.0              # waterfall rows each frame adds, a fraction carries over
        self.row_due = 0.0
        self.thick = 1                         # the width of the trace's lines
        self.level = AutoLevel()
        self.fall = Waterfall(width, fall_height)
        self.trace = None                      # the smoothed levels, one per column
        self.peak = None                       # the falling peaks, one per column
        self.show_peak = True
        self.seen = None                       # the dial and span the waterfall was recorded at

    def span_for(self, mode, cw_offset_hz):
        """(low, high) Hz from the dial that the display shows. The view is
        centered on the marker, where a signal on the dial frequency appears, so
        signals stay put when the mode changes or the RIT moves. Where the view
        reaches beyond the radio's capture, those columns stay empty."""
        lo, hi = view_range(self.view)
        shift = tune_shift(mode, cw_offset_hz)
        return lo + shift, hi + shift

    def _columns(self, frame, lo, hi, rit_hz):
        """A frame's level in dB for each column, and which columns the capture
        covers. The capture is centered on the receive frequency, rit_hz above
        the dial."""
        edges = np.linspace(lo, hi, self.width + 1)
        inside = np.where((edges[:-1] >= CAPTURE_LOW + rit_hz) & (edges[1:] <= CAPTURE_HIGH + rit_hz))[0]
        covered = np.zeros(self.width, dtype=bool)
        px = np.zeros(self.width, dtype=np.float32)
        if len(inside):
            a, b = inside[0], inside[-1] + 1
            covered[a:b] = True
            px[a:b] = to_pixels(frame, edges[a] - rit_hz, edges[b] - rit_hz, b - a)
        return px, covered

    def set_view(self, name):
        view_range(name)
        if name != self.view:
            self.view = name
            self.clear()

    def resize(self, width, scale=1.0):
        """Draw width columns from now on, with the heights, the line width and the
        waterfall's speed scale times their usual size (the waterfall starts again)."""
        trace, fall = round(self.base_trace * scale), round(self.base_fall * scale)
        if (width, trace, fall) != (self.width, self.trace_height, self.fall_height):
            self.width, self.trace_height, self.fall_height = width, trace, fall
            self.rows_per_frame, self.row_due = scale, 0.0
            self.thick = max(1, round(scale))
            self.fall = Waterfall(width, self.fall_height)
            self.trace = None
            self.peak = None
            self.seen = None

    def clear(self):
        self.fall.clear()
        self.trace = None
        self.peak = None

    def step(self, frames, dial_hz, mode, width_hz, pitch_hz, cw_offset_hz, smoothing=0.5, rit_hz=0):
        """Add a waterfall row for each new frame and draw. The waterfall and the
        peaks restart when the dial or the RIT moves or the view changes."""
        lo, hi = self.span_for(mode, cw_offset_hz)
        if (dial_hz, rit_hz, lo, hi) != self.seen:
            self.seen = (dial_hz, rit_hz, lo, hi)
            self.fall.clear()
            self.peak = None
        for frame in frames[-MAX_ROWS:]:
            px, covered = self._columns(frame, lo, hi, rit_hz)
            levels = np.zeros(self.width)
            if covered.any():
                levels[covered] = self.level.levels(px[covered])
            self.trace = levels if self.trace is None else smoothing * self.trace + (1 - smoothing) * levels
            self.peak = levels if self.peak is None else np.maximum(levels, self.peak - PEAK_FALL)
            self.row_due += self.rows_per_frame
            while self.row_due >= 1.0:
                self.fall.push(levels)
                self.row_due -= 1.0
        trace = self.trace if self.trace is not None else np.zeros(self.width)
        band = passband_marker(mode, width_hz, pitch_hz)
        band = (band[0] + rit_hz, band[1] + rit_hz)         # the radio listens at the receive frequency
        shade = (axis_to_pixel(band[0], self.width, lo, hi), axis_to_pixel(band[1], self.width, lo, hi))
        top = trace_rgb(trace, self.trace_height, shade, self.peak if self.show_peak else None, self.thick)
        return np.vstack((top, self.fall.rgb()))

    def dial_column(self, mode, cw_offset_hz):
        """The column where a signal on the dial (transmit) frequency appears."""
        lo, hi = self.span_for(mode, cw_offset_hz)
        return axis_to_pixel(tune_shift(mode, cw_offset_hz), self.width, lo, hi)

    def rx_column(self, mode, cw_offset_hz, rit_hz=0):
        """The column where a signal on the receive frequency (the dial plus the RIT) appears."""
        lo, hi = self.span_for(mode, cw_offset_hz)
        return axis_to_pixel(tune_shift(mode, cw_offset_hz) + rit_hz, self.width, lo, hi)

    def axis_at(self, x, mode, cw_offset_hz):
        """Hz from the dial at pixel column x."""
        lo, hi = self.span_for(mode, cw_offset_hz)
        return pixel_to_axis(x, self.width, lo, hi)

    def ticks(self, dial_hz, mode, cw_offset_hz, min_px=70):
        """Frequency marks for the signals shown: a signal on the dial frequency
        is labelled with the dial frequency, in CW too."""
        lo, hi = self.span_for(mode, cw_offset_hz)
        return ticks(dial_hz - tune_shift(mode, cw_offset_hz), lo, hi, self.width, min_px)
