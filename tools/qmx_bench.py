#!/usr/bin/env python3
"""
qmx_bench.py - answer the open questions about a QMX+ on a Windows PC.

See design_studies/qmx_panel_design_study.md, "Bench questions".

It transmits only with --tx, and then only after you confirm a dummy load.
CAT commands end with ';' and must never carry CR or LF: a carriage return
puts the QMX serial port into terminal mode.
"""
import argparse
import sys
import time
import wave

try:
    import numpy as np
    import serial
    import sounddevice as sd
    from serial.tools import list_ports
except ImportError as e:
    sys.exit(f"missing module '{e.name}': py -m pip install -r requirements.txt")

QMX_VID, QMX_PID = 0x0483, 0xA34C
RATE = 48000
TONE_HZ = 1500

log_file = None


def say(text=""):
    print(text)
    if log_file:
        log_file.write(text + "\n")
        log_file.flush()


def ask(question):
    answer = input(question + " ").strip()
    if log_file:
        log_file.write(f"{question} {answer}\n")
    return answer


class Cat:
    def __init__(self, port):
        self.ser = serial.Serial()
        self.ser.port = port
        self.ser.baudrate = 38400
        self.ser.timeout = 0.05
        self.ser.write_timeout = 1.0
        self.ser.dtr = False
        self.ser.rts = False
        self.ser.open()

    def send(self, cmd):
        self.ser.write(cmd.encode("ascii"))
        self.ser.flush()

    def set(self, cmd):
        self.send(cmd)
        time.sleep(0.2)                 # the QMX echoes some writes (Q9)

    def query(self, cmd, timeout=1.0):
        """Send 'XX;' and return the reply starting with XX, or None."""
        prefix = cmd.rstrip(";")
        self.ser.reset_input_buffer()
        self.send(cmd)
        buf = ""
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            buf += self.ser.read(64).decode("ascii", "replace")
            while ";" in buf:
                reply, buf = buf.split(";", 1)
                if reply.startswith(prefix):
                    return reply + ";"
        return None

    def any_reply(self, cmd, timeout=1.0):
        """Send cmd and return the first reply of any kind (MM replies do not
        start with the command), or None."""
        self.ser.reset_input_buffer()
        self.send(cmd)
        buf = ""
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            buf += self.ser.read(64).decode("ascii", "replace")
            if ";" in buf:
                return buf.split(";", 1)[0] + ";"
        return None

    def close(self):
        self.ser.close()


def qmx_ports():
    return [p for p in list_ports.comports()
            if p.vid == QMX_VID and p.pid == QMX_PID]


def open_cat(wanted):
    names = [wanted] if wanted else sorted(p.device for p in qmx_ports())
    if not names:
        sys.exit("no QMX serial port found; try --list, then --port COMn")
    for name in names:
        try:
            cat = Cat(name)
        except serial.SerialException as e:
            say(f"  {name}: cannot open ({e})")
            continue
        reply = cat.query("ID;")
        if reply:
            say(f"  CAT on {name}: {reply}")
            return cat
        say(f"  {name}: no CAT reply")
        cat.close()
    sys.exit("no port answered ID;")


def find_audio(kind, override):
    """Index of the QMX audio device; kind is 'input' or 'output'."""
    if override is not None:
        return override
    apis = sd.query_hostapis()
    found = []
    for i, d in enumerate(sd.query_devices()):
        if "qmx" in d["name"].lower() and d[f"max_{kind}_channels"] > 0:
            wasapi = "WASAPI" in apis[d["hostapi"]]["name"]
            found.append((not wasapi, i))
    if not found:
        sys.exit(f"no QMX {kind} device found; try --list, then --in/--out N")
    return min(found)[1]


def list_everything():
    say("Serial ports:")
    for p in list_ports.comports():
        ids = f"{p.vid:04x}:{p.pid:04x}" if p.vid is not None else "----:----"
        say(f"  {p.device:8} {ids}  {p.description}")
    say("\nAudio devices:")
    apis = sd.query_hostapis()
    for i, d in enumerate(sd.query_devices()):
        say(f"  {i:3} in {d['max_input_channels']} out {d['max_output_channels']}"
            f"  {int(d['default_samplerate']):6} Hz"
            f"  [{apis[d['hostapi']]['name']}] {d['name']}")


