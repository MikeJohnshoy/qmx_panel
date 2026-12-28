# qmx_panel: design study

Status: 2026-12-26. The Terminal tab and the Radio tab's menu reader work on a QMX+ (firmware 1_04_010). Editing from the Radio tab works on the radio for yes/no and number values. The Panel tab (frequency, band, mode, TX state) is built and tested against a simulated radio, not yet run on the real one. Nothing else here has been built.

## 1. Goal

A Windows program that operates a QMX+ over one USB-C cable, modeled on maxibitx,
and offers TCI to other programs such as Log4OM and WSJT-X.

- Use the QMX+ for receive, transmit and keying wherever it can do the job.
- Show a panadapter.
- Phase 1: CW and FT8. Phase 2: SSB voice.
- Target firmware 1_04_010, which the repair shop calls the stable release.

## 2. The main constraint: one USB audio stream

The QMX+ USB sound card carries either its demodulated audio or raw I/Q, selected
by the CAT command `Q9`. It does not carry both. In I/Q mode the samples are not
demodulated, and the operating manual says that mode is not suitable for WSJT-X.

| | A: audio mode (`Q9 0;`) | B: I/Q mode (`Q9 1;`) |
|---|---|---|
| TCI audio (WSJT-X) | QMX audio, passed straight through | qmx_panel demodulates and filters |
| Listening | Speakers or QMX headphones | QMX headphones (normal audio, measured) |
| Display | Spectrum of the audio passband only | Panadapter, about +/-12 kHz around the dial |
| QMX filters | Used | Used for the headphones; ours for the TCI audio |
| DSP to write | Almost none | USB demodulator for digital modes, level control |

**Decided.** Support both behind one "Panadapter" switch. Build A first, because
it is small and proves CAT, audio and TCI. Then add B.

The Tab5 panadapter works in mode B all the time. It demodulates FT8 and
listening audio from the I/Q, transmits FT8 with `TA` commands instead of USB
audio, and reads the QMX's CW decoder with `TB;`. This is from reading its
source, not from running it.

The audio code has one input (the QMX) and one stage that either passes audio
through or demodulates I/Q. Everything after it (speakers, TCI) is the same.

**Rule.** The radio owns the signal path; qmx_panel owns display, control, logging
and bridging. Receive filtering, noise blanking, EQ, the keyer, TX/RX and CW decode
(`TB;`) stay in the QMX+. The exception is I/Q mode, where qmx_panel demodulates
the I/Q itself to give audio to TCI clients (WSJT-X, JTDX and other digital-mode
programs). FT8 transmit goes to the radio as USB audio in both modes, at full
scale (measured); `TA` tone commands remain a fallback.

**Full-span panadapter together with the radio's own receiver.** Measured on the
bench (2026-12-26, RX outside band ON): with `Q9 1;` the QMX headphone jack still
carries normal receive audio. So the operator can listen through the radio's own
filters, noise blanking and AGC while USB carries I/Q for the display and for the
digital-mode audio. **Decided:** no audio cable from the headphone jack to the PC;
the digital-mode audio comes from qmx_panel's demodulator.

## 3. Architecture

```
                      +------------------- qmx_panel ------------------+
                      |                                                |
 QMX+ --- USB-C ----> | audio in --> [pass | demodulate] --> speakers  |
   audio              |                       |                        |
                      |                       +-----------> TCI audio  | <--> WSJT-X
 QMX+ <-------------- | audio out <---------------------- TCI TX audio |
                      |                                                |
 QMX+ <-- COM port -> | radio.py <--- panel, TCI control               | <--> Log4OM
                      +------------------------------------------------+
```

- `radio.py` and `link.py` are the only code that talks CAT (`link.py` is the live
  polling link, `radio.py` the serial layer). The panel and TCI both go through
  them, as both control surfaces go through `radio.c` in maxibitx.
- The panel is part of the same program, so rigctld and the UDP I/Q stream are
  not needed between them. rigctld can be added later for other programs.

## 4. What the QMX+ does and what qmx_panel does

