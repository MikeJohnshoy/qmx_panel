"""The panadapter on the Radio tab: its controls, the spectrum over the waterfall,
and the line under it. What it shows comes from engine.RadioAudio."""
from PySide6.QtCore import QSize, Qt, QTimer
from PySide6.QtGui import QColor, QImage, QPainter
from PySide6.QtWidgets import QCheckBox, QHBoxLayout, QSizePolicy, QSlider, QVBoxLayout, QWidget

from .. import colors as c, engine, spectrum
from .style import mono, set_property, ui
from .widgets import button, label

LABEL_H = 16
PICTURE_H = engine.TRACE_H + engine.FALL_H


def check(text, on, changed):
    box = QCheckBox(text)
    box.setFocusPolicy(Qt.FocusPolicy.NoFocus)
    box.setChecked(on)
    box.clicked.connect(changed)         # clicked: the operator, not the program
    return box


class Canvas(QWidget):
    def __init__(self, radio):
        super().__init__()
        self.radio = radio
        self.image = None                # the picture as last drawn, an RGB array
        self.hovered = lambda _text: None
        self.setMouseTracking(True)
        self.setMinimumWidth(engine.MIN_WIDTH)
        self.setMaximumWidth(engine.MAX_WIDTH)
        self.setFixedHeight(LABEL_H + PICTURE_H)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)

    def sizeHint(self):
        return QSize(engine.WIDTH, LABEL_H + PICTURE_H)

    def fit(self):
        """Have the picture made for this space at the screen's own resolution,
        which changes with the window and between screens."""
        width, scale = self.width(), self.devicePixelRatioF()
        if (width, scale) != (self.radio.width, self.radio.scale):
            self.radio.resize(width, scale)
            self.image = None
            self.update()

    def resizeEvent(self, _e):
        self.fit()

    def mousePressEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton and e.position().y() >= LABEL_H:
            self.radio.click(int(e.position().x()))

    def mouseMoveEvent(self, e):
        self.hovered(self.radio.hover(int(e.position().x())))

    def leaveEvent(self, _e):
        self.hovered("")

    def paintEvent(self, _e):
        p = QPainter(self)
        p.fillRect(self.rect(), QColor(c.INSET))
        img = self.image
        if img is None or not self.radio.on:
            return
        h, w = img.shape[:2]
        scale = self.radio.scale
        width = self.radio.width
        data = img.tobytes()             # kept until drawn: the QImage does not copy it
        picture = QImage(data, w, h, 3 * w, QImage.Format.Format_RGB888)
        picture.setDevicePixelRatio(scale)   # one picture pixel to each screen pixel
        p.drawImage(0, LABEL_H, picture)
        p.setFont(ui(8))
        for x, text in self.radio.ticks():
            x = round(x)
            p.setPen(QColor(c.LINE))
            p.drawLine(x, LABEL_H - 4, x, LABEL_H + engine.TRACE_H)
            if 20 <= x <= width - 20:        # a label at the edge would be cut off
                p.setPen(QColor(c.MUTED))
                p.drawText(x - 40, 0, 80, LABEL_H - 4, Qt.AlignmentFlag.AlignCenter, text)
        p.setFont(ui(9, bold=True))
        for m in self.radio.markers():
            p.setPen(QColor(c.AMBER if m.color == "tx" else c.RIT_GREEN))
            p.drawLine(m.x, LABEL_H, m.x, LABEL_H + PICTURE_H)
            if m.label:
                p.drawText(min(m.x + 4, width - 24), LABEL_H + 14 + 14 * m.row, m.label)


class PanadapterView(QWidget):
    def __init__(self, radio, spot_changed=None):
        super().__init__()
        self.radio = radio
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(4)

        bar = QHBoxLayout()
        lay.addLayout(bar)
        bar.addWidget(label("span", muted=True))
        self.view_btns = {}
        for name in spectrum.VIEWS:
            b = button(name, lambda n=name: self.set_view(n), width=72)
            bar.addWidget(b)
            self.view_btns[name] = b
        bar.addSpacing(8)
        self.peak_box = check("Peak", radio.display.show_peak, radio.set_peak)
        bar.addWidget(self.peak_box)

        def spot(on):
            radio.spot_on, radio.spot_pending = on, None
            if spot_changed:
                spot_changed(on)
        bar.addSpacing(8)
        self.spot_box = check("SPOT", radio.spot_on, spot)
        bar.addWidget(self.spot_box)
        self.hover_lbl = label("", font=mono(12))
        self.hover_lbl.setFixedWidth(120)
        self.hover_lbl.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        bar.addWidget(self.hover_lbl)
        bar.addStretch(1)
        self.listen_box = check("Listen", False, self._listen_clicked)
        bar.addWidget(self.listen_box)
        bar.addSpacing(8)
        bar.addWidget(label("volume", muted=True))
        self.volume = QSlider(Qt.Orientation.Horizontal)
        self.volume.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.volume.setRange(-20, 90)
        self.volume.setValue(int(radio.volume))
        self.volume.setFixedWidth(130)
        self.volume.valueChanged.connect(lambda v: setattr(radio, "volume", float(v)))
        bar.addWidget(self.volume)
        self.agc_box = check("AGC", radio.agc, lambda on: setattr(radio, "agc", on))
        bar.addWidget(self.agc_box)

        self.above = QVBoxLayout()       # for the panel: rows right above the spectrum
        lay.addLayout(self.above)
        self.canvas = Canvas(radio)
        self.canvas.hovered = self.hover_lbl.setText
        lay.addWidget(self.canvas)
        self.msg_lbl = label("", muted=True)
        lay.addWidget(self.msg_lbl)
        self._mark_views()
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.tick)
        self.timer.start(engine.TICK_MS)

    def set_view(self, name):
        self.radio.set_view(name)
        self._mark_views()

    def _mark_views(self):
        for name, b in self.view_btns.items():
            set_property(b, "on", name == self.radio.display.view)

    def _listen_clicked(self, on):
        self.radio.set_listen(on)
        self.listen_box.setChecked(self.radio.listening)
        self.msg_lbl.setText(self.radio.msg)

    def tick(self):
        self.canvas.fit()
        img = self.radio.tick()
        if img is not None:
            self.canvas.image = img
            self.canvas.update()
        elif not self.radio.on and self.canvas.image is not None:
            self.canvas.image = None
            self.canvas.update()
        if self.listen_box.isChecked() != self.radio.listening:
            self.listen_box.setChecked(self.radio.listening)
        if self.msg_lbl.text() != self.radio.msg:
            self.msg_lbl.setText(self.radio.msg)
