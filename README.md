# qmx_panel by KB2ML

A QMX+ remote control panel for Windows: one USB-C cable to the radio, TCI
for other programs.

**Status: design and bench testing.** The window has a **Panel** tab (frequency,
band, mode, transmit state), a **Terminal** tab (the QMX's own terminal menus,
in a window) and a **Radio** outline tab. The Panel tab is new and untried on a
radio. There is no audio, TCI or panadapter yet.

## Panel tab

    py -m qmx_panel            (or: py -m qmx_panel --port COM3)

- Shows the radio's frequency, band, mode, RX/TX, the raw S-meter reply and, while
  transmitting, power and SWR. It polls the radio over CAT about 5 times a second.
- Tune with the mouse wheel over the frequency, the + and - buttons, or "Go to"
  (kHz or MHz). The step buttons are the radio's own enabled VFO tune rates, read
  from the saved Radio-tab menu (10 Hz, 100 Hz, 500 Hz and 1 kHz until it has been
  read). They set the tuning step. Band Up and Down use the
  radio's own band step; a band button returns to the last frequency used on that
  band, or to its FT8 frequency.
- Mode buttons: LSB, USB, CW, AM, DIGI, CWR.
- Keyer speed: - and + buttons change it one WPM at a time (`KS`; 5 to 60 WPM, the
  panel's own limit). The radio's receive filter width (`FW`) is shown beside it,
  read only. The CW passband is changed in the Terminal tab.
- "Allow transmit" must be ticked before the TX button works. Leaving the tab,
  closing the window or unticking it sends RX.
- The panel sends only `FA`, `MD`, `KS`, `BU`, `BD`, `TX` and `RX` commands.
- The Panel tab holds the serial port only while it is shown. Choosing the
  Terminal or Radio tab releases the port so they can use it.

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
- Checked on a real QMX+ (firmware 1_04_010): the Terminal tab and reading the
  Configuration menus into the Radio tab. Editing from the Radio tab is tested
  against a simulated radio and a capture of a real edit, not yet on the radio.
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
    py tools\qmx_bench.py --tx-only
    py tools\qmx_bench.py --readings

- `--list` shows the serial ports and audio devices and changes nothing.
- With no options it checks CAT, the `Q9` switch, audio capture, CW decode and
  the headphones. It never transmits.
- `--ref KHZ` adds the I/Q position and sideband test, using a steady carrier
  you can hear, such as WWV on 10000 kHz.
- `--tx` adds the transmit tests. **Connect a dummy load first.** The script
  asks you to confirm.
- `--readings` sends only queries (`FW`, `KS`, `RT`, `TR`, `AG`, `RG`, `SM`, `IF`, `BN`,
  `SS`, `ID`) in CW, Digi and USB mode and logs the answers. It never transmits.
- `--tx-only` runs just the transmit tests, so the dummy load can stay on. The
  CW decode test needs an antenna.

The script puts the frequency, mode and I/Q setting back when it ends. It
writes `qmx_bench_log.txt` and `iq_capture.wav` to the current folder.

## Terminal and Radio tabs

- **Terminal:** the radio's own terminal menus. Use it to read and change any
  setting. CAT pauses while it is open.
- **Radio:** the menus as a collapsible outline. "Read from radio" reads the
  tree (about a minute or two) and keeps it for the next start. Reading never
  changes a value and never enters Hardware tests, Factory reset, Update
  firmware or rows that look like actions.
  To change a value, double-click it and type the new one (a list value as the
  radio shows it, a number in the row's own steps). The panel steps the value
  with the arrow keys, reads it back from the radio and shows what the radio
  holds. Protection, Band config., CAT and serial settings, TCXO and other
  protected rows are read-only here; use the Terminal tab for those. Close the
  Terminal tab first.

If a read fails, the screens it saw are in `.qmx_panel\last_read` in your home
folder. The same read can be run from a prompt, and saves its screens to a new
folder in the current one:

    py tools\qmx_term_capture.py --port COM3

Tests (no radio needed): `py -m unittest discover -s tests`

## License

GPL-3.0. See [LICENSE](LICENSE).