| Function | How |
|---|---|
| Frequency, mode | `FA`, `MD` (CW 3, CWR 7, DiGi 6, LSB 1, USB 2) |
| PTT | `TX;` / `RX;` |
| Paddle and straight key | Plugged into the QMX+; its keyer |
| CW macros and typed text | `KY`; speed with `KS` (get and set, `KS012;` is 12 WPM) |
| CW decode | The QMX's own decoder, read with `TB;` |
| FT8 transmit | WSJT-X audio from TCI, played into the QMX USB audio input |
| RIT | `RT` on/off, `RU` and `RD` offset (set or move it, by the "CAT RU and RD" setting), `RC` clear, `RR` step, offset and state read from `IF` |
| S-meter, power, SWR | `SM`, `PC`, `SW` |
| Volume | PC volume for the speakers; `AG` for the QMX gain (0.25 dB units, `AG0144;` is 36 dB) |

The panel follows the QMX+'s way of doing things: its own names, steps and
limits, and no controls it cannot honour. The maxibitx panel supplies the layout
only. A setting with a CAT command is a live control. A setting that exists only
in the menus (CW passband, CW center, keyer mode, sidetone volume) is edited
through the terminal path, with CAT paused. A control the radio has no
equivalent for is left out or shown read-only. Tuning steps are the radio's
enabled VFO tune rates.

Controls from rigctl_panel that probably do not carry over:

- **Power:** the CAT manual lists `PC` as a reading only.
- **CW filter width:** `FW` is listed as read-only. Filter choice may have to be
  made on the radio.
- **SPOT, AGC speed, NR, a continuous passband slider:** the QMX+ has none.
- **XIT:** no CAT command found. It could be imitated by moving `FA` on transmit.

## 4a. CW filters

The QMX+ has two CW filters (300 Hz and 500 Hz wide, each with its own list of
centers) that can be cascaded. The 54 valid passband and center pairs (passbands
None, 50, 100, 150, 200, 250, 300, 400 and 500 Hz) are:

| Passband | Centers (Hz) |
|---|---|
| 50 | 625, 675, 725, 775, 825 |
| 100 | 600, 650, 700, 750, 800, 850 |
| 150 | 575, 625, 675, 725, 775, 825, 875 |
| 200 | 550, 600, 650, 700, 750, 800, 850, 900 |
| 250 | 525, 575, 625, 675, 725, 775, 825, 875, 925 |
| 300 | 500, 550, 600, 650, 700, 750, 800, 850, 900, 950 |
| 400 | 600, 700, 800, 900 |
| 500 | 550, 650, 750, 850, 950 |

Changing the passband keeps the center if it is valid for the new passband;
otherwise the radio chooses the nearest valid one, alternating up and down. With
Auto-offset/tone YES, CW offset and sidetone follow the center. A change takes
effect at once. The radio's filters act on its own audio path (headphones), not on
the I/Q data.

Decisions:
- The Panel shows a **filter map**: passbands as rows, centers across, a dot at
  each valid pair, the current one highlighted, "Choose filters" exclusions greyed.
  A click sets the passband, then the center (the center list depends on the
  passband), then reads back the center, which the radio may have moved.
- The I/Q demodulator is not bound to the QMX's rules. By default its filter
  follows the radio's passband and center, so the headphones and the PC sound the
  same. A "free" switch lets the software filter differ (any width, any center),
  for example 3 kHz for FT8. One control, not two (2026-12-27).