def capture(dev, seconds):
    try:
        data = sd.rec(int(seconds * RATE), samplerate=RATE, channels=2,
                      dtype="float32", device=dev)
        sd.wait()
    except sd.PortAudioError as e:
        sys.exit(f"capture failed: {e}\n"
                 "Set the QMX recording device to 2 channel, 48000 Hz.")
    return data


def describe(data):
    rms = np.sqrt(np.mean(data.astype(float) ** 2, axis=0))
    db = 20 * np.log10(rms + 1e-12)
    same = np.allclose(data[:, 0], data[:, 1], atol=1e-6)
    say(f"  left {db[0]:6.1f} dBFS, right {db[1]:6.1f} dBFS, "
        f"channels {'IDENTICAL' if same else 'differ'}")


def peaks(data, count=6, complex_iq=True):
    """Strongest spectral peaks as (Hz, dB). I = left, Q = right."""
    x = data[:, 0] + 1j * data[:, 1] if complex_iq else data[:, 0]
    x = x - np.mean(x)
    spec = np.abs(np.fft.fft(x * np.blackman(len(x))))
    freqs = np.fft.fftfreq(len(x), 1 / RATE)
    db = 20 * np.log10(spec / len(x) + 1e-12)
    keep = np.abs(freqs) > 50
    if not complex_iq:
        keep &= freqs > 0
    db = np.where(keep, db, -999.0)
    out = []
    for _ in range(count):
        i = int(np.argmax(db))
        out.append((float(freqs[i]), float(db[i])))
        db[np.abs(freqs - freqs[i]) < 100] = -999.0
    return out


def show(found):
    for hz, db in found:
        say(f"    {hz:+9.0f} Hz  {db:7.1f} dB")


def save_wav(path, data):
    pcm = (np.clip(data, -1, 1) * 32767).astype("<i2")
    with wave.open(path, "wb") as w:
        w.setnchannels(2)
        w.setsampwidth(2)
        w.setframerate(RATE)
        w.writeframes(pcm.tobytes())


def set_iq(cat, on):
    start = time.monotonic()
    cat.send(f"Q9 {int(on)};")
    time.sleep(0.05)
    reply = cat.query("Q9;")
    took = (time.monotonic() - start) * 1000
    say(f"  Q9 {int(on)}: reply {reply} after about {took:.0f} ms")
    time.sleep(0.5)


def test_audio(cat, indev):
    say("\n== Q9 switch and capture ==")
    before = (cat.query("FA;"), cat.query("MD;"))
    for on in (0, 1):
        set_iq(cat, on)
        data = capture(indev, 3)
        describe(data)
        show(peaks(data, 4, complex_iq=bool(on)))
        if on:
            save_wav("iq_capture.wav", data)
            say("  saved iq_capture.wav")
    after = (cat.query("FA;"), cat.query("MD;"))
    say(f"  frequency and mode {'unchanged' if before == after else 'CHANGED'}"
        f" by the switch: {before} {after}")


def test_iq_position(cat, indev, ref_khz):
    say(f"\n== Where is the dial in I/Q mode? Carrier at {ref_khz} kHz ==")
    ref = int(round(ref_khz * 1000))
    set_iq(cat, 0)
    cat.set("MD2;")
    cat.set(f"FA{ref - 1000:011d};")
    time.sleep(0.5)
    say("  audio mode, dial 1000 Hz below the carrier (expect +1000):")
    show(peaks(capture(indev, 2), 3, complex_iq=False))
    set_iq(cat, 1)
    found = []
    for below in (1000, 2000):
        cat.set(f"FA{ref - below:011d};")
        time.sleep(0.5)
        say(f"  I/Q mode, USB, dial {below} Hz below the carrier:")
        found.append(peaks(capture(indev, 2), 8))
        show(found[-1][:4])
    # The carrier is the peak that moves 1 kHz when the dial does.
    moved = []
    for f1, db1 in found[0]:
        for f2, _ in found[1]:
            if abs(abs(f2 - f1) - 1000) < 40:
                moved.append((db1, f1, f2))
    if moved:
        _, f1, f2 = max(moved)
        upright = f2 > f1
        dial = f1 - 1000 if upright else f1 + 1000
        say(f"  RESULT: dial appears at {dial:+.0f} Hz; I=left, Q=right is "
            f"{'upright' if upright else 'INVERTED'}")
    else:
        say("  RESULT: no peak moved with the dial; is the carrier audible?")
    cat.set("MD3;")
    cat.set(f"FA{ref:011d};")
    time.sleep(0.5)
    say("  I/Q mode, CW, dial on the carrier:")
    show(peaks(capture(indev, 2), 3))


