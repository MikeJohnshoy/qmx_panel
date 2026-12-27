"""CAT access to the QMX. Commands end with ';' and never carry CR or LF:
a carriage return switches the serial port into terminal mode."""
import time
from dataclasses import dataclass
from typing import Optional

import serial
from serial.tools import list_ports

QMX_VID, QMX_PID = 0x0483, 0xA34C


def qmx_ports():
    return sorted(p.device for p in list_ports.comports()
                  if p.vid == QMX_VID and p.pid == QMX_PID)


@dataclass
class RadioState:
    """What a terminal session can disturb (the Tab5 firmware author saw the
    dial jump to 160 m and I/Q mode dropped after leaving the menus)."""
    fa: Optional[str]
    md: Optional[str]
    q9: Optional[str]


class Cat:
    def __init__(self, ser):
        self.ser = ser

    @classmethod
    def open(cls, port, factory=serial.Serial):
        ser = factory()
        ser.port = port
        ser.baudrate = 38400
        ser.timeout = 0.05
        ser.write_timeout = 1.0
        ser.dtr = False
        ser.rts = False
        ser.open()
        return cls(ser)

    def send(self, cmd):
        self.ser.write(cmd.encode("ascii"))
        self.ser.flush()

    def set(self, cmd, settle=0.2):
        self.send(cmd)
        time.sleep(settle)

    def query(self, cmd, timeout=1.0):
        prefix = cmd.rstrip(";")
        self.ser.reset_input_buffer()
        self.send(cmd)
        buf, end = "", time.monotonic() + timeout
        while time.monotonic() < end:
            n = getattr(self.ser, "in_waiting", 0) or 1      # return as soon as a byte arrives
            buf += self.ser.read(n).decode("ascii", "replace")
            while ";" in buf:
                reply, buf = buf.split(";", 1)
                if reply.startswith(prefix):
                    return reply + ";"
        return None

    def ask_mm(self, cmd, timeout=0.5):
        """Send an MM query and return its reply (starting 'MM', ending ';'), or
        None. The radio may print screen-control text around it; that is skipped."""
        self.ser.reset_input_buffer()
        self.send(cmd)
        buf, end = "", time.monotonic() + timeout
        while time.monotonic() < end:
            n = getattr(self.ser, "in_waiting", 0) or 1
            buf += self.ser.read(n).decode("ascii", "replace")
            i = buf.find("MM")
            if i >= 0 and ";" in buf[i:]:
                return buf[i:].split(";", 1)[0] + ";"
        return None

    def alive(self):
        """A lone ';' first ends whatever partial command the radio's parser
        holds (probe bytes sent earlier), so ID; is read as a command."""
        for _ in range(3):
            self.send(";")
            time.sleep(0.1)
            if self.query("ID;", timeout=0.5) is not None:
                return True
        return False

    def save_state(self):
        self.set(";", 0.1)
        return RadioState(self.query("FA;"), self.query("MD;"), self.query("Q9;"))

    def restore_state(self, st, settle=0.2):
        self.set(";", 0.1)
        if st.md:
            self.set(st.md, settle)
        if st.fa:
            self.set(st.fa, settle)
        if st.q9 and len(st.q9) >= 3:
            self.set(f"Q9 {st.q9[2]};", settle)

    def close(self):
        self.ser.close()
