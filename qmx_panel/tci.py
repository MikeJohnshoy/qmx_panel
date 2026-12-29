"""TCI: frequency, mode, PTT and keyer speed, and receive and transmit audio, for
programs such as Log4OM, WSJT-X Improved and JTDX. No I/Q is sent.

TCI (Expert Electronics' Transceiver Control Interface, v2.0) is a WebSocket
carrying commands of the form `name:arg,arg;`. The server sends lowercase, one
command per message, and answers every set with the value in force. It
identifies as protocol ExpertSDR3 because JTDX and WSJT-X Improved key their TCI
behaviour to that name; `device` says what the radio is.

The server listens on the local machine only. It holds no serial port: it asks a
RadioLink, which is stopped only while the Terminal tab is shown. While it is not
running, clients see the last values and a set changes nothing."""
import sys
import threading
import time
from collections import deque

from . import ws
from .audio_out import AudioOut
from .bands import MAX_HZ, MIN_HZ
from .iq import IqError, _sounddevice, device_label, find_outputs
from .tci_audio import TciAudio
from .link import MODES, WPM_MAX, WPM_MIN

DEFAULT_PORT = 50001
DEVICE = "qmx"
MODE_NAMES = {1: "lsb", 2: "usb", 3: "cw", 5: "am", 6: "digu", 7: "cwr"}
MODE_CODES = {name: code for code, name in MODE_NAMES.items()}
assert set(MODE_NAMES) == set(MODES)
WAIT_FOR_RADIO = 1.0          # seconds a new client waits for the first reading
EXPECT_SECONDS = 1.5          # how long a requested value is shown before the radio's is
FIXED_OFF = ("tune", "sql_enable", "rx_nb_enable", "rx_nr_enable", "rx_anf_enable",
             "rx_anc_enable", "rx_bin_enable", "rx_apf_enable", "rx_dse_enable",
             "rx_nf_enable", "lock", "vfo_lock")


AUDIO_COMMANDS = ("audio_start", "audio_stop", "audio_samplerate", "audio_stream_sample_type",
                  "audio_stream_channels", "audio_stream_samples", "tx_stream_audio_buffering")


def qmx_tx_player(choice=""):
    """Plays transmit audio to the radio's USB sound input, on the first of the
    QMX's playback devices that opens. The player is started; out.label names the
    device and out.failures lists the ones that did not open. The device labelled
    choice is tried first."""
    sd = _sounddevice()
    failures = []
    order = find_outputs(sd)
    if choice:
        def label_of(i):
            try:
                return device_label(sd, i)
            except Exception:
                return ""
        order = sorted(order, key=lambda i: label_of(i) != choice)      # stable: the rest keep their order
    for idx in order:
        try:
            d = sd.query_devices()[idx]
            label = f"{d['name']} ({sd.query_hostapis()[d['hostapi']]['name']})"
        except Exception:
            label = f"device {idx}"
        out = AudioOut(sd=sd, device=idx, prefill_s=0.02, max_s=1.0)
        try:
            out.start()
        except IqError as e:
            failures.append(f"{label}: {e}")
            continue
        out.label, out.failures = label, failures
        return out
    raise IqError("; ".join(failures))


def tf(b):
    return "true" if b else "false"


def parse_bool(text):
    t = text.strip().lower()
    return True if t == "true" else False if t == "false" else None


def parse_int(text):
    try:
        return int(text.strip())
    except ValueError:
        return None


def split_commands(text):
    """'a:1,2;b;' -> [('a', ['1', '2']), ('b', [])], names lower case."""
    out = []
    for part in text.split(";"):
        part = part.strip()
        if not part:
            continue
        name, _, args = part.partition(":")
        out.append((name.strip().lower(), [a.strip() for a in args.split(",")] if args.strip() else []))
    return out