def test_iq_find(cat, indev):
    """Dial position and sideband from any steady signal, exact frequency unknown."""
    say("\n== Where is the dial in I/Q mode? Using any steady signal ==")
    saved_md = cat.query("MD;")
    saved_fa = cat.query("FA;")
    base = int(saved_fa[2:-1])
    cat.set("MD2;")
    runs = []
    for below in (0, 1000):
        cat.set(f"FA{base - below:011d};")
        time.sleep(0.5)
        set_iq(cat, 0)
        a = peaks(capture(indev, 2), 6, complex_iq=False)
        set_iq(cat, 1)
        i = peaks(capture(indev, 2), 8)
        say(f"  dial {below} Hz below start: audio {[round(f) for f, _ in a[:3]]}"
            f"  I/Q {[round(f) for f, _ in i[:4]]}")
        runs.append((a, i))
    (a1, i1), (a2, i2) = runs
    for fa, dba in a1:
        if not 300 < fa < 3000 or not any(abs(f - (fa + 1000)) < 40 for f, _ in a2):
            continue
        for fi, _ in i1:
            for sign, name in ((1, "upright"), (-1, "INVERTED")):
                if any(abs(f - (fi + sign * 1000)) < 40 for f, _ in i2):
                    dial = fi - sign * fa
                    say(f"  RESULT: signal tone {fa:.0f} Hz, I/Q peak {fi:+.0f} Hz")
                    say(f"  RESULT: dial at {dial:+.0f} Hz in I + jQ; "
                        f"I=left, Q=right is {name}")
                    cat.set(saved_md)
                    cat.set(saved_fa)
                    return
    say("  RESULT: no peak found that moves with the dial in both modes; "
        "use a steadier, stronger signal")
    cat.set(saved_md)
    cat.set(saved_fa)


def test_cw_decode(cat):
    say("\n== CW decode (TB;) ==")
    cat.set("MD3;")
    ask("Tune the radio to a readable CW station, then press Enter.")
    for on in (0, 1):
        set_iq(cat, on)
        text = ""
        end = time.monotonic() + 15
        while time.monotonic() < end:
            reply = cat.query("TB;")
            if reply:
                text += reply[5:-1]     # TB t nn text ;
            time.sleep(0.5)
        say(f"  I/Q {'on' if on else 'off'}: decoded {text!r}")


def test_headphones(cat):
    say("\n== QMX headphones ==")
    set_iq(cat, 1)
    ask("I/Q mode is on. Do the QMX headphones sound normal?")
    ask("Tap the paddle with practice mode on or a dummy load. Sidetone?")
    set_iq(cat, 0)


READ_ONLY = ("FW;", "KS;", "RT;", "TR;", "AG;", "RG;", "SM;", "IF;", "BN;", "SS;", "ID;")


def test_readings(cat, saved):
    """Ask the radio what it says for commands the panel may use. Only queries
    are sent (never RU, RD, RC, RR or any set), plus MD to change the mode, which
    is put back afterwards."""
    say("\n== Readings (queries only) ==")
    for mode in ("3", "6", "2"):
        cat.set(f"MD{mode};")
        time.sleep(0.3)
        say(f"  mode MD{mode}:")
        for cmd in READ_ONLY:
            say(f"    {cmd:4} -> {cat.query(cmd)!r}")
    cat.set(saved[1])


CW_MM = ("MMCW|CW passband;", "MMCW|CW center;", "MMCW|Auto-offset/tone;", "MMCW|CW offset;",
         "MMCW|Sidetone freq.;", "MMSystem config|CAT config|MM Effect;")
