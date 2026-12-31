# qmx_panel by KB2ML

A QMX+ remote control panel for Windows: one USB-C cable to the radio, TCI
for other programs.

**Status: design and bench testing.** The window has three tabs: **Radio** (the
radio's front panel), **Terminal** (the QMX's own terminal menus, where all its
settings are) and **Extensions** (settings the radio cannot hold, kept on the PC).

Works on a QMX+: frequency, mode, band, keyer speed and keyer mode, RIT, CW decode,
the Pwr button, the I/Q panadapter with its peak trace, listening through the PC
speakers, the saved QMX volume, and TCI control and audio with WSJT-X (FT8 decodes;
Tune and several FT8 cycles into a dummy load with good power), Log4OM over TCI,
VFO A and B, CW send and macros, and the radio's presets and messages. Not yet
checked: the transmit frequency in split. JTDX is untried.

## This branch: the window in PySide6

This branch draws the window with PySide6 (Qt). The **Radio** tab is in place and
follows the description below. The **Terminal** and **Extensions** tabs are not in
this window yet: use the `main` branch for those. What was saved on the Extensions
tab (sound devices, QMX volume, TCI settings, CW macros) is used here too, from the
same settings file. Run only one of the two at a time.

## Radio tab

    py -m pip install -r requirements.txt     (once, and after an update that adds a package)
    py -m qmx_panel                           (or: py -m qmx_panel --port COM3)

- **VFO A and B:** one large display shows the VFO you receive on, with RX and TX
  beside its name. The other VFO is on the small line under it. Click that line to
  switch to it. **VFO A**, **VFO B** and **Split** choose the radio's VFO mode, **A
  → B** and **B → A** copy a frequency, and **Swap** exchanges them. Both
  frequencies can be tuned by their digits with the wheel. In split you receive on A
  and transmit on B: the small line is amber and reads **TX B**, and clicking it does
  nothing. Band and clicks on the panadapter tune the receive VFO. RIT is greyed in
  split, where the radio ignores it. In split the panadapter is centered on VFO A
  with a green line, and an amber TX line marks VFO B when it is within the span.
- Band and mode are drop-down lists left of the frequency. The **Pwr** button at
  top right has a green lamp while the radio answers, with RX or TX under it. Press
  it and confirm to stop transmitting, shut down audio and TCI, switch the radio
  off (`PS0;`) and close the panel. CAT cannot switch the radio on again: use its
  power knob. Closing the window leaves the radio on.
- The S-meter, a bar of 16 segments for 0 to 80 dB with the radio's `SM` reading
  beside it (not calibrated), is right above the
  spectrum. Power and SWR show under the RX/TX indicator while
  transmitting. In CW and CWR the
  **CW filter...** button is at the right of the same row. The panel polls the
  radio over CAT about 5 times a second.
- Tune a digit of the frequency display on its own: point at a digit and turn the
  mouse wheel (the digit under the pointer changes by 1, 10, 100 ... Hz and the rest
  carry), or click a digit and use the Up and Down keys (Left and Right pick another
  digit). Every place down to 1 Hz can be tuned, and a click on the panadapter
  tunes to a signal.
- **Double-click the large display or the small line** for that VFO's window. **Go
  to** takes kHz or MHz: type it and press Enter. Below are the radio's 16 frequency
  presets: double-click one to load it into that VFO, or select one and **Save VFO
  A** (or **B**) **here**, which asks first. Loading or going to a frequency closes
  the window, and so does Escape, which also stops CW.
