# qmx_panel by KB2ML

A QMX+ remote control panel for Windows: one USB-C cable to the radio, TCI
for other programs.

**Status: design and bench testing.** The first piece is the Settings > Radio menu outline. There is no operating panel yet. The plan is in
[the design study](design_studies/qmx_panel_design_study.md).

## Bench test

`tools/qmx_bench.py` answers the study's open questions about the radio.

### Set up the PC

1. Install Python 3 from python.org.
2. In this folder: `py -m pip install -r requirements.txt`
3. Connect the QMX+ by USB-C and switch it on.
4. In Windows sound settings, set the QMX recording and playback devices to
   2 channel, 48000 Hz, and turn audio enhancements off. A mono or
   "enhanced" recording device ruins I/Q.
5. Close every program that may hold the QMX serial port (WSJT-X, Log4OM,
   terminal programs).

### Run it

    py tools\qmx_bench.py --list
    py tools\qmx_bench.py
    py tools\qmx_bench.py --ref 10000
    py tools\qmx_bench.py --tx

- `--list` shows the serial ports and audio devices and changes nothing.
- With no options it checks CAT, the `Q9` switch, audio capture, CW decode and
  the headphones. It never transmits.
- `--ref KHZ` adds the I/Q position and sideband test, using a steady carrier
  you can hear, such as WWV on 10000 kHz.
- `--tx` adds the transmit tests. **Connect a dummy load first.** The script
  asks you to confirm.

The script puts the frequency, mode and I/Q setting back when it ends. It
writes `qmx_bench_log.txt` and `iq_capture.wav` to the current folder.

## Menu outline (Settings > Radio)

    py -m qmx_panel

Opens a window with the QMX menus as a collapsible outline. It starts from a
sample taken from the manual. "Read from radio" reads the real menus over the
QMX terminal port and caches them. CAT pauses while it reads. It only reads;
it changes nothing, and it never enters Hardware tests, Factory reset or
Update firmware.

Before the first real read, run the capture tool and send me the output folder:

    py tools\qmx_term_capture.py --port COM3 --shallow
    py tools\qmx_term_capture.py --port COM3

Tests (no radio needed): `py -m unittest discover -s tests`

## License

GPL-3.0. See [LICENSE](LICENSE).
