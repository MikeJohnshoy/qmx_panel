"""python -m qmx_panel [--port COMn] [--tci-port N] [--tci-bind ADDRESS]

The panel, drawn with PySide6. Three tabs: Radio (the radio's front panel),
Terminal (the QMX's own terminal applications, where all its settings are) and
Extensions (settings the radio cannot hold, kept on the PC). The serial port has
one user at a time: the CAT link stops while the Terminal tab is shown. A TCI server
(default port 50001, this computer only) lets Log4OM, WSJT-X Improved and JTDX
read and set the frequency and mode and key the transmitter. --tci-port and
--tci-bind override the saved TCI settings for one run; --tci-port 0 turns TCI
off."""
from .qt.app import main

if __name__ == "__main__":
    main()
