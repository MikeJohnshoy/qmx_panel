"""The live CAT link: one thread owns the serial port, sends the few commands
the panel is allowed to send, and polls the radio for what the display shows.

The port is held only while the link runs. A terminal session needs the port
to itself, so the window stops the link before using it."""
import re
import threading
import time
from dataclasses import dataclass, replace
from typing import Optional

import serial

from . import filters
from .radio import Cat
from .macros import cw_seconds, cw_text
from .bands import MAX_HZ, MIN_HZ

# The only commands the panel sends. No CR or LF is ever sent (a CR switches
# the port into terminal mode). MD 4, 8 and 9 are not offered: 8 starts SWR tune,
# which transmits.
MODES = {1: "LSB", 2: "USB", 3: "CW", 5: "AM", 6: "DIGI", 7: "CWR"}
WPM_MIN, WPM_MAX = 5, 60          # the panel offers these; the radio's own limits are not documented
MIC_GAIN_MIN, MIC_GAIN_MAX = 0, 80        # dB, the range the panel offers
KEYER_MODES = ("IAMBIC A", "IAMBIC B", "Ultimatic", "Straight")
# The MM sets are the CW passband, CW center, keyer mode and microphone gain (each
# applied with MU) and, on a Save, one preset or message.
ALLOWED = re.compile(r"(F[AB]\d{11}|FR[012]|MD[123567]|KS\d{3}|BU|BD|TX|RX|MU|Q9 [01]|PS0"
                     r"|RT[01]|RC|RR[45678]|R[UD]\d{3,4}"                      # RIT: on/off, clear, step, offset
                     r"|MMCW\|CW passband=(?:50|100|150|200|250|300|400|500)"
                     r"|MMCW\|CW center=\d{3}"
                     r"|MMCW\|CW Keyer\|Keyer mode=(?:IAMBIC A|IAMBIC B|Ultimatic|Straight)"
                     r"|MMSSB\|Microphone\|Gain=(?:80|[1-7]?[0-9])"
                     r"|KY [A-Z0-9 .,?/=+\-]{1,80}"                              # CW text to send
                     r"|MMPresets\|Preset (?:1[0-6]|[1-9])=\d{4,8}"
                     r"|MMMessages\|Message (?:1[0-2]|[1-9])=[A-Z0-9 .,?/=+\-]{1,50});")                             # used with fullmatch

_FA = re.compile(r"^FA(\d{11});$")
_FB = re.compile(r"^FB(\d{11});$")
_FR = re.compile(r"^FR([012]);$")
_SP = re.compile(r"^SP([01]);$")
# The radio's VFO modes, as FR sets them: VFO A, VFO B, and split (receive on A,
# transmit on B).
VFO_MODES = {"A": 0, "B": 1, "S": 2}
_MD = re.compile(r"^MD(\d);$")
_TQ = re.compile(r"^TQ([01]);$")
_SM = re.compile(r"^SM(-?\d+);$")
_KS = re.compile(r"^KS(\d{3});$")
_FW = re.compile(r"^FW(\d{4});$")
_Q9 = re.compile(r"^Q9([01]);$")
_MM = re.compile(r"^MM(\d+);$")
_TB = re.compile(r"^TB(\d)(\d\d)(.*);$", re.S)
DECODED_KEEP = 600                      # characters of decoded CW the status holds
_MM_TEXT = re.compile(r"^MM(.+);$")
_MM_VALUE = re.compile(r"^MM(.*);$", re.S)
PRESETS, MESSAGES = 16, 12               # the radio's memory slots
MESSAGE_MAX = 50
CW_LEAD = 1.2                            # seconds of CW to keep waiting in the radio
MEMORY = {"presets": ("Presets|Preset", PRESETS), "messages": ("Messages|Message", MESSAGES)}
_PC = re.compile(r"^PC(\d+);$")
_SW = re.compile(r"^SW(\d+);$")
_RR = re.compile(r"^RR(\d);$")
_RT = re.compile(r"^RT([01]);$")
_IF = re.compile(r"^IF\d{11}\s*([+-]\d{4})([01])")      # the RIT offset and status inside the IF reply