- RIT: its row is under the two frequencies. The offset in Hz is shown
  between - and +. RIT is on whenever it is not
  zero; there is no on/off box. - and + (or the mouse wheel over the offset) move it
  by the RIT step (1 Hz,
  10 Hz, 100 Hz, 500 Hz or 1 kHz, the radio's `RR` setting); a click on
  the offset sets it to zero, which is RIT off (`RC`). The offset reaches 9999 Hz either way. The panel
  reads
  it from the radio's `IF` reply. The radio's "CAT RU and RD" setting makes `RU`
  and `RD` either set the offset or move it; the panel finds out which the first
  time you change the RIT, with two 1 Hz steps. If it cannot read `IF` it says so
  and leaves RIT alone. The panadapter stays centered on the dial, where you
  transmit: the amber line and the frequency labels do not move, and a green line
  marked RX shows the receive frequency with the passband band around it. Clicking
  a signal while RIT is not zero sets the RIT to it and leaves the transmit frequency alone.
  The audio for Listen and TCI follows the RIT. TCI clients see RIT as off.
- Choosing a band returns to the last frequency used on it, or to its FT8
  frequency (160 m to 6 m). Modes: LSB, USB, CW, AM, DIGI, CWR.
- In CW and CWR the keyer speed (- and +, `KS`, 5 to 60 WPM, the panel's own limit)
  and the keyer mode (a drop-down: Iambic A, Iambic B, Ultimatic or Straight, the
  radio's `CW Keyer` menu row, set with `MM` and `MU`) are on the bottom row, beside
  **Allow transmit** and **TX**, and the **CW filter...** button is above the
  spectrum. The button opens the filter map: a dot for each of the QMX+'s 54 CW
  filters (passband down, center across; the table is in the design study). Click a
  dot and the window closes. The panel sets the CW passband and then the CW center
  through the radio's `MM` menu command and applies them with `MU`. Only those two
  rows can be set this way. The chosen filter stays shown above the spectrum
  ("Filter 300 Hz centered on 700 Hz"); in other modes that place shows the radio's
  own filter width (`FW`), read only.
- In USB and LSB a **Mic gain** control takes the keyer's place on the bottom row:
  the radio's `SSB` > `Microphone` > `Gain` row, in dB, set with `MM` and `MU` in
  1 dB steps from 0 to 80 (the panel's own range). Use - and + or the mouse wheel
  over the value. It is greyed while transmitting, and shows "- dB" if the radio
  gives no value. It acts on a microphone plugged into the radio; the panel does not
  send the PC's microphone. Not yet tried on the radio.
- In CW and CWR a "CW decode" box under the panadapter shows the text the QMX+ decodes
  (the radio's `TB` command; the panel reads it about every cycle while receiving, since
  the radio's buffer holds 40 characters and drops more). The box
  is three lines tall and keeps the newest 4000 characters: scroll back with its
  scroll bar or the mouse wheel. It follows new text only while you are at the
  bottom. Clear empties it. The radio's own decoder must be on (the CW Decoder row
  in its CW menu); the panel does not change it.
- I/Q panadapter: spectrum over waterfall from the radio's I/Q stream, on whenever
  the radio is connected. The panel sends `Q9 1;` to switch the radio's USB audio to
  I/Q (the headphones keep their normal audio) and puts the old setting back when
  you open the Terminal tab or close the window. The span buttons set the width of
  the whole picture: 5, 10 (default) or 24 kHz, with finer detail in the narrower
  ones. The amber line is where a signal on the dial frequency appears: the center
  of the view, in every mode. The darker blue **Peak** line holds each signal's peak and
  falls quickly (about 30 dB a second); untick Peak to hide it. The radio's I/Q
  reaches 12 kHz above the receive frequency, so the 24 kHz view leaves a narrow
  empty strip at the right edge in CW or with negative RIT. The lighter band is the
  receive passband. Click a signal to tune to it. With **SPOT** ticked, a click
  in CW or CWR finds the exact frequency of the signal there (searching 100 to 250 Hz
  either side, depending on the span) and tunes to it, so it is heard at your CW pitch;
  while RIT is not zero it sets the RIT instead. It needs about 2 seconds of audio since the last
  retune, and says "listening..." while it waits. With no clear signal there it tunes to
  the click. The tick is remembered. SPOT is not yet tried on the radio. This needs the `sounddevice`
  package and the QMX recording device at 2 channels, 48000 Hz.
- Listen (from I/Q): tick "Listen" to hear the receive audio on the PC sound device
  chosen on the Extensions tab (the PC's default output until you choose). qmx_panel makes the
  audio from the I/Q stream itself: USB, LSB, CW, CWR, AM or DIGI as the radio's mode
  says, with a filter that follows the radio's own width (`FW`) and, in CW, its CW
  center. In DIGI the audio is always 300 to 3000 Hz, which suits FT8. AGC is on by
  default; the volume slider is -20 to +90 dB. With AGC on it sets the speaker volume
  only; with AGC off it is a fixed gain for the speakers and for TCI audio alike. The
  audio is muted while the radio transmits. The radio's own headphone audio keeps
  playing, so turn one of them down. This is also the audio TCI clients receive.
- "Allow transmit" must be ticked before the TX button works. Opening the Terminal
  tab, closing the window or unticking it sends RX.
- The panel sends only `FA`, `MD`, `KS`, `BU`, `BD`, `TX`, `RX`, `MU`, `Q9 0;`, `Q9 1;`, the RIT commands `RT`, `RC`, `RR`, `RU` and `RD`, `FB` and `FR` (the VFOs), `KY` (CW text), `PS0` (the Pwr button) and `MM` sets of the CW passband, CW center, keyer mode and SSB mic gain, and, when you save, of one preset or message.
- Opening the Terminal tab releases the serial port for it; the panel takes it
  back when you leave.

- **CW send and macros** (CW and CWR): type a text and press Send or Enter, or
  press one of the ten macro buttons. The panel sends it with `KY`, at the keyer
  speed, so it transmits: it needs "Allow transmit". A text is at most 80
  characters: letters, digits, space and `. , ? / = + -`. The panel hands the radio
  a character or two at a time, about a second ahead, because CAT has no command
  that empties the radio's CW buffer. **Stop** or Escape drops the rest, and the
  radio finishes the second or two it has. Tapping the paddle also stops it.
- **The radio's messages** (CW and CWR): the list beside "CW send" holds the QMX's
  12 CW messages. Choose one to put it in the text box, then Send. "Save to radio..."
  stores the text box (at most 50 characters) as one of the 12; it asks before
  replacing a message.
- The panel changes one of the radio's messages or presets only on a Save button,
  and reads it back to check.

## Extensions tab

Settings are saved in `.qmx_panel\settings.json` in your home folder.

- **Windows sound:** choose the I/Q input, the transmit audio output and the Listen
  output. The first two find the QMX by themselves ("Automatic"). With "Restore
  these devices at startup" the choices come back by device name; if a saved device
  is missing the panel says so and uses the default.
- **QMX volume:** "Save this level" keeps the QMX's Windows playback volume (keep it
  at 100% to transmit). With "Restore the QMX volume level at startup" the panel
  checks it each time the radio connects and, if it differs or is muted, puts it back and says so. Only
  playback devices with QMX in their name are read or changed. This uses the
  `pycaw` package.
- **CW macros:** the label and text of each of the ten buttons, and up to eight
  fields such as `MYCALL` and `PARK`, written `{MYCALL}` in a text. A macro that
  names an empty field is not sent.
- **TCI server:** run it or not, address, port, and "Auto TX audio level".

## TCI control

A TCI server (Expert Electronics' Transceiver Control Interface) lets Log4OM,
WSJT-X Improved and JTDX read and set the frequency and mode and key the
transmitter. It starts with the program on `127.0.0.1:50001`, this computer only.
The Extensions tab changes it; `--tci-port N` and `--tci-bind ADDRESS` change it
for one run (port 0 turns TCI off). There is no password, so use a trusted network
only.

- **Audio:** turn on "Use TCI audio" in the client. The panel switches the radio
  into I/Q mode when a client starts audio, demodulates it with the Panadapter's
  filter (the radio's CW passband; 300 to 3000 Hz in DIGI), and sends 48 kHz audio to
  the client (the client may ask for 8, 12 or 24 kHz, 1 or 2 channels, int16/24/32
  or float32). The client's transmit audio goes to the QMX's USB sound input at
  full scale. The radio's own power setting sets the power.
- **Auto TX audio level** (Extensions tab, on by default): the QMX+ in DIGI
  keys its amplifier only when the audio peaks above about 80% of full scale. This
  scales the client's audio so its peaks sit near full scale. Untick it to send the
  client's level unchanged.
- **Windows volume:** set the playback volume of "Digital Audio Interface (QMX
  Transceiver)" to 100% (Sound settings, Playback, Properties, Levels). Windows
  scales the audio by that volume, and the QMX+ in DIGI keys its amplifier only
  when the audio peaks above about 80% of full scale. A volume of 25% gave 0 W
  from both the panel and the bench tool, while the TA command still gave 5.7 W.
- **Transmit audio and the transmitter** both need "Allow transmit" ticked. When a
  client unkeys, the panel lets queued audio play (up to 1 s) before it sends RX.
  Test transmit into a dummy load first.
- **Transmit audio device:** the panel plays transmit audio to the first of the QMX's
  Windows playback devices that opens (WASAPI, then DirectSound, then MME, then
  WDM-KS). The console line `TX audio goes to ...` names it. On one PC WASAPI
  would not open and DirectSound worked, with good power.
- **If you get 0 W:** the console shows `TX audio: N frames ..., client peak ...,
  sent to the radio peak ...` after each transmission. Sent to the radio about 0.98
  means the panel sent full-scale audio; then check the Windows volume above. The
  TX button on the Radio tab only keys the radio and sends no audio, so in DIGI it
  gives 0 W by itself. Use Tune in WSJT-X to test.
- **Not in audio mode:** with TCI audio on, the radio stays in I/Q mode, so the
  panadapter is available. Its headphone audio stays normal.
- **WSJT-X Improved or JTDX:** Settings, Radio: Rig "TCI Client RX1" (the exact
  name depends on the version), network server `127.0.0.1:50001`, PTT method CAT,
  Mode Data/Pkt (the program then selects DIGU, which is the QMX's DIGI mode).
- **Log4OM:** its TCI radio interface, host `127.0.0.1`, port 50001.
- **Transmit** from a client works only while "Allow transmit" is ticked on the
  Radio tab; otherwise the client is told `trx:0,false;`. When the client that
  keyed the transmitter disconnects, the panel unkeys.
- **The Terminal tab pauses TCI.** It needs the serial port. Meanwhile clients
  stay connected, see the last values, and cannot change anything.
- **What it offers:** frequency (`vfo`, `dds`: the receive VFO), mode (`modulation`:
  USB, LSB, CW, CWR, AM, DIGU), PTT (`trx`), keyer speed. In split a client is told
  `split_enable` true and reads VFO B as channel 1; it cannot change split. RIT, XIT
  and drive read as off or 100. Up to 4 clients at once.
- The panel line "TCI on ..." on the Radio and Extensions tabs shows the clients and the last
  event, for example a refused transmit.
- To check the server from another program, run maxibitx's
  `tools/tci_client.py --host 127.0.0.1` against it.

## Audio checklist (no audio, or 0 W when transmitting)

Go in this order. Each step is quick, and the first one that changes the result is
the cause.

1. **Console:** the window you started `py -m qmx_panel` in prints `TCI:` lines.
   Look for `TX audio goes to ...` (the device used), `TX audio device did not open`
   (devices that failed, with the reason) and `TX audio: ... sent to the radio peak`.
   A peak of about 0.98 means the panel sent full-scale audio.
2. **Windows volume:** Sound settings, Playback, "Digital Audio Interface (QMX
   Transceiver)", Properties, Levels: 100%. Windows scales the audio by this, and in
   DIGI the radio keys its amplifier only above about 80% of full scale.
3. **Windows format:** Properties, Advanced: 2 channel, 48000 Hz (24 bit is fine).
   Turn audio enhancements off.
4. **Bench tool, panel closed:** `py tools\qmx_bench.py --tx-only` into a dummy load.
   Power here but not from the panel points at the panel or WSJT-X settings; no power
   here points at Windows or the radio. The `TA` step should give power whatever the
   audio does.
5. **Other programs:** close anything else using the QMX sound card. The panel uses
   its input for I/Q and its output for transmit audio, and WSJT-X must use TCI
   audio, not the QMX sound card directly.
6. **WSJT-X:** "Use TCI audio" on; Tune is the easy transmit test. The Radio tab's TX
   button keys the radio without sending audio, so in DIGI it gives 0 W by itself.
7. **No receive audio:** check that the panadapter's I/Q is on (the panel switches
   it on when a client starts audio), that AGC is on or the volume slider is raised,
   and that the QMX capture volume is not muted.

What worked on the author's PC: playback volume 100%, 2 channel 48000 Hz, transmit
audio through DirectSound, WSJT-X on TCI audio.

## Terminal tab

- Open puts the radio into terminal mode (CAT stops working on that port until you
  Close). Arrow keys move, Enter selects, Ctrl-Q goes back one level, Backspace and
  typing edit values. Closing, leaving the tab, closing the window and 2 minutes
  without a key all leave the terminal and restore the frequency, mode and I/Q
  setting.
- Safety: Enter on rows that transmit (sweeps, PA mod, SSB Cal, ADC I/Q, Beacon)
  and the `t`/`p` keys on the Diagnostics screen are refused. Use a dummy load for
  any radio test you run yourself.
- The colours and fonts come from `qmx_panel/colors.py`, matching maxibitx's
  rigctl_panel.
- Checked on a real QMX+ (firmware 1_04_010).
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
- `--mm` sends only Menu Manager (`MM`) queries for the CW filter rows, MM Effect and
  Choose filters. `--mm-set` also sets CW center and CW passband through `MM` and
  puts them back, after you type SET (receive settings only; it prints what to set
  by hand if a restore fails).
- `--readings` sends only queries (`FW`, `KS`, `RT`, `TR`, `AG`, `RG`, `SM`, `IF`, `BN`,
  `SS`, `ID`) in CW, Digi and USB mode and logs the answers. It never transmits.
- `--tx-only` runs just the transmit tests, so the dummy load can stay on. The
  CW decode test needs an antenna.

The script puts the frequency, mode and I/Q setting back when it ends. It
writes `qmx_bench_log.txt` and `iq_capture.wav` to the current folder.

Tests (no radio needed): `py -m unittest discover -s tests`

## License

GPL-3.0. See [LICENSE](LICENSE).
