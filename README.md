# qmx_panel by KB2ML

A QMX+ remote control panel for Windows: one USB-C cable to the radio, TCI
for other programs.

**Status: design and bench testing.** The window has a **Panel** tab (frequency,
band, mode, transmit state), a **Terminal** tab (the QMX's own terminal menus,
in a window) and a **Radio** outline tab. The Panel tab works on a QMX+
(frequency, mode, band, steps, keyer speed; the S-meter bar and RIT are untried).
TCI control (frequency, mode, PTT, keyer speed) and TCI audio work with WSJT-X on a
QMX+: FT8 decodes, and transmit (Tune and several FT8 cycles) into a dummy load with
good power. JTDX and Log4OM are untried. The I/Q panadapter and listening through
the PC speakers work on a QMX+.

## Panel tab

    py -m qmx_panel            (or: py -m qmx_panel --port COM3)

- Shows the radio's frequency, band, mode, RX/TX, an S-meter bar (the radio's `SM` reading in dB, 0 to 80) and, while
  transmitting, power and SWR. It polls the radio over CAT about 5 times a second.
- Tune a digit of the frequency display on its own: point at a digit and turn the
  mouse wheel (the digit under the pointer changes by 1, 10, 100 ... Hz and the rest
  carry), or click a digit and use the Up and Down keys (Left and Right pick another
  digit). Every place down to 1 Hz can be tuned, whatever the radio's own tune-rate
  menu enables. The + and - buttons step by the step buttons (the radio's own enabled
  VFO tune rates, read from the saved Radio-tab menu: 10 Hz, 100 Hz, 500 Hz and 1 kHz
  until it has been read), and "Go to" takes kHz or MHz.
