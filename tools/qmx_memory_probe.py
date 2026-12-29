"""Ask the QMX how it stores its CW messages and frequency presets. Sends only
queries, so nothing in the radio changes and nothing is transmitted. Close the
panel first: one program at a time can use the serial port.

    py tools\\qmx_memory_probe.py [--port COM3]
"""
import argparse
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from qmx_panel.radio import Cat, qmx_ports  # noqa: E402

LOG = "qmx_memory_probe.txt"


def queries():
    out = ["ID;"]
    for group, item in (("Messages", "Message"), ("Presets", "Preset")):
        out += [f"MM{group}?;", f"MM{group}|0?;", f"MM{group}|0;", f"MM{group}|1;",
                f"MM{group}|{item} 1?;", f"MM{group}|{item} 1;", f"MM{group}|{item} 2;"]
    out += ["MMMessages|Interval;", "MMMessages|Repeats;"]
    return out


def ask(cat, cmd, wait=0.6):
    """Everything the radio sends back within wait seconds, screen codes included."""
    assert cmd.endswith(";") and "=" not in cmd and "\r" not in cmd and "\n" not in cmd
    cat.ser.reset_input_buffer()
    cat.send(cmd)
    got, end = b"", time.monotonic() + wait
    while time.monotonic() < end:
        got += cat.ser.read(getattr(cat.ser, "in_waiting", 0) or 1)
    return got.decode("ascii", "replace")


def main(argv=None, factory=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--port")
    args = ap.parse_args(argv)
    port = args.port or (qmx_ports() or [None])[0]
    if not port:
        sys.exit("no QMX serial port found; give it with --port COM3")
    cat = Cat.open(port, factory) if factory else Cat.open(port)
    lines = []
    try:
        if not cat.alive():
            sys.exit(f"{port} does not answer CAT (is the panel still open?)")
        for cmd in queries():
            line = f"{cmd:28} -> {ask(cat, cmd)!r}"
            print(line, flush=True)
            lines.append(line)
    finally:
        cat.close()
    Path(LOG).write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"\nwritten to {LOG}")


if __name__ == "__main__":
    main()