RIT_MAX = 9999                                         # Hz either way
RIT_STEPS = {8: 1, 7: 10, 6: 100, 5: 500, 4: 1000}     # RR code -> Hz

MISSES_BEFORE_RECONNECT = 5


@dataclass
class Status:
    connected: bool = False
    message: str = "starting"
    freq: Optional[int] = None          # the receive VFO's frequency (the dial)
    vfo_a: Optional[int] = None
    vfo_b: Optional[int] = None
    vfo: Optional[str] = None           # "A", "B" or "S" (split), from SP and FR
    mode: Optional[int] = None
    tx: Optional[bool] = None
    sm: Optional[int] = None            # the radio's SM reply, as a number
    sm_raw: str = ""                    # the reply as received
    power_w: Optional[float] = None     # only while transmitting
    swr: Optional[float] = None
    cw_passband: Optional[int] = None   # the CW filter's width, MM
    cw_center: Optional[int] = None     # and its center
    cw_offset: Optional[int] = None     # the CW offset, MM
    decoded: str = ""                   # the radio's decoded CW (TB), the newest DECODED_KEEP characters
    keyer_mode: Optional[str] = None    # the keyer mode, MM (one of KEYER_MODES)
    mic_gain: Optional[int] = None      # SSB microphone gain in dB, MM
    iq: Optional[bool] = None           # I/Q mode (Q9): the USB audio carries I/Q
    wpm: Optional[int] = None           # keyer speed, KS
    width_hz: Optional[int] = None      # receive filter width, FW (the radio's own, read only)
    rit_on: Optional[bool] = None       # RIT, from IF (RT if IF is not understood)
    rit_hz: Optional[int] = None        # the RIT offset, from IF
    presets: tuple = (None,) * PRESETS   # Hz; 0 = empty, None = not read yet
    messages: tuple = (None,) * MESSAGES # text; "" = empty, None = not read yet
    event: tuple = (0, "")               # (number, something to tell the operator once)
    rit_step: Optional[int] = None      # RR, the RIT step in Hz
    stamp: float = 0.0


def _num(rx, reply, scale=1.0):
    m = rx.match(reply or "")
    return int(m.group(1)) / scale if m else None