- The setting route is the radio's `MM` menu command over CAT, which works on
  firmware 1_04_010: `MMCW|CW passband;` reads (`MM300;`, about 63 ms),
  `MMCW|CW center=650;` sets, and `MU;` applies (MM Effect is On demand). A set
  stored the value at once; CW offset and sidetone followed the center
  (Auto-offset/tone YES). The radio answers a set with screen-control text, not an
  `MM` reply, so the panel reads the row back. List rows are read and set by name;
  `MMCW|CW passband?;` and `MMCW|CW center?;` report list types 19 and 25. The
  Choose filters rows all read DISABLED, yet every passband could be selected, so
  the map does not grey out dots. The panel sends only `MMCW|CW passband=N;`,
  `MMCW|CW center=N;` and `MU;`. Measured on the radio: `FW` follows a passband set at once, before
  `MU;`; changing the passband from 200 to 250 with the center at 750 left the
  center at 725, the nearest valid center (the lower of two equals). `ML25` always
  lists 500 to 950 in 50 Hz steps, so it is not the list of valid centers; the
  panel uses the table above. The passband list (`ML19`) is None, 50, 100, 150,
  200, 250, 300, 400, 500. The "None" passband is not offered yet: its set syntax
  is unknown. Centers on an odd 25 Hz are accepted: the 150 Hz and 250 Hz filters
  were chosen from the map on the radio (2026-12-27). The panel says so if the radio
  ends up on a different filter than the one clicked.

## 4b. Panadapter

Built on the I/Q stream (`Q9 1;`); the panel switches the radio's I/Q mode with a
checkbox and puts the mode found at the start back when the Panel tab is left or
the window is closed. `spectrum.py` holds the arithmetic (no Tk, no audio),
`iq.py` the capture, `panadapter.py` the widget.

- **Capture:** 48 ksps complex baseband (I left, Q right). The dial is 12 kHz above
  the baseband center, so the capture covers the dial minus 36 kHz to the dial plus
  12 kHz. A 4096-point Hann FFT every 2048 samples (11.7 Hz bins, 23 frames a
  second); level in dB below a full-scale complex tone.
- **Views** (Hz around the marker, the place where a signal on the dial frequency
  appears): 2 kHz (+-2000), 5 kHz (+-5000), 12 kHz (+-12000, the widest symmetrical
  view and the default) and Full (-36000 to +12000). The view is centered on the
  marker in every mode (decided 2026-12-27), so signals stay put when the mode
  changes; at the capture's edge the view slides back inside it, so the 12 kHz and
  Full views do not move in CW (the marker sits right of center) and the 12 kHz view
  in CWR is centered. The frequency axis always runs upward to the right; it is
  not flipped for LSB. The shaded passband is drawn from the radio's `FW` width: USB
  and DIGI above the dial, LSB below, AM both sides, CW and CWR centered on the CW
  center above or below the dial.
- **CW offset:** a carrier on the dial appears at the CW offset above the dial in CW
  (measured, +12.7 kHz in the baseband) and, by the same rule, below it in CWR
  (not yet measured). The amber marker, the passband and click-to-tune use the
  radio's CW offset (`MMCW|CW offset;`). A click on a signal sets the dial so that
  signal lands on the marker; in USB, LSB, DIGI and AM it sets the dial to the
  clicked frequency (rounded to 10 Hz).
- **Display:** the trace and waterfall share one image; the color scale follows the
  median level (noise floor), slowly. The waterfall restarts when the dial or the
  span changes. Peak level (dBFS) of the capture is shown, with a warning above
  95% of full scale.
- **Receive audio** (`demod.py`, `audio_out.py`): the demodulator shifts the dial to
  zero (a quarter turn per sample at 48 ksps), keeps one band with a Kaiser FIR
  (60 dB down, at most 4095 taps, run with the FFT in blocks), and takes the real
  part: USB 50 Hz to the width, DIGI 300 to 3000 Hz (2026-12-28), LSB the mirror, CW and CWR the passband
  around the CW center (a signal on the dial comes out at the CW offset), AM the
  envelope without its average. The width is the radio's `FW`, the center the CW
  center. The demodulator can take an own filter (low, high audio Hz), but the panel
  no longer offers one (2026-12-28). AGC (fast attack, 0.4 s decay) and a volume trim come after the
  filter; the output is muted during transmit. The filter delays the audio by half
  its length (up to about 40 ms). Playback uses a small buffer between the two
  sound clocks. The same audio goes to TCI clients next.
- Panel layout (2026-12-28): digit tuning on the frequency display (wheel over a
  digit, or click and arrow keys), band and mode as drop-down lists, the CW filter
  map in a pop-up that closes on a choice, keyer speed, keyer mode and the filter button
  only in CW and CWR, the Radio tab greyed out (`--radio-tab` turns it on), the panadapter on
  whenever the radio is connected and as wide as the window, with a larger FFT in the
  narrow views (16384 points at 2 kHz, 8192 at 5 kHz, 4096 otherwise; hop 2048).
