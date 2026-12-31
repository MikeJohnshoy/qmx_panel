"""python -m qmx_panel [--port COMn] [--tci-port N] [--tci-bind ADDRESS]

The panel, drawn with PySide6. The Radio tab is in place; the Terminal and
Extensions tabs are not in this window yet (the main branch has them). A TCI server
(default port 50001, this computer only) lets Log4OM, WSJT-X Improved and JTDX
read and set the frequency and mode and key the transmitter. --tci-port and
--tci-bind override the saved TCI settings for one run; --tci-port 0 turns TCI
off."""
from .qt.app import main

if __name__ == "__main__":
    main()
