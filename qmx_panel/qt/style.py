"""Fonts and the one stylesheet for the Qt window."""
from PySide6.QtGui import QFont

from .. import colors as c

UI_PT = 11


def font(families, points, bold=False):
    f = QFont()
    f.setFamilies(list(families))
    f.setPointSize(points)
    f.setBold(bold)
    return f


def mono(points, bold=False):
    f = font(c.MONO_FAMILIES, points, bold)
    f.setStyleHint(QFont.StyleHint.Monospace)
    return f


def ui(points=UI_PT, bold=False):
    return font(c.UI_FAMILIES, points, bold)


def set_property(widget, name, value):
    """Set a property the stylesheet selects on, and apply it."""
    if widget.property(name) != value:
        widget.setProperty(name, value)
        widget.style().unpolish(widget)
        widget.style().polish(widget)


SHEET = f"""
QWidget {{ background: {c.GROUND}; color: {c.TEXT}; }}
QWidget:disabled {{ color: {c.DIM}; }}
QLabel {{ background: transparent; }}
QLabel[muted="true"] {{ color: {c.MUTED}; }}
QLabel[warn="true"] {{ color: {c.AMBER}; font-weight: bold; }}

QPushButton {{ background: {c.TILE}; border: 1px solid {c.LINE}; border-radius: 3px;
              padding: 6px 10px; font-weight: bold; }}
QPushButton:hover {{ background: {c.TILE_HI}; }}
QPushButton:pressed {{ background: {c.ACCENT}; }}
QPushButton:disabled {{ background: {c.PANEL}; }}
QPushButton[on="true"] {{ background: {c.ACCENT}; color: {c.ACCENT_INK}; }}

QComboBox, QLineEdit {{ background: {c.TILE}; border: 1px solid {c.LINE}; border-radius: 3px;
                        padding: 3px 6px; selection-background-color: {c.ACCENT}; }}
QComboBox QAbstractItemView {{ background: {c.PANEL}; selection-background-color: {c.ACCENT}; }}

QCheckBox {{ spacing: 5px; }}
QCheckBox::indicator {{ width: 13px; height: 13px; border: 1px solid {c.MUTED}; background: {c.PANEL}; }}
QCheckBox::indicator:checked {{ background: {c.ACCENT}; border: 1px solid {c.TEXT}; }}

QSlider::groove:horizontal {{ height: 6px; background: {c.PANEL}; border: 1px solid {c.LINE}; }}
QSlider::handle:horizontal {{ width: 14px; margin: -6px 0; background: {c.TILE_HI};
                              border: 1px solid {c.MUTED}; border-radius: 3px; }}

QPlainTextEdit {{ background: {c.INSET}; color: {c.TRACE}; border: none; }}
QListWidget {{ background: {c.PANEL}; border: none; }}
QListWidget::item:selected {{ background: {c.ACCENT}; color: {c.ACCENT_INK}; }}

QScrollBar:vertical {{ background: {c.INSET}; width: 14px; margin: 0; }}
QScrollBar::handle:vertical {{ background: {c.TILE_HI}; min-height: 16px; border-radius: 3px; }}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{ height: 0; }}

QTabWidget::pane {{ border: 1px solid {c.LINE}; }}
QTabBar::tab {{ background: {c.PANEL}; color: {c.MUTED}; padding: 6px 14px; font-weight: bold; }}
QTabBar::tab:selected {{ background: {c.ACCENT}; color: {c.ACCENT_INK}; }}

QFrame#otherVfo {{ background: {c.INSET}; border: 1px solid {c.LINE}; }}
QFrame#otherVfo[split="true"] {{ border: 1px solid {c.AMBER}; }}
QGroupBox {{ border: 1px solid {c.LINE}; margin-top: 10px; padding-top: 6px; font-weight: bold; }}
QGroupBox::title {{ subcontrol-origin: margin; left: 10px; color: {c.MUTED}; }}
QToolTip {{ background: {c.TILE_HI}; color: {c.TEXT}; border: 1px solid {c.LINE}; }}
"""
