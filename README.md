# qmx_panel by KB2ML

A QMX+ remote control panel for Windows: one USB-C cable to the radio, TCI
for other programs.

**Status: design and bench testing.** The first piece is the Settings window:
a **Terminal** tab (the QMX's own terminal menus, in a window) and an
experimental **Radio** outline tab. There is no operating panel yet.

## Settings window

    py -m qmx_panel            (or: py -m qmx_panel --port COM3)

- Terminal tab: Open puts the radio into terminal mode (CAT stops working
  on that port until you Close). Arrow keys move, Enter selects, Ctrl-Q goes
  back one level, Backspace and typing edit values. Closing, leaving the tab,
  closing the window and 2 minutes without a key all leave the terminal and
  restore the frequency, mode and I/Q setting.
- Safety: Enter on rows that transmit (sweeps, PA mod, SSB Cal, ADC I/Q,
  Beacon) and the `t`/`p` keys on the Diagnostics screen are refused. Use a
  dummy load for any radio test you run yourself.
- The look (colours, fonts, ttk "clam" style) comes from `qmx_panel/theme.py`,
  copied from maxibitx's rigctl_panel. The rounded custom widgets were not
  ported.
- Untested on a real radio: the terminal screen layout, Ctrl-Q behaviour and
  Backspace (0x7F) are taken from the Tab5 project's measurements and a
  simulated radio. The Radio outline tab's crawler is secondary and
  unverified.
- Run the tests with `py -m unittest discover -s tests`. The plan is in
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

## Settings window (Terminal and Radio tabs)

    py -m qmx_panel

- **Terminal:** the radio's own terminal menus. Use it to read and change any
  setting. CAT pauses while it is open.
- **Radio:** the menus as a collapsible outline. "Read from radio" reads the
  tree (about a minute or two) and keeps it for the next start. It only reads:
  it never types a value and never enters Hardware tests, Factory reset,
  Update firmware or rows that look like actions.

If a read fails, the screens it saw are in `.qmx_panel\last_read` in your home
folder. The same read can be run from a prompt, and saves its screens to a new
folder in the current one:

    py tools\qmx_term_capture.py --port COM3

Tests (no radio needed): `py -m unittest discover -s tests`

## License

GPL-3.0. See [LICENSE](LICENSE).
