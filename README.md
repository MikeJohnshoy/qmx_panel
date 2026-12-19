# qmx_panel by KB2ML

QMX+ remote control panel for Windows: one USB-C cable to the radio, no hardware or software mods on the QMX+.
Your key and headphones still plug directly into the QMX+.

**qmx_panel** is:
- a gui alternative to QMX+ knob tapping and spinning
- a panadaptor and intuitive controls in all operating modes
- a TCI interface for external logging and digital communications apps of your choice
- completely 'hands off' the QMX+ receive and transmit signal processing chain

**Status: design and bench testing.** There is no panel yet. The plan is in
[the design study](docs/qmx_panel_design_study.md).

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

## Credits

- Hans Summers and everyone at QRP Labs for building the radios I wanted when I was 15 years old
- 