class TciCore:
    """The protocol, apart from the sockets: what to answer, and what changed."""

    def __init__(self, link, tx_allowed, log=lambda text: None, audio=None):
        self.link = link
        self.tx_allowed = tx_allowed         # callable: may a client key the transmitter?
        self.log = log
        self.audio = audio                   # a TciAudio, or None for no audio
        self._lock = threading.RLock()
        self.good = {"freq": None, "mode": None, "tx": False, "wpm": None, "split": False, "txfreq": None}
        self.expect = {}                     # key -> (value, deadline)
        self.published = {}
        self.tx_client = None                # who keyed the transmitter

    # ---- what the radio says
    def view(self):
        """The values to show: the radio's, or a requested value until the radio shows it."""
        with self._lock:
            st = self.link.status()
            now = time.monotonic()
            split = None if st.vfo is None else st.vfo == "S"
            seen = {"freq": st.freq, "mode": st.mode, "tx": st.tx, "wpm": st.wpm,
                    "split": split, "txfreq": st.vfo_b if split else st.freq}
            for k, v in seen.items():
                if v is not None:
                    self.good[k] = v
            v = dict(self.good)
            for k, (want, deadline) in list(self.expect.items()):
                if seen.get(k) == want or now >= deadline:
                    del self.expect[k]
                else:
                    v[k] = want
            return v

    def _expect(self, key, value):
        with self._lock:
            self.expect[key] = (value, time.monotonic() + EXPECT_SECONDS)

    def has_reading(self):
        return self.view()["freq"] is not None

    # ---- messages out
    @staticmethod
    def _freq_msgs(hz):
        return [f"vfo:0,0,{hz};", f"dds:0,{hz};"]

    def _msgs(self, key, v):
        if key == "freq":
            return self._freq_msgs(v["freq"])
        if key == "split":
            return [f"split_enable:0,{tf(v['split'])};", f"vfo:0,1,{self._channel_b(v)};"]
        if key == "txfreq":
            return [f"vfo:0,1,{v['txfreq']};"] if v["split"] else []
        if key == "mode":
            return [f"modulation:0,{MODE_NAMES.get(v['mode'], 'usb')};"]
        if key == "tx":
            return [f"trx:0,{tf(v['tx'])};"]
        if key == "wpm":
            return [f"cw_keyer_speed:{v['wpm']};", f"cw_macros_speed:{v['wpm']};"]
        return []

    @staticmethod
    def _channel_b(v):
        """What TCI's channel B reads: the transmit frequency in split, else the dial."""
        return v["txfreq"] if v["split"] and v["txfreq"] is not None else v["freq"]

    def init_burst(self):
        with self._lock:
            v = self.view()
            if v["freq"] is None:
                v["freq"] = 7_074_000
            if v["mode"] is None:
                v["mode"] = 2
            if v["wpm"] is None:
                v["wpm"] = 20
            for k in v:
                self.published.setdefault(k, v[k])
            modes = ",".join(n.upper() for n in MODE_NAMES.values())
            out = ["protocol:ExpertSDR3,2.0;", f"device:{DEVICE};", "receive_only:false;",
                   "trx_count:1;", "channel_count:1;", f"vfo_limits:{MIN_HZ},{MAX_HZ};",
                   "if_limits:-48000,48000;", f"modulations_list:{modes};",
                   "audio_samplerate:48000;", "if:0,0,0;"]
            out += self._freq_msgs(v["freq"])
            out += [f"vfo:0,1,{self._channel_b(v)};", f"modulation:0,{MODE_NAMES.get(v['mode'], 'usb')};",
                    "rx_enable:0,true;", "tx_enable:0,true;", f"trx:0,{tf(v['tx'])};",
                    "tune:0,false;", "drive:0,100;", "tune_drive:0,100;",
                    f"split_enable:0,{tf(v['split'])};", "rit_enable:0,false;", "rit_offset:0,0;",
                    "xit_enable:0,false;", "xit_offset:0,0;",
                    f"cw_macros_speed:{v['wpm']};", f"cw_keyer_speed:{v['wpm']};",
                    "start;", "ready;"]
            return out

    def poll(self):
        """Messages for every client about what changed since the last poll."""
        with self._lock:
            v = self.view()
            out = []
            for key in ("freq", "mode", "tx", "wpm", "split", "txfreq"):
                if v[key] is not None and v[key] != self.published.get(key):
                    out += self._msgs(key, v)
                    self.published[key] = v[key]
            return out

    # ---- commands in
    def handle(self, text, client=None):
        """Returns (answers for the asking client, messages for every client)."""
        mine, everyone = [], []
        with self._lock:
            for name, args in split_commands(text):
                try:
                    self._command(name, args, client, mine, everyone)
                except ValueError as e:
                    self.log(str(e))
        return mine, everyone

    def _running(self):
        return self.link.running

    def _trx0(self, args):
        return bool(args) and parse_int(args[0]) == 0

    def _echo(self, key, mine, everyone, asked_with_value):
        v = self.view()
        msgs = self._msgs(key, v)
        if asked_with_value:
            everyone += msgs
            self.published[key] = v[key]
        else:
            mine += msgs

    def _command(self, name, a, client, mine, everyone):
        if name == "start":
            mine.append("start;")
        elif name in ("vfo", "dds") and self._trx0(a):
            self._cmd_frequency(name, a, mine, everyone)
        elif name == "if" and self._trx0(a) and len(a) >= 2:
            (everyone if len(a) >= 3 else mine).append(f"if:0,{a[1]},0;")
        elif name == "modulation" and self._trx0(a):
            self._cmd_mode(a, mine, everyone)
        elif name == "trx" and self._trx0(a):
            self._cmd_trx(a, client, mine, everyone)
        elif name in ("drive", "tune_drive") and self._trx0(a):
            (everyone if len(a) >= 2 and name == "drive" else mine).append(f"{name}:0,100;")
        elif name == "split_enable":
            # Split is set on the radio or the panel; a client is told what it is.
            split = tf(self.view()["split"])
            bare = len(a) == 1 and parse_bool(a[0]) is not None
            if bare or (len(a) >= 2 and self._trx0(a)):
                everyone.append(f"split_enable:0,{split};")
            elif not a or self._trx0(a):
                mine.append(f"split_enable:0,{split};")
        elif name in ("rit_enable", "xit_enable") and self._trx0(a):
            (everyone if len(a) >= 2 else mine).append(f"{name}:0,false;")
        elif name in ("rit_offset", "xit_offset") and self._trx0(a):
            (everyone if len(a) >= 2 else mine).append(f"{name}:0,0;")
        elif name in ("cw_keyer_speed", "cw_macros_speed"):
            self._cmd_speed(name, a, mine, everyone)
        elif name in ("cw_macros_speed_up", "cw_macros_speed_down"):
            n = parse_int(a[0]) if a else None
            wpm = self.view()["wpm"]
            if n and n > 0 and wpm is not None:
                self._set_wpm(wpm + (n if name.endswith("up") else -n))
            self._echo("wpm", mine, everyone, True)
        elif name == "rx_enable" and a and parse_int(a[0]) is not None:
            mine.append(f"rx_enable:{parse_int(a[0])},{tf(parse_int(a[0]) == 0)};")
        elif name == "rx_channel_enable" and len(a) >= 2 and parse_int(a[0]) is not None:
            ch = parse_int(a[1])
            mine.append(f"rx_channel_enable:{parse_int(a[0])},{ch},{tf(parse_int(a[0]) == 0 and ch == 0)};")
        elif name in FIXED_OFF and self._trx0(a):
            (everyone if len(a) >= 2 else mine).append(f"{name}:0,false;")
        elif name in AUDIO_COMMANDS and self.audio is not None:
            mine += self.audio.command(name, a, client)
        elif name in ("audio_start", "iq_start"):
            self.log(f"{name} ignored: " + ("this version sends no I/Q" if self.audio else "no audio here"))
        # anything else is ignored, as the specification says of an unknown command

    def _apply_frequency(self, hz):
        if hz is not None and MIN_HZ <= hz <= MAX_HZ and self._running():
            self.link.set_frequency(hz)
            self._expect("freq", hz)

    def _cmd_frequency(self, name, a, mine, everyone):
        hz_now = self.view()["freq"]
        if name == "dds":
            if len(a) >= 2:
                self._apply_frequency(parse_int(a[1]))
                self._echo("freq", mine, everyone, True)
            elif hz_now is not None:
                mine.append(f"dds:0,{hz_now};")
            return
        channel = parse_int(a[1]) if len(a) >= 2 else None
        if channel is None:
            return
        read_now = self._channel_b(self.view()) if channel == 1 else hz_now
        if len(a) >= 3:                       # a set; channel B cannot be set
            if channel == 0:
                self._apply_frequency(parse_int(a[2]))
                self._echo("freq", mine, everyone, True)
            elif hz_now is not None:
                mine.append(f"vfo:0,{channel},{read_now};")
        elif hz_now is not None:
            mine.append(f"vfo:0,{channel},{read_now};")

    def _cmd_mode(self, a, mine, everyone):
        if len(a) >= 2:
            code = MODE_CODES.get(a[1].lower())
            if code and self._running():
                self.link.set_mode(code)
                self._expect("mode", code)
            self._echo("mode", mine, everyone, True)
        else:
            self._echo("mode", mine, everyone, False)

    def _cmd_trx(self, a, client, mine, everyone):
        want = parse_bool(a[1]) if len(a) >= 2 else None
        if want is None:
            self._echo("tx", mine, everyone, False)
            return
        if want and not self.tx_allowed():
            self.log("transmit refused: tick Allow transmit on the Radio tab")
        elif self._running():
            holder = self.tx_client
            if not want and holder is not None and holder is not client and self.view()["tx"]:
                self.log("unkey ignored: another client keyed the transmitter")
            else:
                self.tx_client = client if want else None
                if want:
                    self.link.set_tx(True)
                    if self.audio is not None:
                        self.audio.tx_begin(client)
                elif self.audio is not None and self.audio.tx_active():
                    self.audio.tx_finish(lambda: self.link.set_tx(False))   # after the audio has played
                else:
                    self.link.set_tx(False)
                self._expect("tx", want)
        self._echo("tx", mine, everyone, True)

    def _set_wpm(self, wpm):
        if self._running() and WPM_MIN <= wpm <= WPM_MAX:
            self.link.set_wpm(wpm)
            self._expect("wpm", wpm)

    def _cmd_speed(self, name, a, mine, everyone):
        if a:
            n = parse_int(a[0])
            if n is not None:
                self._set_wpm(n)
            self._echo("wpm", mine, everyone, True)
        else:
            wpm = self.view()["wpm"]
            if wpm is not None:
                mine.append(f"{name}:{wpm};")

    # ---- a client left
    def client_gone(self, client):
        """Unkey if this client had the transmitter."""
        with self._lock:
            if self.tx_client is client and client is not None:
                self.tx_client = None
                if self.audio is not None:
                    self.audio.tx_abort()
                if self._running():
                    self.link.set_tx(False)
                    self._expect("tx", False)
                self.log("the client that keyed the transmitter left: unkeyed")


