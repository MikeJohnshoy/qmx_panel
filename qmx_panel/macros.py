"""CW texts: the ten macro buttons, their {FIELD}s, and what may be sent."""
import re

MACRO_COUNT = 10
MAX_FIELDS = 8
CW_MAX = 80                      # the radio's KY buffer
DEFAULT_MACROS = [["CQ POTA", "CQ POTA DE {MYCALL} {MYCALL} K"], ["QRZ?", "QRZ?"],
                  ["5NN", "TU 5NN {PARK}"], ["TU 73", "TU 73 EE"], ["AGN?", "AGN?"], ["RR", "RR"],
                  ["PARK", "{PARK} {PARK}"], ["CALL", "{MYCALL}"], ["QRL?", "QRL?"], ["EE", "EE"]]
DEFAULT_FIELDS = [["MYCALL", ""], ["PARK", ""]]
_FIELD = re.compile(r"\{([A-Za-z0-9_]+)\}")
_SENDABLE = re.compile(r"[A-Z0-9 .,?/=+\-]*")


# Morse elements, only to time how long a character takes to send.
MORSE = dict(zip("ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789.,?/=+-",
    (".- -... -.-. -.. . ..-. --. .... .. .--- -.- .-.. -- -. --- .--. --.- .-. ... - "
     "..- ...- .-- -..- -.-- --.. ----- .---- ..--- ...-- ....- ..... -.... --... ---.. ----. "
     ".-.-.- --..-- ..--.. -..-. -...- .-.-. -....-").split()))


def cw_seconds(text, wpm):
    """How long text takes to send at wpm, including the space after each character."""
    units = 0
    for c in text:
        code = MORSE.get(c)
        units += 4 if code is None else sum(1 if e == "." else 3 for e in code) + len(code) - 1 + 3
    return units * 1.2 / wpm


def cw_text(text):
    """The text as it goes to the radio: capitals, single spaces. ValueError when
    it holds a character the panel does not send or is too long."""
    text = " ".join(str(text).split()).upper()
    if not _SENDABLE.fullmatch(text):
        bad = next(c for c in text if not _SENDABLE.fullmatch(c))
        raise ValueError(f"{bad!r} cannot be sent: letters, digits, space and . , ? / = + - only")
    if len(text) > CW_MAX:
        raise ValueError(f"{len(text)} characters: the radio takes {CW_MAX} at a time")
    return text


def expand(text, fields):
    """text with each {NAME} replaced by that field's value. ValueError for a
    field that is missing or empty: a CQ without the call in it is worse than none."""
    values = {name.strip().upper(): value.strip() for name, value in fields if name.strip()}

    def fill(m):
        value = values.get(m.group(1).upper(), "")
        if not value:
            raise ValueError(f"{{{m.group(1).upper()}}} has no value: set it on the Extensions tab")
        return value
    return _FIELD.sub(fill, text)
