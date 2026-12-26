# qmx_panel: design study

Status: 2026-12-26. The Terminal tab and the Radio tab's menu reader work on a QMX+ (firmware 1_04_010). Editing from the Radio tab is built and tested against a simulated radio, not yet run on the real one. Nothing else here has been built.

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
| Speakers and WSJT-X | QMX audio, passed straight through | qmx_panel demodulates and filters |
| Display | Spectrum of the audio passband only | Panadapter, about +/-12 kHz around the dial |
| QMX filters | Used | Replaced by ours for PC audio |
| DSP to write | Almost none | SSB demodulator, CW filter, level control |

**Decided.** Support both behind one "Panadapter" switch. Build A first, because
it is small and proves CAT, audio and TCI. Then add B.

The Tab5 panadapter works in mode B all the time. It demodulates FT8 and
listening audio from the I/Q, transmits FT8 with `TA` commands instead of USB
audio, and reads the QMX's CW decoder with `TB;`. This is from reading its
source, not from running it.

The audio code has one input (the QMX) and one stage that either passes audio
through or demodulates I/Q. Everything after it (speakers, TCI) is the same.

**Rule.** The radio owns the signal path; qmx_panel owns display, control, logging
and bridging. Receive filtering, noise blanking, EQ, the keyer, TX/RX, CW decode
(`TB;`) and FT8 tones (`TA`) stay in the QMX+. The one exception is I/Q mode, where
qmx_panel demodulates a monitor signal.

**Full-span panadapter together with the radio's own receiver.** Measured on the
bench (2026-12-26, RX outside band ON): with `Q9 1;` the QMX headphone jack still
carries normal receive audio, so the radio's own filters, noise blanking and AGC
can be used for listening while USB carries I/Q for the display. Not yet known:
whether the jack audio is exactly what audio mode would send, and whether the
sidetone still reaches it (none was heard in I/Q mode). Options:

1. Listen on the QMX headphone jack while USB carries I/Q. Works for listening.
2. Headphone jack to the PC line-in for FT8 decode audio; transmit with `TA`.
   Needs a cable and a level check.
3. An external HF SDR on a splitter, for the spectrum only.
4. Switch `Q9` back and forth quickly (poor: each switch takes about 110 ms).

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

- `radio.py` is the only code that talks CAT. The panel and TCI both go through
  it, as both control surfaces go through `radio.c` in maxibitx.
- The panel is part of the same program, so rigctld and the UDP I/Q stream are
  not needed between them. rigctld can be added later for other programs.

## 4. What the QMX+ does and what qmx_panel does

| Function | How |
|---|---|
| Frequency, mode | `FA`, `MD` (CW 3, CWR 7, DiGi 6, LSB 1, USB 2) |
| PTT | `TX;` / `RX;` |
| Paddle and straight key | Plugged into the QMX+; its keyer |
| CW macros and typed text | `KY`; speed with `KS` |
| CW decode | The QMX's own decoder, read with `TB;` |
| FT8 transmit | WSJT-X audio from TCI, played into the QMX USB audio input |
| RIT | `RT`, `RU`, `RD`, `RC` |
| S-meter, power, SWR | `SM`, `PC`, `SW` |
| Volume | PC volume for the speakers; `AG` for the QMX gain |

Controls from rigctl_panel that probably do not carry over:

- **Power:** the CAT manual lists `PC` as a reading only.
- **CW filter width:** `FW` is listed as read-only. Filter choice may have to be
  made on the radio.
- **XIT:** no CAT command found. It could be imitated by moving `FA` on transmit.

## 5. TCI

- Server on port 50001, localhost by default.
- Use maxibitx's `tci.c`, `tci_ws.c` and `tci_stream.c` as the reference.
- First subset: start-up announcements, frequency, mode, PTT, receive audio,
  transmit audio, CW macros. I/Q over TCI later, if a client needs it.
- WSJT-X needs a version with TCI support, such as WSJT-X Improved or JTDX.
- Log4OM has a TCI CAT engine. It has not been tried against this server design.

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
                   settings_view.py
                   later: audio.py tci.py spectrum.py panel.py
  tests/           fake_qmx.py (CAT and terminal menus), test_menu.py,
                   test_terminal.py, test_edit.py, data/ (real terminal captures)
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
| 3 | Editing from the Radio tab: lists, yes/no and numbers (built, not yet run on the radio); text entries later. Protected rows stay locked | A changed value shows on the radio |
| 4 | Second serial port, so menus and CAT can work together | Menu open while the dial keeps tuning |
| 5 | `tools/qmx_bench.py` tests that are still open: `--find`, transmit (section 9) | Bench questions answered |
| 6 | CAT panel: band, frequency, mode, S-meter | The panel and the radio's display stay in step |
| 7 | Audio pass-through to speakers | Receive audio is clean |
| 8 | TCI control, then TCI audio and PTT | Log4OM follows the radio; an FT8 contact is made |
| 9 | CW macros, typed text, decoded text | A CW contact is made from the panel |
| 10 | I/Q mode: panadapter, demodulation, click to tune | FT8 and CW still work with it on |
| Phase 2 | SSB voice | |

## 9. Bench questions

Transmit tests go into a dummy load. `tools/qmx_bench.py` covers 1 to 7;
question 8 waits for the audio pass-through (step 7).

1. Which COM port and audio devices does Windows show, and can the program find
   them without being told?
2. In audio mode, does USB audio sent to the radio transmit cleanly after `TX;`
   in DiGi mode?
3. The same in I/Q mode. If it fails, can `TA` (tone frequency commands) be used?
4. In I/Q mode, where is the dial? **Answered:** at +12 kHz in the I/Q baseband
   (measured +11996 Hz with a carrier 1 and 2 kHz above the dial), and the
   sideband is upright: a higher RF frequency is a higher baseband frequency
   with I on the left channel and Q on the right. In CW mode a carrier on the
   dial appeared at +12.7 kHz, so the marker is offset by the 700 Hz CW offset.
   Re-measure on another band and mode before relying on it.
5. Does `TB;` still return decoded CW in I/Q mode? **Answered:** yes, it returns
   text. Two earlier runs returned nothing; the cause is unknown. Decode quality in I/Q mode against audio mode is not compared.
6. In I/Q mode, do the QMX headphones still carry normal audio and sidetone?
   **Answered for audio:** yes, it sounds normal. **Sidetone:** none heard with
   the paddle tapped in I/Q mode; check with I/Q off and with practice mode on.
   Still to add to the bench script: record the headphone jack into the PC in
   both modes and compare.
7. How long does a `Q9` switch take, and does anything else reset? **Answered:**
   about 110 ms; frequency and mode were unchanged by the switch.
8. How long is the delay from the radio to the PC speakers? For CW sending, the
   QMX headphones are likely the better monitor.

## 10. Decisions

- Panadapter switch with both modes: agreed.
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
