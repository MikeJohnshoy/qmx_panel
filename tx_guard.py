"""Which terminal keystrokes could put RF out. From the Tab5 firmware's list
(qmx_term_tx_rows.c, built from the QMX manual section 8.6). Not provably
complete: a row this does not match is unguarded."""

TX_ROWS = (
    ("sweep", "the sweep tools drive the signal generator or the PA into the antenna socket"),
    ("adc i/q", "Test ADC I/Q injects a signal into the RF front end"),
    ("ssb cal", "SSB Calibration transmits and needs a dummy load"),
    ("pa mod", "the PA modulator test drives the PA"),
    ("beacon", "the radio's own beacon transmits unattended"),
    ("u3s", "Virtual U3S is the radio's own beacon"),
)


def row_transmits(text):
    """Reason string if Enter on this menu row can cause RF, else None."""
    t = (text or "").lower()
    for needle, why in TX_ROWS:
        if needle in t:
            return why
    return None


def key_transmits(char, screen_text):
    """On the Diagnostics screen t keys at full PA voltage with no SWR
    protection and p asserts PTT."""
    if char in "tTpP" and len(char) == 1 and "diagnostic" in (screen_text or "").lower():
        return "t transmits at full PA voltage with no SWR protection; p asserts PTT"
    return None
