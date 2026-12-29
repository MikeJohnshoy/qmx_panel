"""SPOT: the exact frequency of a CW signal near a click on the panadapter, found
in the last moments of the I/Q stream (the method is maxibitx's cw_spot.c)."""
import threading

import numpy as np

from .spectrum import DIAL_HZ, RATE

SEGMENT = RATE // 2                 # 0.5 s per transform: 2 Hz bins
SAMPLES = 3 * RATE // 2             # 1.5 s is searched: five half-overlapped segments
SETTLE = RATE // 4                  # dropped after a retune, while old audio is still arriving
MIN_DB = 10.0                       # the peak stands this far above the median
GUARD_HZ = 150                      # a stronger tone this close outside the window means no answer


class SpotBuffer:
    """The newest SAMPLES of I/Q. The capture thread adds, the window reads."""

    def __init__(self):
        self._lock = threading.Lock()
        self.clear(0)

    def clear(self, skip=SETTLE):
        with self._lock:
            self._blocks, self._count, self._skip = [], 0, skip

    def add(self, block):
        with self._lock:
            if self._skip > 0:
                self._skip -= len(block)
                return
            self._blocks.append(block[:, 0] + 1j * block[:, 1])
            self._count += len(block)
            while self._count - len(self._blocks[0]) >= SAMPLES:
                self._count -= len(self._blocks.pop(0))

    def samples(self):
        """SAMPLES complex samples, or None until there are that many."""
        with self._lock:
            if self._count < SAMPLES:
                return None
            return np.concatenate(self._blocks)[-SAMPLES:]


def find_tone(iq, around_hz, half_hz):
    """The strongest tone within half_hz of around_hz, in Hz from the dial, or None
    when there is no clear one. Keyed CW has even sidebands, so they do not move
    the peak."""
    window = np.hanning(SEGMENT)
    power = np.zeros(SEGMENT)
    for start in range(0, len(iq) - SEGMENT + 1, SEGMENT // 2):
        block = iq[start:start + SEGMENT]
        power += np.abs(np.fft.fft((block - np.mean(block)) * window)) ** 2
    per_bin = RATE / SEGMENT
    center = around_hz + DIAL_HZ
    first = int(np.ceil((center - half_hz - GUARD_HZ) / per_bin))
    last = int((center + half_hz + GUARD_HZ) / per_bin)
    near = power[np.arange(first, last + 1) % SEGMENT]
    peak = int(np.argmax(near))
    if peak in (0, len(near) - 1) or not near[peak] > np.median(near) * 10 ** (MIN_DB / 10):
        return None
    low, mid, high = 10 * np.log10(near[peak - 1:peak + 2] + 1e-30)
    bend = low - 2 * mid + high
    delta = 0.5 * (low - high) / bend if bend < 0 else 0.0
    hz = (first + peak + delta) * per_bin - DIAL_HZ
    return float(hz) if abs(hz - around_hz) <= half_hz else None