class TciServer:
    """TciCore on a WebSocket listener, with a thread that pushes changes."""

    def __init__(self, link, tx_allowed, port=DEFAULT_PORT, bind="127.0.0.1", max_clients=4,
                 tx_player_factory=qmx_tx_player, auto_level=lambda: True):
        self.events = deque(maxlen=20)
        self.audio = TciAudio(tx_player_factory, auto_level, self._log)
        self.core = TciCore(link, tx_allowed, self._log, self.audio)
        self.link = link
        self._stop = threading.Event()
        self.server = ws.Server(bind, port, self._open, self._message, self._close, max_clients,
                                on_binary=self._binary)
        self.address = self.server.address
        self._thread = threading.Thread(target=self._push, daemon=True)
        self._thread.start()
        self._audio_thread = threading.Thread(target=self._audio_loop, daemon=True)
        self._audio_thread.start()

    def _log(self, text):
        line = f"{time.strftime('%H:%M:%S')} {text}"
        self.events.append(line)
        try:
            print("TCI:", line, file=sys.stderr, flush=True)      # the console keeps the whole list
        except Exception:
            pass

    def describe(self):
        n = len(self.server.connections())
        host, port = self.address[:2]
        base = f"TCI on {host}:{port}, {n} client{'s' if n != 1 else ''}"
        if n and not self.link.running:
            base += " (paused: the Terminal tab is using the radio)"
        listening = self.audio.clients_listening()
        if listening:
            base += f", audio to {listening}"
        last = self.events[-1] if self.events else ""
        return f"{base}   {last}".rstrip()

    def _open(self, conn):
        end = time.monotonic() + WAIT_FOR_RADIO
        while not self.core.has_reading() and time.monotonic() < end and self.link.running:
            time.sleep(0.05)
        self._log(f"client {conn.peer} connected")
        for msg in self.core.init_burst():
            conn.send_text(msg)

    def _message(self, conn, text):
        mine, everyone = self.core.handle(text, conn)
        for m in mine:
            conn.send_text(m)
        for m in everyone:
            self.server.broadcast(m)

    def _binary(self, conn, data):
        self.audio.tx_frame(conn, data)

    def _close(self, conn):
        self._log(f"client {conn.peer} left")
        self.core.client_gone(conn)
        self.audio.client_gone(conn)

    def _push(self):
        while not self._stop.wait(0.05):
            for m in self.core.poll():
                self.server.broadcast(m)

    def _audio_loop(self):
        while not self._stop.wait(0.01):
            sends, dones = self.audio.service()
            for conn, data in sends:
                try:
                    conn.send_binary(data)
                except ws.Closed:
                    pass
            for done in dones:
                done()

    def stop(self):
        self._stop.set()
        self.server.stop()
        self.core.client_gone(self.core.tx_client)
        self.audio.tx_abort()
