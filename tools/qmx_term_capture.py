#!/usr/bin/env python3
"""Read the QMX menus through its terminal and save what was seen, so the
parser can be checked against the real screens.

Sends only Up, Down, Ctrl-Q and Enter (on sub-menus). It never types
characters, and never enters Hardware tests, Factory reset, Update firmware or
any row whose name suggests an action. CAT (WSJT-X, Log4OM, TCI) stops
answering while it runs. Frequency, mode and I/Q are put back at the end.
Close every program that uses the QMX serial port first.

    py tools\\qmx_term_capture.py --port COM3
"""
import argparse
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from qmx_panel.menu_reader import read_menu
from qmx_panel.radio import qmx_ports


def main():
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--port", help="CAT port, such as COM3")
    args = ap.parse_args()
    port = args.port or (qmx_ports() or [None])[0]
    if not port:
        sys.exit("no QMX serial port found; use --port COMn")
    out = Path("qmx_term_capture_" + time.strftime("%Y%m%d_%H%M%S"))
    try:
        fw, root, ok = read_menu(port, progress=lambda n: print(" ", n), log_dir=out)
    except Exception as e:
        sys.exit(f"STOPPED: {type(e).__name__}: {e}\nscreens saved to {out}\\")
    print(f"firmware {fw}; read {sum(1 for _ in root.walk())} entries")
    print("terminal closed, CAT answers, radio settings restored" if ok else
          "WARNING: CAT did not answer after leaving the terminal.\n"
          "Press the radio's power knob to restart it, or reconnect USB.")
    print(f"saved to {out}\\")


if __name__ == "__main__":
    main()
