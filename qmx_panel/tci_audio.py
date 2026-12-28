"""TCI audio streams. No sockets in here: the server hands in each client's
messages and binary frames and gives each client the frames to send.

A binary frame is a 64-byte header of sixteen little-endian uint32 (receiver,
sample rate, sample format, codec, crc, length, type, channels, and eight
reserved), then the samples. `length` counts samples of all channels.

Receive audio is the demodulator's output (48 kHz mono) converted to each
client's rate (48, 24, 12 or 8 kHz), sample type (int16, int24, int32 or
float32) and channel count, in frames of the size the client asked for.

Transmit audio is pulled: while a client holds the transmitter the server sends
TX_CHRONO frames, each asking for 1024 stereo frames, and the client answers each
with a TX audio frame. The left channel is played to the radio's USB sound input,
at full scale if "auto level" is on (the QMX+ keys its PA in DIGI only when the
audio peaks near full scale)."""
import struct
import threading
import time
from collections import deque

import numpy as np

from .iq import IqError

HEADER_BYTES = 64
INT16, INT24, INT32, FLOAT32 = 0, 1, 2, 3
FORMAT_NAMES = ("int16", "int24", "int32", "float32")
IQ_STREAM, RX_AUDIO, TX_AUDIO, TX_CHRONO, LINE_OUT = 0, 1, 2, 3, 4
CHRONO_FRAMES = 1024
RATES = (8000, 12000, 24000, 48000)
SAMPLES_MIN, SAMPLES_MAX = 64, 4096
BUFFERING_MIN, BUFFERING_MAX = 50, 500
MIN_AHEAD_MS = 250                    # WSJT-X has answered a request 150 to 195 ms late
CHRONO_TIMEOUT_S = 0.3                # requests unanswered this long are forgotten
CHRONOS_PER_SERVICE = 8
DRAIN_TIMEOUT_S = 1.0                 # the longest the transmitter stays keyed after the client unkeys
TX_FULL_SCALE = 0.98
MAX_RX_BACKLOG_S = 1.0


def default_samples(rate):
    return {8000: 256, 12000: 512, 24000: 1024}.get(rate, 2048)


def pack_header(rate, fmt, length, kind, channels, receiver=0):
    return struct.pack("<16I", receiver, rate, fmt, 0, 0, length, kind, channels, *([0] * 8))


def parse_header(data):
    """dict of the header fields, or None if data is too short."""
    if len(data) < HEADER_BYTES:
        return None
    v = struct.unpack("<16I", bytes(data[:HEADER_BYTES]))
    return {"receiver": v[0], "rate": v[1], "format": v[2], "length": v[5], "type": v[6], "channels": v[7]}


def encode(x, fmt):
    x = np.clip(np.asarray(x, dtype=np.float32), -1.0, 1.0)
    if fmt == INT16:
        return np.round(x * 32767).astype("<i2").tobytes()
    if fmt == INT24:
        v = np.round(x * 8388607).astype("<i4")
        return v.view(np.uint8).reshape(-1, 4)[:, :3].tobytes()
    if fmt == INT32:
        return np.round(x.astype(np.float64) * 2147483647).astype("<i4").tobytes()
    return x.astype("<f4").tobytes()


def sample_bytes(fmt):
    return {INT16: 2, INT24: 3, INT32: 4}.get(fmt, 4)


