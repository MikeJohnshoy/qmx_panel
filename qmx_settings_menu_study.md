# qmx_panel: radio menu in the Settings gear

Status: first thing to build (decided 2026-12-20). Nothing here has been run against a QMX+ yet.

## 1. Idea

Under the Settings gear, a Radio tab shows the QMX+ menus as one long outline.
Groups expand and collapse. Each item shows its current value, and one click
opens it for editing.

## 2. How the PC can reach the menus

CAT has no commands for menu items. The route is the QMX terminal mode:

- Sending a carriage return on a QMX serial port switches that port from CAT to
  a text terminal (80x24). The manual says its Configuration menu comes "from
  the same code module" as the front-panel menus, so the tree is the same.
- A port in terminal mode does not answer CAT. TCI, Log4OM and WSJT-X would
  stop working while the menu is open.
- First version: use the single serial port. CAT (and so TCI, Log4OM, WSJT-X)
  is paused while the menu is read.
- Later: the QMX can offer up to three USB serial ports (menu: System config,
  "USB serial ports"). With 2 or 3, one port can carry CAT and another the
  menu. The Tab5 panadapter does this. Whether the setting needs a restart is
  untested.
- The terminal Configuration menu and the front-panel menu lock each other out.
- Changes mostly take effect when the menu is left.
- The Tab5 author found that terminal sessions can change radio state: the dial
  jumped to 160 m after Hardware tests, and I/Q mode was dropped. So qmx_panel
  must save frequency, mode and `Q9` on entry and restore them on exit, and
  always send the terminal's exit command, even after an error or timeout.

## 3. Proposal

1. Read the tree from the radio (read-only crawl of the terminal screens), and
   cache it per firmware version. Do not ship a fixed copy. The attached manual
   is for firmware 1_02_000a. Yours is newer, and menus have grown
   (for example AM mode and SWR tune appeared in 1.04).
2. Use the manual only for help text and, where possible, value ranges.
3. Show the outline with a tree widget: group > submenu > item, value on the
   right. Edit with a drop-down for lists, a checkbox for booleans, a number
   box for numbers and a text box for text.
4. Leave these out, or lock them behind a confirmation: Hardware tests (they
   transmit and sweep into a dummy load), Factory reset, Update firmware.
5. Disable the whole tab while transmitting.
6. Add a "show only the items I changed" filter, and show factory defaults so
   a change can be undone.

## 4. Outline of the menus (firmware 1_02_000a, section 5)

Item names and defaults are as printed in the manual. Treat as a guide only.

- Audio: AGC settings (sub-menu, section 5.22); Volume step 0.5dB; Audio atten. 0dB; Mute at min. vol NO
- CW
  - CW Keyer: Keyer mode (Iambic A, Iambic B, Straight, Ultimatic); Keyer swap NO; Keyer Weight 500; Auto Space OFF; Semi QSK OFF; Custom Semi QSK 8; Practice mode OFF; GPS protection ENABLED
  - CW Decoder: Noise blnk. 10; Speed avg. 07; Ampl. Avg. 60; Enable Rx YES; Enable Tx YES; Enable edit YES; Prefer prosigns YES
  - CW Filters (sidetone items may belong here or in the CW group): CW passband 300; CW center 600; Auto-offset/tone YES; Sidetone frq 700; Sidetone volume 70; Sidetone abs/rel Relative
- Digi: VOX OFF; Rise threshold 80; Fall threshold 60; Minimum cycles 01; Discard samples 1; TX shift thrshld 0; Sideband USB
- SSB: Use EQ YES; Bass Freq. 300; Bass gain 0; Bass Slope 0.7; Treble gain +7; Treble Slope 0.9; AGC ON YES; Hold time 10; Recovery 2; Filter RX 2700; Input Ext. mic; USB gain 0; Mic. gain 50; Mic. Noise cncl. ON; Noise gate ON; Threshold 70; Samples 99; VOX OFF; VOX threshold 20; Drive level 900; CESSB 10; Phase predistort ON; Ampl. predistort ON; Ampl. PD thresh. 70; PTT to TX delay 0
- Presets: stored frequencies (Preset 1 and up)
- Messages: stored CW messages; Repeats; Interval
- VFO: VFO modes; tune-step options (1 kHz)
- Beacon: Mode OFF; Frame 10; Start 4; WSPR locator; WSPR power; Set time
- Display/Controls: Battery display (Enable, Batt. full, Batt. step); Pwr/SWR display (Enable, Update interval); S-meter display (Enable, Update interval); AGC display ON; TX->RX hang time 50; Update interval; Dbl. click 300; Cursor blink; Clock OFF; Backlight ON
- Protection: SWR protection ENABLED; SWR threshold 3; Tune % 50; Supply voltage (Prevent TX); Min voltage 7; Max voltage 13
- System config: Band version; TCXO frequency 25,000,000; Band limits (ITU Region); RX outside band OFF; CAT timeout ENABLED; CAT timeout (s) 120; USB serial ports 1; PTT as Serial 3 NO; IQ Mode DISABLED; Real time clock; Mod. High in RX ENABLED; Normal 5ms shape ENABLED
- Hardware tests (exclude): AF filter sweep, RF filter sweep, Image sweep, SWR measurement, LPF filter sweep, PA mod test, Test ADC I/Q, SSB calibration, Diagnostics
- Factory reset (exclude)
- Update firmware (exclude)

Note: "IQ Mode" appears as a menu item. The panel switches I/Q with `Q9`, and
the menu setting should be left alone.

## 5. Built so far (no radio needed)

`qmx_panel/term.py` (terminal screen reader), `menu_model.py` (tree, cache,
read-only crawler), `menu_reader.py` (save state, read, always leave, restore),
`settings_view.py` and `__main__.py` (the outline window), and
`tools/qmx_term_capture.py` (read-only capture for the bench). Tests run
against `tests/fake_qmx.py`, whose screen layout is a guess.

Assumptions the first capture will check: the highlighted row is reverse
video; Up/Down do not wrap; Ctrl-Q leaves one level or goes to the main menu
(the crawler copes with either); rows with no value are sub-menus; the
firmware version appears on the screen.

## 6. Open questions for the bench

1. Does the terminal port work alongside CAT on a second COM port on your radio?
2. What does the 1.04 terminal Configuration menu look like on screen (a
   capture is enough)? That decides how the crawler reads it.
3. Does opening the menu mute receive audio or break an I/Q stream?