- RIT: two smaller displays under the frequency show RX (the frequency the radio
  listens on, the VFO plus the RIT offset) and TX (the VFO). Digits on the RX
  display change the RIT offset (turning RIT on); digits on the TX display tune the
  VFO. The RIT box switches it on and off, "Clear" sets the offset to zero and RIT
  off (`RC`), and RIT - and + move the offset by the RIT step (1 Hz, 10 Hz, 100 Hz,
  500 Hz or 1 kHz, which is the radio's `RR` setting). The offset reaches 9999 Hz
  either way. The panel reads the offset and on/off state from the radio's `IF`
  reply. The radio's "CAT RU and RD" setting makes `RU` and `RD` either set the offset
  or move it; the panel finds out which the first time you change the RIT, with two
  1 Hz steps, then sends the right amounts. If it cannot read `IF` it says so and
  leaves RIT alone. The panadapter stays centered on the dial, where you transmit:
  the amber line and the frequency labels do not move when you change the RIT, and a
  carrier on the dial stays in the center. A green line marked RX shows the receive
  frequency, RIT away from the amber line, and the lighter passband band moves with
  it. (The radio's I/Q capture is really centered on the receive frequency, so the
  panel shifts the picture by the RIT to keep the dial in the middle; a wide span
  near the capture's edge may slide to stay inside it.) Clicking a signal with RIT on
  sets the RIT to it and leaves the transmit frequency alone. The audio for Listen
  and TCI follows the RIT. TCI clients still see RIT as off.
- Band and mode are drop-down lists beside the frequency. Choosing a band returns to
  the last frequency used on it, or to its FT8 frequency (160 m to 6 m). Modes: LSB,
  USB, CW, AM, DIGI, CWR.
- In CW and CWR the keyer speed (- and +, `KS`, 5 to 60 WPM, the panel's own limit),
  the keyer mode (a drop-down: Iambic A, Iambic B, Ultimatic or Straight, the radio's
  `CW Keyer` menu row, set with `MM` and `MU`; built and tested on a fake radio only,
  not yet tried on the QMX+) and a "CW filter..." button appear. The button opens the filter map: a dot for each
  of the QMX+'s 54 CW filters (passband down, center across; the table is in the design
  study). Click a dot and the window closes. The panel sets the CW passband and then
  the CW center through the radio's `MM` menu command and applies them with `MU`.
  Only those two rows can be set this way. The chosen filter stays shown beside the
  keyer speed ("Filter 300 Hz centered on 700 Hz"); in other modes that place shows
  the radio's own filter width (`FW`), read only.
- In CW and CWR a "CW decode" box under the panadapter shows the text the QMX+ decodes
  (the radio's `TB` command; the panel reads it about every cycle while receiving, since
  the radio's buffer holds 40 characters and drops more). The box keeps the newest 600
  characters; Clear empties it. The radio's own decoder must be on (the CW Decoder row
  in its CW menu); the panel does not change it. Built and tested on a fake radio only,
  not yet tried on the QMX+.
- I/Q panadapter: spectrum over waterfall from the radio's I/Q stream, on whenever
  the radio is connected (untick "I/Q panadapter" to stop it). The panel sends
  `Q9 1;` to switch the radio's USB audio to I/Q (the headphones keep their normal
  audio) and puts the old setting back when you leave the tab or close the window.
  The picture is as wide as the window. The span buttons show +-2 kHz, +-5 kHz,
  +-12 kHz (default) or "Full" (36 kHz below the dial to 12 kHz above) around the amber
  line, with finer detail in the narrow spans (2.9 Hz per bin at 2 kHz, 5.9 Hz at
  5 kHz, 11.7 Hz otherwise). The amber line is where a signal on the dial frequency
  appears: the center of the view, in every mode, so signals stay put when the mode
  changes (in CW the radio puts a signal on the dial at the CW offset above it, and the
  view follows). The Full view cannot be centered (the capture reaches 36 kHz below the
  dial but only 12 kHz above) and in CW the 12 kHz view keeps the dial's place, so the
  line sits right of center there. The lighter band is the receive passband. Click a
  signal to tune to it. This needs the `sounddevice` package and the QMX recording
  device at 2 channels, 48000 Hz.
- Listen (from I/Q): tick "Listen" to hear the receive audio on a PC sound device
  (speakers or headphones; the list leaves out the QMX itself). qmx_panel makes the
  audio from the I/Q stream itself: USB, LSB, CW, CWR, AM or DIGI as the radio's mode
  says, with a filter that follows the radio's own width (`FW`) and, in CW, its CW
  center. In DIGI the audio is always 300 to 3000 Hz, which suits FT8. AGC is on by
  default; the volume slider is -20 to +90 dB. With AGC on it sets the speaker volume
  only; with AGC off it is a fixed gain for the speakers and for TCI audio alike. The
  audio is muted while the radio transmits. The radio's own headphone audio keeps
  playing, so turn one of them down. This is also the audio TCI clients receive.
- The Radio tab is greyed out until it is finished; start with `--radio-tab` to use it.
  The Terminal tab stays.
- "Allow transmit" must be ticked before the TX button works. Leaving the tab,
  closing the window or unticking it sends RX.
- The panel sends only `FA`, `MD`, `KS`, `BU`, `BD`, `TX`, `RX`, `MU`, `Q9 0;`, `Q9 1;`, the RIT commands `RT`, `RC`, `RR`, `RU` and `RD`, and `MM` sets of the CW passband and CW center.
- The Panel tab holds the serial port only while it is shown. Choosing the
  Terminal or Radio tab releases the port so they can use it.

## TCI control

The Panel tab runs a TCI server (Expert Electronics' Transceiver Control
Interface) so that Log4OM, WSJT-X Improved and JTDX can read and set the
frequency and mode and key the transmitter. Nothing to switch on: it starts with
the program on `127.0.0.1:50001`, this computer only. `--tci-port N` changes the
port (0 turns TCI off); `--tci-bind ADDRESS` changes where it listens (there is no
password, so use a trusted network only).

- **Audio:** turn on "Use TCI audio" in the client. The panel switches the radio
  into I/Q mode when a client starts audio, demodulates it with the Panadapter's
  filter (the radio's CW passband; 300 to 3000 Hz in DIGI), and sends 48 kHz audio to
  the client (the client may ask for 8, 12 or 24 kHz, 1 or 2 channels, int16/24/32
  or float32). The client's transmit audio goes to the QMX's USB sound input at
  full scale. The radio's own power setting sets the power.
- **Auto TX audio level** (next to the TX button, on by default): the QMX+ in DIGI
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
  TX button on the Panel tab only keys the radio and sends no audio, so in DIGI it
  gives 0 W by itself. Use Tune in WSJT-X to test.
- **Not in audio mode:** with TCI audio on, the radio stays in I/Q mode, so the
  panadapter is available. Its headphone audio stays normal.
- **WSJT-X Improved or JTDX:** Settings, Radio: Rig "TCI Client RX1" (the exact
  name depends on the version), network server `127.0.0.1:50001`, PTT method CAT,
  Mode Data/Pkt (the program then selects DIGU, which is the QMX's DIGI mode).
- **Log4OM:** its TCI radio interface, host `127.0.0.1`, port 50001.
- **Transmit** from a client works only while "Allow transmit" is ticked on the
  Panel tab; otherwise the client is told `trx:0,false;`. When the client that
  keyed the transmitter disconnects, the panel unkeys.
- **The Panel tab must be showing.** TCI needs the serial port, which the Panel
  tab holds only while it is shown. With the Terminal or Radio tab open, clients
  stay connected, see the last values, and cannot change anything.
- **What it offers:** frequency (`vfo`, `dds`), mode (`modulation`: USB, LSB, CW,
  CWR, AM, DIGU), PTT (`trx`), keyer speed. Split, RIT, XIT and drive read as off or
  100, since the QMX+ has no CAT equivalent. Up to 4 clients at once.
- The panel line "TCI on ..." under the Panel tab shows the clients and the last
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
6. **WSJT-X:** "Use TCI audio" on; Tune is the easy transmit test. The Panel tab's TX
   button keys the radio without sending audio, so in DIGI it gives 0 W by itself.
7. **No receive audio:** check that the panadapter's I/Q is on (the panel switches
   it on when a client starts audio), that AGC is on or the volume slider is raised,
   and that the QMX capture volume is not muted.

What worked on the author's PC: playback volume 100%, 2 channel 48000 Hz, transmit
audio through DirectSound, WSJT-X on TCI audio.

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