def decode(payload, fmt, count):
    """Up to count samples as float32 in -1..1 (fewer if the payload is short)."""
    size = sample_bytes(fmt)
    count = min(count, len(payload) // size)
    raw = bytes(payload[:count * size])
    if fmt == INT16:
        return np.frombuffer(raw, "<i2").astype(np.float32) / 32768.0
    if fmt == INT24:
        b = np.frombuffer(raw, np.uint8).reshape(-1, 3)
        v = (b[:, 0].astype(np.int32) | b[:, 1].astype(np.int32) << 8 | b[:, 2].astype(np.int32) << 16)
        v = np.where(v >= 1 << 23, v - (1 << 24), v)
        return (v / 8388608.0).astype(np.float32)
    if fmt == INT32:
        return (np.frombuffer(raw, "<i4").astype(np.float64) / 2147483648.0).astype(np.float32)
    x = np.frombuffer(raw, "<f4").astype(np.float32)
    return np.where(np.isfinite(x), x, 0.0).astype(np.float32)


class Decimator:
    """Lowers the 48 kHz rate by an integer factor (2, 4 or 6) with a windowed-sinc
    lowpass, on a stream in blocks of any size."""

    def __init__(self, factor, rate_in=48000, taps=191):
        self.factor = factor
        cutoff = 0.42 * rate_in / factor
        k = np.arange(taps) - (taps - 1) / 2
        h = (2 * cutoff / rate_in) * np.sinc(2 * cutoff * k / rate_in) * np.kaiser(taps, 6.0)
        self.taps = (h / np.sum(h)).astype(np.float32)
        self._tail = np.zeros(taps - 1, dtype=np.float32)
        self._offset = 0

    def process(self, x):
        z = np.concatenate((self._tail, np.asarray(x, dtype=np.float32)))
        full = np.convolve(z, self.taps, mode="valid")
        idx = np.arange(self._offset, len(full), self.factor)
        self._offset = (idx[-1] + self.factor - len(full)) if len(idx) else self._offset - len(full)
        self._tail = z[len(z) - (len(self.taps) - 1):]
        return full[idx].astype(np.float32)


class ClientStream:
    """One client's audio settings and the receive audio waiting to be framed."""

    def __init__(self):
        self.rate = 48000
        self.fmt = FLOAT32
        self.channels = 2
        self.samples = 0                  # 0: the default for the rate
        self.buffering_ms = BUFFERING_MIN
        self.on = False
        self._dec = None
        self._pend = np.zeros(0, dtype=np.float32)
        self.sent = 0

    def samples_shown(self):
        return self.samples or default_samples(self.rate)

    def reset(self):
        factor = 48000 // self.rate
        self._dec = Decimator(factor) if factor > 1 else None
        self._pend = np.zeros(0, dtype=np.float32)

    def feed(self, audio48):
        """Frames (bytes) made from 48 kHz mono float audio."""
        if not self.on:
            return []
        x = self._dec.process(audio48) if self._dec else np.asarray(audio48, dtype=np.float32)
        self._pend = np.concatenate((self._pend, x))
        n = max(1, self.samples_shown() // self.channels)
        out = []
        while len(self._pend) >= n:
            mono, self._pend = self._pend[:n], self._pend[n:]
            inter = np.repeat(mono, self.channels) if self.channels > 1 else mono
            out.append(pack_header(self.rate, self.fmt, len(inter), RX_AUDIO, self.channels)
                       + encode(inter, self.fmt))
            self.sent += 1
        return out


class TxLevel:
    """Scales transmit audio so its peak is full scale. The peak is remembered
    and decays slowly, so a constant-envelope signal such as FT8 keeps one gain."""

    def __init__(self, max_gain_db=40.0, decay=0.995):
        self.peak = 0.0
        self.decay = decay
        self.max_gain = 10 ** (max_gain_db / 20)

    def reset(self):
        self.peak = 0.0

    def process(self, x):
        if not len(x):
            return x
        self.peak = max(self.peak * self.decay, float(np.max(np.abs(x))))
        if self.peak < 1e-4:
            return x
        return np.clip(x * min(TX_FULL_SCALE / self.peak, self.max_gain), -1.0, 1.0).astype(np.float32)


class TciAudio:
    """The audio side of the TCI server. Threads: clients' reader threads call
    command(), tx_frame() and the tx_* methods; the audio loop calls service(); the
    demodulator's thread calls push_rx()."""

    def __init__(self, tx_player_factory, auto_level=lambda: True, log=lambda text: None):
        self.tx_player_factory = tx_player_factory
        self.auto_level = auto_level
        self.log = log
        self.streams = {}                  # connection -> ClientStream
        self.epoch = 0                     # counts audio_start commands
        self._lock = threading.RLock()
        self._rx = deque()
        self._rx_len = 0
        self.tx_conn = None
        self.player = None
        self.level = TxLevel()
        self._outstanding = 0
        self._last_chrono = 0.0
        self._drain = None                 # (deadline, done) while the transmission ends
        self.tx_stats = {"frames": 0, "dry": 0}

    # ---- settings from a client
    def _stream(self, conn):
        s = self.streams.get(conn)
        if s is None:
            s = self.streams[conn] = ClientStream()
        return s

    def command(self, name, a, conn):
        """Answer an audio command: the messages for this client only."""
        with self._lock:
            s = self._stream(conn)
            if name in ("audio_start", "audio_stop"):
                s.on = name == "audio_start"
                s.reset()
                if s.on:
                    self.epoch += 1
                    self.log("TCI audio started for a client")
                return [f"{name}:0;"]
            if name == "audio_samplerate":
                try:
                    v = int(a[0])
                except (IndexError, ValueError):
                    v = 0
                if v in RATES:
                    s.rate = v
                    s.reset()
                return [f"audio_samplerate:{s.rate};"]
            if name == "audio_stream_sample_type":
                want = a[0].strip().lower() if a else ""
                if want in FORMAT_NAMES:
                    s.fmt = FORMAT_NAMES.index(want)
                    s.reset()
                return [f"audio_stream_sample_type:{FORMAT_NAMES[s.fmt]};"]
            if name == "audio_stream_channels":
                try:
                    v = int(a[0])
                except (IndexError, ValueError):
                    v = 0
                if v in (1, 2):
                    s.channels = v
                    s.reset()
                return [f"audio_stream_channels:{s.channels};"]
            if name == "audio_stream_samples":
                try:
                    v = int(a[0])
                except (IndexError, ValueError):
                    v = 0
                if SAMPLES_MIN <= v <= SAMPLES_MAX:
                    s.samples = v
                    s.reset()
                return [f"audio_stream_samples:{s.samples_shown()};"]
            if name == "tx_stream_audio_buffering":
                try:
                    v = int(a[0])
                except (IndexError, ValueError):
                    v = 0
                if BUFFERING_MIN <= v <= BUFFERING_MAX:
                    s.buffering_ms = v
                return [f"tx_stream_audio_buffering:{s.buffering_ms};"]
        return []

    def wants_rx(self):
        with self._lock:
            return any(s.on for s in self.streams.values())

    def clients_listening(self):
        with self._lock:
            return sum(1 for s in self.streams.values() if s.on)

    # ---- receive
    def push_rx(self, audio):
        """48 kHz mono float32 from the demodulator."""
        if not self.wants_rx():
            return
        with self._lock:
            self._rx.append(np.asarray(audio, dtype=np.float32))
            self._rx_len += len(audio)
            while self._rx_len > MAX_RX_BACKLOG_S * 48000 and len(self._rx) > 1:
                self._rx_len -= len(self._rx.popleft())

    # ---- transmit
    def tx_begin(self, conn):
        """The client conn keyed the transmitter: play its audio to the radio."""
        with self._lock:
            self._end_player()
            self.tx_conn = conn
            self._drain = None
            self._outstanding = 0
            self._last_chrono = time.monotonic()
            self.level.reset()
            self.tx_stats = {"frames": 0, "in_peak": 0.0, "out_peak": 0.0, "samples": 0, "format": None}
            try:
                self.player = self.tx_player_factory()
                self.player.start()
                for f in getattr(self.player, "failures", ()):
                    self.log(f"TX audio device did not open: {f}")
                self.log(f"TX audio goes to {getattr(self.player, 'label', 'the radio')}")
            except IqError as e:
                self.player = None
                self.log(f"no transmit audio: {e}")

    def tx_active(self):
        return self.tx_conn is not None

    def tx_finish(self, done):
        """The client unkeyed: let what was sent finish playing, then call done()."""
        with self._lock:
            if self.tx_conn is None:
                done()
                return
            self._drain = (time.monotonic() + DRAIN_TIMEOUT_S, done)

    def tx_abort(self):
        with self._lock:
            self._end_player()
            self.tx_conn = None
            self._drain = None

    def _report(self):
        st = self.tx_stats
        player = self.player
        under = getattr(player, "underruns", None)
        if st["frames"] == 0:
            self.log("TX audio: the client sent no audio frames while keyed")
        else:
            self.log(f"TX audio: {st['frames']} frames ({st['format']}), {st['samples'] / 48000:.1f} s; "
                     f"client peak {st['in_peak']:.3f}, sent to the radio peak {st['out_peak']:.3f}"
                     + (f", underruns {under}" if under is not None else ""))

    def _end_player(self):
        if self.tx_conn is not None:
            self._report()
            self.tx_conn = None
        if self.player is not None:
            try:
                self.player.stop()
            except Exception:
                pass
            self.player = None

    def tx_frame(self, conn, data):
        """A TX audio frame from a client."""
        h = parse_header(data)
        if h is None or h["type"] != TX_AUDIO:
            return
        with self._lock:
            if conn is not self.tx_conn or self._drain is not None:
                return
            if h["rate"] not in (0, 48000):
                self.log(f"TX audio at {h['rate']} Hz ignored: 48000 Hz is asked for")
                return
            fmt = h["format"] if h["format"] in (INT16, INT24, INT32, FLOAT32) else FLOAT32
            x = decode(data[HEADER_BYTES:], fmt, h["length"])
            left = x[0::2]                       # stereo is assumed (WSJT-X leaves the channels field unset); the left channel is used
            self._outstanding = max(0, self._outstanding - len(left))
            self._last_chrono = time.monotonic()
            st = self.tx_stats
            st["frames"] += 1
            st["samples"] += len(left)
            st["format"] = f"{FORMAT_NAMES[fmt]}, {h['rate']} Hz"
            if len(left):
                st["in_peak"] = max(st["in_peak"], float(np.max(np.abs(left))))
            if self.auto_level():
                left = self.level.process(left)
            if len(left):
                st["out_peak"] = max(st["out_peak"], float(np.max(np.abs(left))))
            if self.player is not None:
                self.player.write(left)

    # ---- the audio loop
    def service(self):
        """Receive frames and transmit requests to send, as ([(connection, frame)],
        [callables to run]). Called every few ms."""
        sends, dones = [], []
        with self._lock:
            blocks = list(self._rx)
            self._rx.clear()
            self._rx_len = 0
            if blocks:
                audio = np.concatenate(blocks)
                for conn, s in self.streams.items():
                    if s.on:
                        sends += [(conn, f) for f in s.feed(audio)]
            now = time.monotonic()
            if self.tx_conn is not None:
                if self._drain is None:
                    s = self.streams.get(self.tx_conn)
                    ahead = max(s.buffering_ms if s else BUFFERING_MIN, MIN_AHEAD_MS)
                    queued = self.player.queued_frames() if self.player else 0
                    if self._outstanding > 0 and now - self._last_chrono > CHRONO_TIMEOUT_S:
                        self._outstanding = 0
                        self._last_chrono = now
                    target = ahead * 48 + CHRONO_FRAMES
                    for _ in range(CHRONOS_PER_SERVICE):
                        if queued + self._outstanding >= target:
                            break
                        if self._outstanding == 0:
                            self._last_chrono = now
                        sends.append((self.tx_conn, pack_header(48000, FLOAT32, 2 * CHRONO_FRAMES, TX_CHRONO, 2)))
                        self._outstanding += CHRONO_FRAMES
                else:
                    deadline, done = self._drain
                    empty = self.player is None or self.player.queued_frames() == 0
                    if empty or now >= deadline:
                        self._end_player()
                        self.tx_conn = None
                        self._drain = None
                        dones.append(done)
        return sends, dones

    def client_gone(self, conn):
        with self._lock:
            self.streams.pop(conn, None)
            if conn is self.tx_conn:
                self._end_player()
                self.tx_conn = None
                self._drain = None
