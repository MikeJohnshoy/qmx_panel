# qmx_panel: the radio's menus in the Settings window

Status: 2026-12-26. The Terminal tab works on a QMX+ (firmware 1_04_010). The
Radio tab's reader is built and tested against a simulated radio drawn like the
real screens; it has not yet read the real radio.

## 1. Idea

The Settings window has two tabs:

- **Terminal**: the radio's own terminal menus in a window. Arrow keys, Enter,
  Ctrl-Q, Backspace and typing work as on the radio, so every value can be read
  and edited.
- **Radio**: the menus as one long outline. Groups expand and collapse, each
  item shows its current value. "Read from radio" fills it.

## 2. How the PC reaches the menus

CAT has no commands for menu items. The route is the QMX terminal mode:

- A carriage return on a QMX serial port switches it from CAT to an 80x24 text
  terminal. Its Configuration menu is the same code as the front-panel menus.
- A port in terminal mode does not answer CAT, so TCI, Log4OM and WSJT-X stop
  working while a terminal tab or a read is active.
- Terminal sessions can change radio state (the dial jumped to 160 m after
  Hardware tests, and I/Q mode was dropped). qmx_panel saves frequency, mode and
  `Q9` on entry, restores them on exit, and always sends the terminal's exit
  command, even after an error.
- A session closes after 2 minutes without a key.
- The terminal Configuration menu and the front-panel menu lock each other out.
- The QMX can offer up to three USB serial ports (System config, "USB serial
  ports"). With 2 or 3, one port can carry CAT and another the menu. Whether the
  setting needs a restart is untested.

## 3. What the screens look like (measured on firmware 1_04_010)

- Each menu is a box one row down and one column right of its parent. The title
  is reverse video inside the top border. The selected name is reverse video.
- Values sit on the same row as their name, in a column to the right. A row
  with no value is a sub-menu or an action.
- Every key repaints the whole screen. Wait for about 300 ms of silence.
- Up and Down wrap. One Ctrl-Q leaves one level; it is never sent at the main
  menu. Backspace is 0x7F. A CR in a live menu is an Enter, so a radio already in
  its menus is detected before any CR or CAT query is sent.
- The version appears in the footer (`QMX v1_04_010`).
- Main menu: Configuration, Hardware tests, PC and CAT, System, Exit terminal.
- Configuration: Audio, CW, Digi, SSB, Presets, Messages, VFO, Virtual U3S,
  Display/controls, Protection, System config, Band config., Factory reset.
- CW: CW Keyer, CW Decoder, CW passband, CW center, Auto-offset/tone, CW offset,
  Sidetone freq., Sidetone volume, Sidetone abs/rel, Envelope shape, Rise/Fall
  time, CW-R, Choose filters. CW Keyer holds Keyer mode, Keyer swap, Keyer
  weight, Auto Space, Semi QSK, Custom Semi QSK, Practice mode, Straight mode,
  GPS protection, Key from USB DTR.
- Editing a value cycles or retypes it in place.
- A real capture is kept in `tests/data/menu_fw_1_04_010.raw` and replayed by
  the tests.

## 4. The reader

`menu_model.crawl` reads Configuration and everything below it:

- It sends only Up, Down, Enter and Ctrl-Q. It never types a character, so no
  value can change.
- It reads each list by stepping Down until the first row comes round again.
  That works for lists longer than the screen.
- It enters only rows that show no value and whose selection leaves the cursor
  hidden. It never enters Hardware tests, Factory reset, Update firmware,
  Advanced config, Experimental, rows whose name suggests an action (reset,
  calibrate, test, sweep, load, erase and similar), rows that transmit, or any
  row whose name holds `!` or `?` (warnings and confirmation questions, such as
  "CAUTION! Danger! Proceed anyway?"). Those rows are listed as "(not entered)".
- It checks the screen after every Enter and Ctrl-Q (one box more or one less)
  and stops with an error if it differs.
- The result is cached per user in `~/.qmx_panel/menu.json`. The screens seen
  during the last read are saved in `~/.qmx_panel/last_read/`.
- Only Configuration is read. PC and CAT and System are not.

## 5. Editing (next)

Show an edit box per item: a drop-down for lists, a check box for yes/no, a
number box for numbers, a text box for text. Changes go through the terminal,
and the tab is disabled while the radio transmits. Hardware tests, Factory reset
and Update firmware stay locked.

## 6. Open questions for the bench

1. Does the real Radio-tab read give the same tree the Terminal tab shows?
2. How does the radio draw a list longer than the screen (for example SSB)?
3. Do any rows without a value turn out to be actions, not sub-menus?
4. Does the second serial port work alongside CAT on this radio?
5. Does opening the menu mute receive audio or break an I/Q stream?