class RadioLink:
    def __init__(self, port_fn, factory=serial.Serial, interval=0.15, log_path=None):
        self.port_fn, self.factory, self.interval = port_fn, factory, interval
        self.log_path = log_path             # every command sent, and each change in what the radio answers
        self._last = {}
        self._lock = threading.Lock()
        self._status = Status()
        self._queue = []
        self._pending_freq = {}              # "A", "B" or None (receive VFO) -> Hz
        self._vfo_ops = []                   # copies and swaps to do
        self._vfo = "A"                      # the VFO mode last sent or read
        self._cw_sent = False                # CW text has been sent and not stopped
        self._cw_pending = ""                # CW text not yet handed to the radio
        self._cw_until = 0.0                 # when the radio should finish what it has
        self._cw_last = 0.0                  # when text was last handed to it
        self._memory_reads = []              # (kind, slot) still to read
        self._memory_saves = []              # (kind, slot, value) to write
        self._memory_saved = {}              # (kind, slot) -> value to check when read back
        self._events = 0
        self._pending_rit = None             # a RIT offset to set, Hz
        self._rit_relative = None            # RU and RD move the offset (True) or set it (False); not yet known (None)
        self._filter_due = True              # read the CW filter and I/Q mode at the next poll
        self._iq_restore = None              # the I/Q mode the radio had before the panel turned it on
        self._cycle = 0
        self._stop = threading.Event()
        self._thread = None
        self._power_off = False
        self.powered_off = False

    # ---- for the window
    @property
    def running(self):
        return bool(self._thread and self._thread.is_alive())

    def status(self):
        with self._lock:
            return replace(self._status)

    def start(self):
        if self.running:
            return
        self._stop.clear()
        self._power_off = False
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()

    def stop(self):
        """Stop polling, unkey the radio if it is transmitting, release the port."""
        self._stop.set()
        if self._thread:
            self._thread.join(timeout=5)
        self._thread = None
        with self._lock:
            self._status = Status(message="stopped")

    def power_off(self):
        """Unkey, put the radio's USB audio back, switch the radio off (PS0) and
        stop. Returns False if the radio still answers, or was not connected."""
        if not (self.running and self.status().connected):
            return False
        self.powered_off = False
        self._power_off = True
        self.stop()
        return self.powered_off

    def send(self, cmd):
        if not ALLOWED.fullmatch(cmd):
            raise ValueError(f"the panel does not send {cmd!r}")
        with self._lock:
            self._queue.append(cmd)

    def set_frequency(self, hz):
        """Tune the receive VFO (B in VFO B mode, otherwise A)."""
        self.set_vfo_frequency(None, hz)

    def set_vfo_frequency(self, vfo, hz):
        """Tune VFO "A" or "B" (None: the receive VFO). Latest request wins: a
        fast tuning wheel does not build a queue."""
        hz = int(hz)
        if not MIN_HZ <= hz <= MAX_HZ:
            raise ValueError(f"{hz} Hz is outside the range the panel tunes")
        if vfo not in (None, "A", "B"):
            raise ValueError(f"there is no VFO {vfo!r}")
        with self._lock:
            self._pending_freq[vfo] = hz

    def set_vfo(self, vfo):
        """VFO mode "A", "B" or "S" (split)."""
        if vfo not in VFO_MODES:
            raise ValueError(f"there is no VFO mode {vfo!r}")
        self.send(f"FR{VFO_MODES[vfo]};")
        self._filter_due = True

    def copy_vfo(self, source):
        """Copy VFO source ("A" or "B") to the other one."""
        if source not in ("A", "B"):
            raise ValueError(f"there is no VFO {source!r}")
        with self._lock:
            self._vfo_ops.append(source)

    def swap_vfos(self):
        with self._lock:
            self._vfo_ops.append("swap")

    def set_mode(self, code):
        if code not in MODES:
            raise ValueError(f"mode {code} is not offered")
        self.send(f"MD{code};")

    def set_wpm(self, wpm):
        wpm = int(wpm)
        if not WPM_MIN <= wpm <= WPM_MAX:
            raise ValueError(f"{wpm} WPM is outside {WPM_MIN} to {WPM_MAX}")
        self.send(f"KS{wpm:03d};")

    def set_cw_filter(self, passband, center):
        """Set the CW passband, then the center (the radio's list of centers
        depends on the passband), each applied with MU."""
        if not filters.valid(passband, center):
            raise ValueError(f"the QMX+ has no {passband} Hz CW filter centered on {center} Hz")
        cmds = []
        if passband != self.status().cw_passband:
            cmds += [f"MMCW|CW passband={passband};", "MU;"]
        cmds += [f"MMCW|CW center={center};", "MU;"]
        for cmd in cmds:
            self.send(cmd)
        self._filter_due = True

    def clear_decoded(self):
        self._set_status(decoded="")

    def _read_decoded(self, cat):
        """The radio's CW decoder text buffer (TB) holds 40 characters and drops
        new ones when full, so it is read every cycle in CW and CWR, and not while
        transmitting. TB only reads; it empties the radio's buffer."""
        reply = cat.query("TB;", 0.3)
        m = _TB.match(reply or "")
        if not m or not m.group(3):
            return
        self._log(f"TB -> {reply!r}")
        text = m.group(3)
        self._set_status(decoded=(self.status().decoded + text)[-DECODED_KEEP:])

    def set_keyer_mode(self, name):
        """Set the keyer mode (Iambic A or B, Ultimatic, Straight), applied with MU."""
        for mode in KEYER_MODES:
            if mode.lower() == str(name).lower():
                self.send(f"MMCW|CW Keyer|Keyer mode={mode};")
                self.send("MU;")
                self._filter_due = True
                return
        raise ValueError(f"{name!r} is not a keyer mode the QMX+ has")

    def set_mic_gain(self, db):
        """Set the radio's SSB microphone gain, applied with MU."""
        db = int(db)
        if not MIC_GAIN_MIN <= db <= MIC_GAIN_MAX:
            raise ValueError(f"mic gain {db} dB is outside {MIC_GAIN_MIN} to {MIC_GAIN_MAX}")
        self.send(f"MMSSB|Microphone|Gain={db};")
        self.send("MU;")
        self._filter_due = True

    def set_iq(self, on):
        """Switch the radio's USB audio between audio (Q9 0) and I/Q (Q9 1). The
        mode found before the first switch on is put back when the link stops."""
        on = bool(on)
        if on and self._iq_restore is None:
            was = self.status().iq
            self._iq_restore = bool(was) if was is not None else False
        self.send(f"Q9 {int(on)};")
        if not on:
            self._iq_restore = None
        self._filter_due = True

    def set_tx(self, on):
        self.send("TX;" if on else "RX;")

    def send_cw(self, text):
        """Send text as CW. This transmits: the caller checks that it may. The
        text is held here and handed to the radio a character at a time, because
        CAT has no command that empties the radio's CW buffer."""
        text = cw_text(text)
        if text:
            with self._lock:
                busy = self._cw_pending or time.monotonic() < self._cw_until
                self._cw_pending += (" " if busy else "") + text
                self._cw_sent = True

    def stop_cw(self):
        """Drop CW text not yet handed to the radio and unkey it. The radio
        finishes the character or two it already has."""
        self._drop_cw()
        self.send("RX;")
        self._cw_sent = False

    def _event(self, text):
        """Post a message for the panel to show once; the lock is held."""
        self._events += 1
        self._status.event = (self._events, text)

    def _drop_cw(self):
        with self._lock:
            self._cw_pending, self._cw_until = "", 0.0

    def _feed_cw(self, cat):
        """Top up the radio's CW buffer (KY) to CW_LEAD seconds of sending."""
        now = time.monotonic()
        with self._lock:
            pending, until, wpm = self._cw_pending, self._cw_until, self._status.wpm or 15
        if not pending:
            return
        # "KY2;" = nothing sending: with text still due, the operator's key stopped it.
        if until - now > 0.6 and now - self._cw_last > 0.05 and self._ask(cat, "KY;") == "KY2;":
            self._drop_cw()
            with self._lock:
                self._event("CW send stopped at the radio")
            return
        while True:
            with self._lock:
                pending, until = self._cw_pending, self._cw_until
                if not pending or until - time.monotonic() >= CW_LEAD:
                    return
            chunk = pending[:2] if pending.startswith(" ") else pending[:1]
            cmd = f"KY {chunk};"
            if not ALLOWED.fullmatch(cmd):
                raise ValueError(f"the panel does not send {cmd!r}")
            self._sent(cat, cmd)
            if self._refused(cat, 0.03):
                return                           # the radio's buffer is full: try next time
            with self._lock:
                if self._cw_pending != pending and not self._cw_pending.startswith(pending):
                    return                       # stopped meanwhile
                self._cw_pending = self._cw_pending[len(chunk):]
                self._cw_last = time.monotonic()
                self._cw_until = max(self._cw_last, self._cw_until) + cw_seconds(chunk, wpm)

    # ---- the radio's frequency presets and CW messages
    def read_memories(self):
        """Read every preset and message again, a few per poll."""
        with self._lock:
            waiting = set(self._memory_reads)
            self._memory_reads += [(kind, n) for kind, (_path, count) in MEMORY.items()
                                   for n in range(1, count + 1) if (kind, n) not in waiting]

    def save_preset(self, slot, hz):
        hz = int(hz)
        if not MIN_HZ <= hz <= MAX_HZ:
            raise ValueError(f"{hz} Hz is outside the range the panel tunes")
        self._save_memory("presets", slot, hz)

    def save_message(self, slot, text):
        text = cw_text(text)
        if not 1 <= len(text) <= MESSAGE_MAX:
            raise ValueError(f"a message has 1 to {MESSAGE_MAX} characters, not {len(text)}")
        self._save_memory("messages", slot, text)

    def _save_memory(self, kind, slot, value):
        if not 1 <= slot <= MEMORY[kind][1]:
            raise ValueError(f"the radio has no {kind[:-1]} {slot}")
        with self._lock:
            self._memory_saves.append((kind, slot, value))

    def _memories(self, cat, saves, reads):
        for kind, slot, value in saves:
            cmd = f"MM{MEMORY[kind][0]} {slot}={value};"
            if not ALLOWED.fullmatch(cmd):
                raise ValueError(f"the panel does not send {cmd!r}")
            self._sent(cat, cmd)
            time.sleep(0.3)                      # the radio repaints its screen
            self._sent(cat, "MU;")
            time.sleep(0.1)
            self._memory_saved[kind, slot] = value
            reads.insert(0, (kind, slot))
        for kind, slot in reads:
            m = _MM_VALUE.match(self._ask_mm(cat, f"MM{MEMORY[kind][0]} {slot};") or "")
            value = None
            if m and kind == "messages":
                value = m.group(1)
            elif m and m.group(1).strip().isdigit():
                value = int(m.group(1))
            with self._lock:
                held = list(getattr(self._status, kind))
                held[slot - 1] = value
                setattr(self._status, kind, tuple(held))
                wanted = self._memory_saved.pop((kind, slot), None)
                if wanted is not None:
                    name = f"{kind[:-1]} {slot}"
                    note = (f"saved {name} in the radio" if value == wanted else
                            f"the radio did not keep {name}: it shows {value!r}")
                    self._event(note)

    def set_rit_on(self, on):
        self.send(f"RT{int(bool(on))};")

    def clear_rit(self):
        """RC: the offset to zero and RIT off."""
        with self._lock:
            self._pending_rit = None
        self.send("RC;")

    def set_rit_step(self, hz):
        codes = {v: k for k, v in RIT_STEPS.items()}
        if hz not in codes:
            raise ValueError(f"{hz} Hz is not a RIT step (1, 10, 100, 500 or 1000)")
        self.send(f"RR{codes[hz]};")
        self._filter_due = True

    def set_rit(self, hz):
        """Set the RIT offset (turning RIT on). Latest request wins."""
        hz = int(hz)
        if abs(hz) > RIT_MAX:
            raise ValueError(f"RIT reaches {RIT_MAX} Hz either way, not {hz}")
        with self._lock:
            self._pending_rit = hz

    def _log(self, text):
        if not self.log_path:
            return
        try:
            with open(self.log_path, "a", encoding="utf-8") as f:
                f.write(f"{time.strftime('%H:%M:%S')} {text}\n")
        except OSError:
            pass

    def _ask(self, cat, cmd):
        """Query; the answer is logged when it differs from the last one."""
        reply = cat.query(cmd, 0.3)
        if self._last.get(cmd) != reply:
            self._last[cmd] = reply
            self._log(f"{cmd} -> {reply!r}")
        return reply

    def _ask_mm(self, cat, cmd):
        reply = cat.ask_mm(cmd)
        if self._last.get(cmd) != reply:
            self._last[cmd] = reply
            self._log(f"{cmd} -> {reply!r}")
        return reply

    def _sent(self, cat, cmd):
        cat.send(cmd)
        self._log(f"sent {cmd}")

    # ---- the thread
    def _set_status(self, **kw):
        with self._lock:
            for k, v in kw.items():
                setattr(self._status, k, v)
            self._status.stamp = time.monotonic()

    def _run(self):
        cat = None
        try:
            while not self._stop.is_set():
                if cat is None:
                    cat = self._connect()
                    if cat is None:
                        self._stop.wait(1.0)
                    continue
                try:
                    self._service(cat)
                except (serial.SerialException, OSError) as e:
                    self._set_status(connected=False, message=f"lost the radio: {e}")
                    self._close(cat, unkey=False)
                    cat = None
                    self._stop.wait(1.0)
                    continue
                self._stop.wait(self.interval)
        finally:
            if cat:
                self._close(cat, unkey=True)

    def _connect(self):
        port = self.port_fn()
        if not port:
            self._set_status(connected=False, message="no QMX serial port found")
            return None
        try:
            cat = Cat.open(port, self.factory)
        except (serial.SerialException, OSError) as e:
            self._set_status(connected=False, message=f"cannot open {port}: {e}")
            return None
        if not cat.alive():
            cat.close()
            self._set_status(connected=False, message=f"{port} does not answer CAT "
                             "(is the terminal open, or another program using it?)")
            return None
        self._set_status(connected=True, message=f"connected on {port}")
        self._drop_cw()                      # never carry unsent CW over to a new connection
        self.read_memories()
        return cat

    def _close(self, cat, unkey):
        sent_off = False
        try:
            # CW text may still be going out while the radio reads as receiving between characters.
            if unkey and (self.status().tx or self._cw_sent):
                self._cw_sent = False
                self._sent(cat, "RX;")
                time.sleep(0.1)
            if unkey and self._iq_restore is not None:
                self._sent(cat, f"Q9 {int(self._iq_restore)};")
                self._iq_restore = None
                time.sleep(0.15)
            if unkey and self._power_off:
                self._power_off = False
                self._sent(cat, "PS0;")
                sent_off = True
                time.sleep(1.0)
                self.powered_off = not cat.alive()
        except (serial.SerialException, OSError):
            if sent_off:                    # a radio that switches off takes its serial port with it
                self.powered_off = True
        try:
            cat.close()
        except (serial.SerialException, OSError):
            pass

    def _read_rit(self, cat):
        """(offset in Hz, on) from the IF reply; (None, on from RT) when IF is not understood."""
        m = _IF.match(self._ask(cat, "IF;") or "")
        if m:
            return int(m.group(1)), m.group(2) == "1"
        rt = _num(_RT, self._ask(cat, "RT;"))
        return None, None if rt is None else bool(rt)

    def _rit_cmd(self, cat, cmd):
        if not ALLOWED.fullmatch(cmd):
            raise ValueError(f"the panel does not send {cmd!r}")
        self._sent(cat, cmd)
        time.sleep(0.05)

    def _probe_rit(self, cat):
        """The radio's "CAT RU and RD" setting makes RU and RD either set the
        offset or move it. Two small RU steps tell which: the second one moves
        a relative offset again and leaves an absolute one where it is."""
        self._rit_cmd(cat, "RU001;")
        first, _ = self._read_rit(cat)
        self._rit_cmd(cat, "RU001;")
        second, _ = self._read_rit(cat)
        if first is None or second is None:
            return None
        if second == first + 1:
            return True
        if second == first:
            return False
        return None

    def _apply_rit(self, cat, target):
        cur, on = self._read_rit(cat)
        if cur is None:
            self._set_status(message="RIT: the radio's IF reply was not understood")
            return
        if not on:
            self._rit_cmd(cat, "RT1;")
        if self._rit_relative is None:
            self._rit_relative = self._probe_rit(cat)
            self._log(f"RU and RD move the offset: {self._rit_relative}")
            cur, _ = self._read_rit(cat)
            if self._rit_relative is None or cur is None:
                self._set_status(message="RIT: could not tell whether RU and RD set or move the offset")
                return
        amount = target - cur if self._rit_relative else target
        if self._rit_relative and amount == 0 or cur == target:
            return
        self._rit_cmd(cat, f"R{'U' if amount >= 0 else 'D'}{abs(amount):03d};")

    def _refused(self, cat, wait=0.1):
        """The radio answers "?;" to a command it cannot take, and nothing otherwise."""
        got, end = b"", time.monotonic() + wait
        while time.monotonic() < end:
            got += cat.ser.read(getattr(cat.ser, "in_waiting", 0) or 1)
        return b"?;" in got

    def _vfo_op(self, cat, op):
        """A copy or swap, from the frequencies the radio has now."""
        a = _num(_FA, self._ask(cat, "FA;"))
        b = _num(_FB, self._ask(cat, "FB;"))
        if a is None or b is None:
            self._set_status(message="the radio did not give both VFO frequencies")
            return
        writes = {"A": (("B", a),), "B": (("A", b),), "swap": (("A", b), ("B", a))}[op]
        for vfo, hz in writes:
            self._sent(cat, f"F{vfo}{int(hz):011d};")
            time.sleep(0.03)

    def _read_vfo(self, cat):
        """"S" if split is on, else the VFO used for receive."""
        if _num(_SP, self._ask(cat, "SP;")) == 1:
            return "S"
        fr = _num(_FR, self._ask(cat, "FR;"))
        return None if fr is None else {1: "B", 2: "S"}.get(int(fr), "A")

    def _service(self, cat):
        with self._lock:
            queue, self._queue = self._queue, []
            freqs, self._pending_freq = self._pending_freq, {}
            ops, self._vfo_ops = self._vfo_ops, []
            saves, self._memory_saves = self._memory_saves, []
            reads, self._memory_reads = self._memory_reads[:3], self._memory_reads[3:]
        for cmd in queue:
            self._sent(cat, cmd)
            if cmd.startswith("FR"):
                self._vfo = next(k for k, v in VFO_MODES.items() if f"FR{v};" == cmd)
            time.sleep(0.03)
        for vfo, hz in freqs.items():
            vfo = vfo or ("B" if self._vfo == "B" else "A")
            self._sent(cat, f"F{vfo}{hz:011d};")
            time.sleep(0.03)
        for op in ops:
            self._vfo_op(cat, op)
        self._feed_cw(cat)
        self._memories(cat, saves, reads)
        with self._lock:
            rit, self._pending_rit = self._pending_rit, None
        if rit is not None:
            self._apply_rit(cat, rit)
        self._cycle += 1
        if self._filter_due or self._cycle % 10 == 0:
            self._filter_due = False
            time.sleep(0.05)
            band = _num(_MM, self._ask_mm(cat, "MMCW|CW passband;"))
            center = _num(_MM, self._ask_mm(cat, "MMCW|CW center;"))
            offset = _num(_MM, self._ask_mm(cat, "MMCW|CW offset;"))
            m = _MM_TEXT.match(self._ask_mm(cat, "MMCW|CW Keyer|Keyer mode;") or "")
            keyer = next((k for k in KEYER_MODES if m and k.lower() == m.group(1).strip().lower()), None)
            mic = _num(_MM, self._ask_mm(cat, "MMSSB|Microphone|Gain;"))
            iq = _num(_Q9, self._ask(cat, "Q9;"))
            rr = _num(_RR, self._ask(cat, "RR;"))
            self._set_status(rit_step=RIT_STEPS.get(None if rr is None else int(rr)))
            self._set_status(cw_passband=None if band is None else int(band),
                             cw_center=None if center is None else int(center),
                             cw_offset=None if offset is None else int(offset),
                             keyer_mode=keyer,
                             mic_gain=None if mic is None else int(mic),
                             iq=None if iq is None else bool(iq))
        misses = 0
        freq = _num(_FA, self._ask(cat, "FA;"))
        misses += freq is None
        fb = _num(_FB, self._ask(cat, "FB;"))
        vfo = self._read_vfo(cat)
        mode = _num(_MD, self._ask(cat, "MD;"))
        tq = _num(_TQ, self._ask(cat, "TQ;"))
        sm_raw = self._ask(cat, "SM;") or ""
        wpm = _num(_KS, self._ask(cat, "KS;"))
        width = _num(_FW, self._ask(cat, "FW;"))
        rit_hz, rit_on = self._read_rit(cat)
        power = swr = None
        if tq == 1:
            power = _num(_PC, self._ask(cat, "PC;"), 10)
            swr = _num(_SW, self._ask(cat, "SW;"), 100)
        if misses:
            self._misses = getattr(self, "_misses", 0) + 1
            if self._misses >= MISSES_BEFORE_RECONNECT:
                self._misses = 0
                raise OSError("no reply to FA;")
            return
        self._misses = 0
        if tq == 0 and mode in (3, 7):
            self._read_decoded(cat)
        with self._lock:
            pending = any(c.startswith("FR") for c in self._queue)
        if vfo is not None and not pending:
            self._vfo = vfo
        vfo_a, vfo_b = int(freq), None if fb is None else int(fb)
        self._set_status(vfo_a=vfo_a, vfo_b=vfo_b, vfo=vfo,
                         freq=vfo_b if vfo == "B" and vfo_b is not None else vfo_a,
                         mode=None if mode is None else int(mode),
                         tx=None if tq is None else bool(tq), sm=_num(_SM, sm_raw),
                         sm_raw=sm_raw, power_w=power, swr=swr, connected=True,
                         wpm=None if wpm is None else int(wpm),
                         width_hz=None if width is None else int(width),
                         rit_hz=rit_hz, rit_on=rit_on,
                         message="connected")