- RIT (2026-12-28, built, untried on the radio): RX and TX displays, RIT on/off, clear,
  step (`RR`), digit tuning of the offset. The format of the radio's `IF` reply is taken
  from the CAT manual (offset `+0200`, then the RIT status); if it does not match, RIT
  stays off the panel. Whether `RU` and `RD` set or move the offset depends on a menu
  setting, so the link probes it once with two `RU001;` steps. Measured on WWV 15 MHz
  (2026-12-28): with RIT +2000 the carrier moved 2000 Hz below the dial marker, so the
  radio's I/Q capture is centered on the receive frequency (dial plus RIT). Decision
  (Mike, 2026-12-28): the display stays centered on the dial, so the panel maps the
  capture's axis by the RIT (`Display.step(..., rit_hz)`): a carrier on the dial and
  the amber marker stay put, the RX marker is drawn RIT away, the passband shade follows
  the RX marker, and the view slides inside the shifted capture. The audio made for
  Listen and TCI follows the RIT with no change, since the demodulator takes the
  capture's center as the receive frequency.
- CW decode (2026-12-28): the radio's decoder text is read with `TB;` (CAT manual
  1_04_003: reply `TB` + status digit + 2-digit count + characters; 40-character buffer that
  drops new text when full and empties on read), every poll cycle in CW and CWR while
  receiving, logged to `cat.log` when non-empty, shown in a box under the panadapter.
  Untried on the radio; the reply layout is from the manual.
- Open: the CWR sign and the CW offset rule on a second band; whether `RX outside
  band` limits the capture near the band edges. Still to do from the 2026-12-28
  list: keyer memories, and the Radio tab replacing the Terminal tab. Keyer mode is
  a drop-down in the CW row: `MMCW|CW Keyer|Keyer mode;` reads it and
  `MMCW|CW Keyer|Keyer mode=<name>;` with `MU;` sets it (path form from the CAT manual
  1_04_003; untried on the radio; the panel sends only the four names).

## 5. TCI

- Server on port 50001, localhost by default (`--tci-bind` changes it). Python
  standard library only (`ws.py` is the WebSocket, `tci.py` the protocol).
- Modelled on maxibitx's `tci.c`: lowercase keywords, one command per message,
  protocol `ExpertSDR3,2.0` (JTDX and WSJT-X Improved key their TCI behaviour to
  it), `device:qmx`, `start;` before `ready;`, every set echoed to every client
  with the value in force, a read answered to the asker alone.
- Built (control only): `vfo`, `dds`, `modulation` (USB, LSB, CW, CWR, AM, DIGU),
  `trx`, keyer speed. A requested value is reported for 1.5 s, until the radio's
  own reading catches up. Split, RIT, XIT, drive and the noise features read as off
  or 100: the QMX+ has no CAT command for them.
- PTT: refused (`trx:0,false;`) unless "Allow transmit" is ticked; another client
  cannot unkey the one that keyed; the panel unkeys when that client leaves.
- TCI works while the Panel tab is showing, because the CAT link holds the port
  only then. A second serial port (build step 4) would lift that.
- TCI audio (built, tested on a fake radio only): 64-byte header of sixteen
  little-endian uint32 (receiver, rate, format, codec, crc, length, type, channels),
  then samples; formats int16, int24, int32, float32; types I/Q, RX audio, TX audio,
  TX_CHRONO. Defaults: 48 kHz, float32, stereo, 2048 samples per frame (8 kHz 256,
  12 kHz 512, 24 kHz 1024). Per-client settings: `audio_samplerate`,
  `audio_stream_sample_type`, `audio_stream_channels`, `audio_stream_samples`,
  `tx_stream_audio_buffering`, `audio_start`, `audio_stop`.
- Receive: the demodulator's audio before the speaker volume (with the AGC off, the volume is a fixed gain in the audio itself, so clients get it too), decimated for the
  client's rate. A client's `audio_start` switches I/Q on in the panel.