MM_DISCOVERY = ("MMCW|CW passband?;", "MMCW|CW center?;", "MMCW|Choose filters?;",
                "MMSystem config|CAT config|MM Effect?;")


def timed(cat, cmd, timeout=1.5):
    t0 = time.monotonic()
    reply = cat.any_reply(cmd, timeout)
    ms = (time.monotonic() - t0) * 1000
    say(f"    {cmd:46} -> {reply!r}  ({ms:.0f} ms)")
    return reply


def test_menu_manager(cat):
    """The MM command reads menu rows over CAT. Queries only."""
    say("\n== Menu Manager (MM) readings, queries only ==")
    for cmd in CW_MM + MM_DISCOVERY:
        timed(cat, cmd)
    for i in range(8):
        timed(cat, f"MMCW|Choose filters|{i};")
    for n in list(range(0, 8)) + [19, 25, 42]:
        timed(cat, f"ML{n};")


def mm_value(reply):
    """'MM300;' -> '300'"""
    return reply[2:-1] if reply and reply.startswith("MM") else None


def test_menu_manager_set(cat):
    """Sets CW center and CW passband through MM, then puts both back. Receive
    settings only; nothing transmits. If a restore fails, the values to set by
    hand are printed."""
    say("\n== Menu Manager (MM) sets: CW center and CW passband, then restored ==")
    band = mm_value(cat.any_reply("MMCW|CW passband;"))
    center = mm_value(cat.any_reply("MMCW|CW center;"))
    effect = mm_value(cat.any_reply("MMSystem config|CAT config|MM Effect;"))
    say(f"  start: passband {band}, center {center}, MM Effect {effect}")
    if not (band and center and center.isdigit()):
        say("  cannot read the start values: no set tests")
        return

    def show(label):
        say(f"  {label}:")
        for cmd in ("MMCW|CW passband;", "MMCW|CW center;", "MMCW|CW offset;", "MMCW|Sidetone freq.;",
                    "FW;", "ML25;"):
            timed(cat, cmd)

    try:
        say("  set center to its own value:")
        timed(cat, f"MMCW|CW center={center};")
        timed(cat, "MU;")
        show("after same-value set")
        other = str(int(center) + 50)
        say(f"  set center {center} -> {other}:")
        timed(cat, f"MMCW|CW center={other};")
        show("before MU")
        timed(cat, "MU;")
        show("after MU")
        other_band = "200" if band != "200" else "300"
        say(f"  set passband {band} -> {other_band}:")
        timed(cat, f"MMCW|CW passband={other_band};")
        show("before MU")
        timed(cat, "MU;")
        show("after passband change and MU")
        say("  set passband 250 (its centers are 525, 575, ... so a center such as 700 is not valid):")
        timed(cat, "MMCW|CW passband=250;")
        timed(cat, "MU;")
        show("after passband 250")
    finally:
        say("  restoring:")
        timed(cat, f"MMCW|CW passband={band};")
        timed(cat, "MU;")
        timed(cat, f"MMCW|CW center={center};")
        timed(cat, "MU;")
        show("after restore")
        now = (mm_value(cat.any_reply("MMCW|CW passband;")), mm_value(cat.any_reply("MMCW|CW center;")))
        if now != (band, center):
            say(f"  NOT RESTORED: set CW passband {band} and CW center {center} on the radio "
                f"(Terminal tab, Configuration, CW); the radio shows {now}")
        else:
            say("  restored")


def read_tx(cat):
    say(f"    TQ {cat.query('TQ;')}  PC {cat.query('PC;')}  SW {cat.query('SW;')}")


def unkey(cat):
    cat.send("TA0;")
    time.sleep(0.02)
    cat.send("RX;")
    time.sleep(0.2)


