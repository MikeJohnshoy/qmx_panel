#!/usr/bin/env python3
"""Capture the QMX terminal menus (read-only) so qmx_panel's parser can be
checked against the real screens.

Sends only Up, Down, Ctrl-Q and Enter (on Configuration, on groups and on
sub-menus). It never types characters, and it never enters Hardware tests,
Factory reset or Update firmware. CAT (WSJT-X, Log4OM, TCI) stops answering
while it runs. Frequency, mode and I/Q are put back at the end.
Close every program that uses the QMX serial port first.

    py tools\\qmx_term_capture.py --port COM3
    py tools\\qmx_term_capture.py --port COM3 --shallow     (groups only)
"""
import argparse
import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from qmx_panel.menu_model import crawl
from qmx_panel.radio import Cat, qmx_ports
from qmx_panel.term import TermSession

NAMES = {b"\x1b[A": "UP", b"\x1b[B": "DOWN", b"\r": "ENTER", b"\x11": "CTRL-Q"}


def main():
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--port", help="CAT port, such as COM3")
    ap.add_argument("--shallow", action="store_true",
                    help="groups and their items only; do not enter sub-menus")
    args = ap.parse_args()

    port = args.port or (qmx_ports() or [None])[0]
    if not port:
        sys.exit("no QMX serial port found; use --port COMn")
    out = Path("qmx_term_capture_" + time.strftime("%Y%m%d_%H%M%S"))
    out.mkdir()
    cat = Cat.open(port)
    if not cat.alive():
        sys.exit(f"{port} does not answer CAT (ID;). Close other programs using it.")
    state = cat.save_state()
    print(f"CAT on {port}; saved {state}")
    sess = TermSession(cat.ser)
    ok = False
    try:
        sess.enter()
        print("firmware on screen:", sess.firmware())
        print("highlighted row on the main menu:", sess.highlighted())
        root = crawl(sess, 1 if args.shallow else 2, progress=lambda n: print(" ", n))
        (out / "tree.json").write_text(json.dumps(root.to_dict(), indent=1), encoding="utf-8")
        print(f"read {sum(1 for _ in root.walk())} entries")
    except Exception as e:                                     # keep what we have
        print(f"STOPPED: {type(e).__name__}: {e}")
    finally:
        try:
            ok = sess.leave()
        finally:
            with open(out / "screens.txt", "w", encoding="utf-8") as f:
                for key, lines in sess.log:
                    f.write(f"===== after {NAMES.get(key, key)}\n")
                    f.write("\n".join(lines) + "\n")
            (out / "raw.bin").write_bytes(bytes(sess.raw))
            if ok:
                cat.restore_state(state)
                print("terminal closed, CAT answers, radio settings restored")
            else:
                print("WARNING: CAT did not answer after leaving the terminal.\n"
                      "Press the radio's power knob to restart it, or reconnect USB.")
            cat.close()
    print(f"saved to {out}\\: screens.txt, raw.bin" + (", tree.json" if (out / 'tree.json').exists() else ""))


if __name__ == "__main__":
    main()