- Transmit: the server pulls audio with TX_CHRONO frames (1024 stereo frames each,
  at least 250 ms ahead); the client answers with TX audio frames; the left channel
  is played to the QMX's USB sound input. Auto TX audio level (peak tracker, up to
  +40 dB, target 0.98) is on by default, because DIGI keys the PA only above about
  80% of full scale. On unkey the queued audio plays out (at most 1 s) before `RX;`.
- Not built: I/Q to clients, CW text (`cw_macros`). A client that asks for
  `iq_start` gets no answer, and the line is logged.
- WSJT-X needs a version with TCI support, such as WSJT-X Improved, or JTDX.
- Log4OM has a TCI radio interface (made for SunSDR radios). Not yet tried.

## 6. Language

**Proposal: Python.** With the QMX+ doing the radio work, qmx_panel is mostly
serial, audio, network and display code. rigctl_panel.py is already Python and
Tk, and numpy is enough for the FFT and the phase B filters.

Libraries: tkinter, numpy, pyserial, sounddevice. TCI's WebSocket layer can come
from a library or be a port of `tci_ws.c`. PyInstaller can later make a single
`.exe`.

The cost: maxibitx's C filters and decoder are not reused directly.

## 7. Repository

```
qmx_panel/
  README.md  LICENSE  requirements.txt  .gitattributes  .gitignore
  design_studies/  this study
  qmx_panel/       radio.py term.py terminal_core.py terminal_view.py tx_guard.py
                   theme.py menu_model.py menu_reader.py menu_edit.py
                   settings_view.py link.py bands.py panel_view.py
                   later: audio.py tci.py spectrum.py
  tests/           fake_qmx.py (CAT and terminal menus), test_menu.py,
                   test_terminal.py, test_edit.py, test_link.py, data/ (real terminal captures)
  tools/           qmx_bench.py  qmx_term_capture.py
```

License: GPL-3.0, matching maxibitx.

## 8. Build order

The Settings window comes first. It needs only the serial port, so it was
built and tested before the audio and TCI questions are answered. See
`qmx_settings_menu_study.md`.

| Step | Content | Done when |
|---|---|---|
| 1 | Terminal tab: the radio's own terminal menus in a window, with a transmit guard | Done; works on a QMX+ |
| 2 | Radio tab: read the whole menu tree from the radio (read-only), cache it, show current values | Done; the Configuration tree reads on a QMX+ |
| 3 | Editing from the Radio tab: yes/no and numbers; list values built, not yet tried on the radio; text entries not built. Protected rows stay locked | Done; Sidetone volume and Keyer swap set and read back on a QMX+ |
| 4 | Second serial port, so menus and CAT can work together | Menu open while the dial keeps tuning |
| 5 | `tools/qmx_bench.py` tests that are still open: `--find`, transmit (section 9) | Bench questions answered |
| 6 | CAT panel: band, frequency, mode, tuning steps from the radio's tune rates, S-meter (frequency, mode, band, tuning steps, keyer speed and filter width work on a QMX+; the CW filter map is built and untried; RIT, volume and split not built; the S-meter bar is untried and shows the radio's `SM` dB reading on a 0 to 80 scale, without S-unit labels) | The panel and the radio's display stay in step |
| 7 | Audio pass-through to speakers | Receive audio is clean |
| 8 | TCI control and TCI audio (built, untried on a client) | Log4OM follows the radio; an FT8 contact is made |
| 9 | CW macros, typed text, decoded text | A CW contact is made from the panel |
| 10 | I/Q mode: panadapter with click to tune (works on the radio), demodulation to the PC speakers (works on the radio), TCI audio (built, untried on the radio) | FT8 and CW still work with it on |
| Phase 2 | SSB voice | |

## 9. Bench questions

Transmit tests go into a dummy load. `tools/qmx_bench.py` covers 1 to 7;
question 8 waits for the audio pass-through (step 7).

1. Which COM port and audio devices does Windows show, and can the program find
   them without being told?