def test_tx(cat, outdev, level):
    say("\n== Transmit tests ==")
    if ask("Type DUMMY if a dummy load is connected:") != "DUMMY":
        say("  skipped")
        return
    cat.set("MD6;")
    t = np.arange(3 * RATE) / RATE
    tone = (level * np.sin(2 * np.pi * TONE_HZ * t)).astype("float32")
    stereo = np.column_stack((tone, tone))
    for on in (0, 1):
        set_iq(cat, on)
        say(f"  USB audio, I/Q {'on' if on else 'off'}:")
        try:
            cat.send("TX;")
            sd.play(stereo, RATE, device=outdev)
            time.sleep(1.5)
            read_tx(cat)
            sd.wait()
        except sd.PortAudioError as e:
            say(f"    playback failed: {e}")
            say("    Set the QMX playback device to 2 channel, 48000 Hz.")
        finally:
            sd.stop()
            unkey(cat)
        ask("    One clean tone, normal power? (y/n and notes)")
    say("  TA command, I/Q on:")
    try:
        cat.send("TX;")
        cat.send(f"TA{TONE_HZ};")
        time.sleep(1.5)
        read_tx(cat)
    finally:
        unkey(cat)
    ask("    One clean tone, normal power? (y/n and notes)")


def main():
    global log_file
    ap = argparse.ArgumentParser(description="QMX+ bench test")
    ap.add_argument("--list", action="store_true", help="list devices and exit")
    ap.add_argument("--port", help="CAT port, such as COM5")
    ap.add_argument("--in", dest="indev", type=int, help="audio input index")
    ap.add_argument("--out", dest="outdev", type=int, help="audio output index")
    ap.add_argument("--ref", type=float, help="known carrier in kHz")
    ap.add_argument("--find", action="store_true",
                    help="find the I/Q dial position using any steady signal")
    ap.add_argument("--readings", action="store_true",
                    help="only query FW, KS, RT, TR, AG, RG, SM, IF, BN, SS and ID in CW, Digi and USB")
    ap.add_argument("--mm", action="store_true",
                    help="only query the Menu Manager (MM) rows for the CW filter, MM Effect and Choose filters")
    ap.add_argument("--mm-set", action="store_true",
                    help="set CW center and CW passband through MM, then put them back (receive settings only)")
    ap.add_argument("--tx", action="store_true", help="run transmit tests")
    ap.add_argument("--tx-only", action="store_true",
                    help="run only the transmit tests (no antenna needed, no receive tests)")
    ap.add_argument("--level", type=float, default=1.0,
                    help="TX tone 0-1; DiGi keys the PA only when the tone peaks above the "
                         "radio's Rise threshold (80%% of maximum)")
    args = ap.parse_args()

    if args.list:
        list_everything()
        return
    log_file = open("qmx_bench_log.txt", "a", encoding="utf-8")
    say(f"\n==== qmx_bench {time.strftime('%Y-%m-%d %H:%M:%S')} ====")
    list_everything()
    say("\n== Connect ==")
    cat = open_cat(args.port)
    saved = None
    try:
        indev = find_audio("input", args.indev)
        outdev = find_audio("output", args.outdev)
        say(f"  audio input {indev}, output {outdev}")
        saved = (cat.query("FA;"), cat.query("MD;"), cat.query("Q9;"))
        if None in saved:
            sys.exit(f"radio did not report its state: {saved}")
        say(f"  radio state: {saved}")
        if args.mm or args.mm_set:
            test_menu_manager(cat)
            if args.mm_set:
                if ask("This changes CW center and CW passband for a moment and puts them back. Type SET to go on:") == "SET":
                    test_menu_manager_set(cat)
                else:
                    say("  skipped")
        elif args.readings:
            test_readings(cat, saved)
        elif not args.tx_only:
            test_audio(cat, indev)
            if args.ref:
                test_iq_position(cat, indev, args.ref)
                cat.set(saved[0])
            if args.find:
                test_iq_find(cat, indev)
            test_cw_decode(cat)
            test_headphones(cat)
        if args.tx or args.tx_only:
            cat.set(saved[0])
            test_tx(cat, outdev, min(max(args.level, 0.0), 1.0))
    except KeyboardInterrupt:
        say("\ninterrupted")
    finally:
        unkey(cat)
        if saved and None not in saved:
            fa, md, q9 = saved
            cat.set(md)
            cat.set(fa)
            cat.set(f"Q9 {q9[2]};")
            say("radio settings restored")
        cat.close()
        log_file.close()


if __name__ == "__main__":
    main()