2. In audio mode, does USB audio sent to the radio transmit cleanly after `TX;`
   in DiGi mode? **Answered for power:** yes at full scale: the radio read 5.6 W
   (SWR 1.11) and an external meter 5.9 W (SWR 1.04) into a dummy load. At 50% of
   full scale it read 0 W: DiGi keys the PA only when the tone peaks above the
   Rise threshold (80% of maximum), so TCI transmit audio must reach near full
   scale. Digi VOX stays OFF; `TX;` enables transmit. Tone frequency and
   spectral purity are not yet checked with a second receiver.
3. The same in I/Q mode. **Answered for power:** yes, the same 5.5 W internal and
   5.9 W external. The `TA` command also transmitted (5.4 W). So I/Q mode does not
   need `TA` for FT8 transmit. The tone itself is not yet checked.
4. In I/Q mode, where is the dial? **Answered:** at +12 kHz in the I/Q baseband
   (measured +11996 Hz with a carrier 1 and 2 kHz above the dial), and the
   sideband is upright: a higher RF frequency is a higher baseband frequency
   with I on the left channel and Q on the right. In CW mode a carrier on the
   dial appeared at +12.7 kHz, so the marker is offset by the 700 Hz CW offset.
   Re-measure on another band and mode before relying on it.
5. Does `TB;` still return decoded CW in I/Q mode? **Open.** One run decoded
   text; three returned nothing, but the antenna was sometimes a dummy load. Rerun
   with the antenna connected: `py tools\qmx_bench.py` (no `--tx`).
6. In I/Q mode, do the QMX headphones still carry normal audio and sidetone?
   **Answered:** normal audio, yes. Sidetone was heard clearly when keying into
   a dummy load. An earlier run heard none (how the paddle was keyed was not recorded).
7. How long does a `Q9` switch take, and does anything else reset? **Answered:**
   about 110 ms; frequency and mode were unchanged by the switch.
8. What do `FW`, `KS`, `RT`, `TR`, `AG`, `RG`, `SM`, `BN`, `SS` return?
   **Answered** (`--readings`, 40 m): `FW` is 0300 in CW, 3200 in Digi and 2500 in
   USB (the CW passband and SSB Filter RX settings); `KS012;` is 12 WPM; `RT0;` is
   RIT off; `TR4;` is the 1 kHz tune rate; `AG0144;` is 36 dB (0.25 dB units);
   `RG054;` is 54 dB (the band's RF gain); `BN03;` is band number 3, which is 40 m
   (the 0-based column in Band config.); `SS2;` is the SSB transmit source
   (external microphone). `SM` read 000 in CW and 013 to 014 in Digi and USB with
   no signal; later readings on 40 m: 000 on a dummy load, 007 to 017 with quiet
   band noise, 040 for a 599 CW signal, 065 for loud FT8 activity. The panel draws
   the reading as dB on a 0 to 80 bar. How `SM` relates to S-units is not known.
9. How long is the delay from the radio to the PC speakers? For CW sending, the
   QMX headphones are likely the better monitor.

## 10. Decisions

- Panadapter switch with both modes: agreed.
- Digital-mode audio for TCI clients is demodulated from I/Q by qmx_panel; no
  headphone-jack cable to the PC (2026-12-26).
- The Radio tab is not polished further; settings work is done in the Terminal
  tab (2026-12-26).
- The panel reflects the QMX+'s own controls (names, steps, limits); the maxibitx layout is only a frame (2026-12-26).
- Python: proposed in section 6, assumed from here on.
- Settings menu first (2026-12-20), single serial port at first.
- Open: in phase 2, SSB from the PC microphone only, or also a microphone at
  the radio?

## Sources

- QMX CAT programming manual 1_04_004: https://qrp-labs.com/images/qmx/manuals/cat_1_04_004.pdf
- QMX operating manual 1_04_004: https://qrp-labs.com/images/qmx/manuals/operation_1_04_004.pdf
- Tab5 panadapter source: https://github.com/SteffenLav/qmx-panadapter
- Firmware tracker: https://updatemystuff.com/qrp-labs
- maxibitx: https://github.com/MikeJohnshoy/maxibitx
