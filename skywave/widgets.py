"""Custom widgets: frequency readout, signal meter, LED, tune-aware plot view box."""
from __future__ import annotations

import re

import pyqtgraph as pg
from PyQt6.QtCore import QPointF, QRectF, Qt, pyqtSignal
from PyQt6.QtGui import QColor, QFont, QFontDatabase, QLinearGradient, QPainter, QPen
from PyQt6.QtWidgets import QDoubleSpinBox, QLineEdit, QSizePolicy, QWidget


def parse_freq(text, default_unit="M"):
    """'162.55' -> 162.55 MHz, '7200k' -> 7.2 MHz, '1090M', '1.09G', '146520000' -> Hz."""
    t = text.strip().replace(",", "").replace(" ", "").replace("_", "")
    if t.count(".") > 1:          # '162.550.000' / '0.146.577.963' as shown on the display = Hz
        t = t.replace(".", "")
        if re.fullmatch(r"\d+", t):
            return float(t)
    m = re.fullmatch(r"([0-9]*\.?[0-9]+)\s*([kKmMgG]?)(?:[hH][zZ])?", t)
    if not m:
        raise ValueError(f"Can't read frequency '{text}'")
    v = float(m.group(1))
    u = m.group(2).upper()
    if not u:
        if v >= 1e6:
            return v            # plain Hz
        if v >= 3000:
            return v * 1e3      # kHz
        return v * 1e6          # MHz
    return v * {"K": 1e3, "M": 1e6, "G": 1e9}[u]


def fmt_freq(f):
    return f"{f/1e6:,.4f} MHz" if f < 1e9 else f"{f/1e9:.6f} GHz"


def mono_font(size, bold=False):
    f = QFontDatabase.systemFont(QFontDatabase.SystemFont.FixedFont)
    f.setPointSizeF(size)
    f.setBold(bold)
    return f


class FreqDisplay(QWidget):
    """Big frequency readout.

    Mouse: scroll over a digit to tune it; click the upper/lower half of a digit to step it;
    double-click to type a frequency.
    Keyboard (click the display first): type digits to enter a frequency, Enter to apply,
    Esc to cancel; Left/Right pick a digit, Up/Down step it; F2 opens the entry box.
    """
    changed = pyqtSignal(float)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.value = 100e6
        self.font_ = mono_font(26, True)
        self.setMinimumHeight(52)
        self.setMinimumWidth(300)
        self.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setToolTip("Type a frequency: double-click (or click and start typing), then Enter.\n"
                        "  162.55  ·  162.550.000  ·  7200k  ·  1090M  ·  146520000\n"
                        "Scroll over a digit to tune it · click top/bottom half of a digit to step it\n"
                        "Arrow keys: ←/→ choose digit, ↑/↓ change it")
        self._rects = []
        self._hover = None
        self.sel = 3                     # keyboard-selected digit (power of ten); 3 = kHz
        self.setMouseTracking(True)
        self.edit = QLineEdit(self)
        self.edit.hide()
        ef = mono_font(24, True)
        self.edit.setFont(ef)
        self.edit.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.edit.setPlaceholderText("MHz, e.g. 162.55")
        # the font must be in the widget's own style sheet: the app-wide sheet sets every
        # QWidget to 10 pt, which would otherwise override setFont() and shrink what you type
        self.edit.setStyleSheet(
            "QLineEdit { background:#0b1015; color:#5cf2b0; border:1px solid #3b9bd1;"
            " border-radius:6px; padding:0px 8px;"
            f" font-family:'{ef.family()}'; font-size:24pt; font-weight:bold; }}")
        self.edit.returnPressed.connect(self._commit)
        self.edit.installEventFilter(self)
        self.error = None                 # callable(str) to report a bad entry

    def sizeHint(self):
        from PyQt6.QtCore import QSize
        return QSize(316, 54)

    def setValue(self, v, emit=False):
        v = max(0.0, min(float(v), 9_999_999_999))
        if v != self.value:
            if not emit and self.edit.isVisible():
                # tuned some other way (knob, spectrum, bookmark…) while the typing box was open:
                # close it so it can't show — or send you back to — the old frequency
                self.edit.hide()
            self.value = v
            self.update()
            if emit:
                self.changed.emit(v)

    # ------------------------------------------------------------ typing
    def start_edit(self, initial=None):
        self.edit.setGeometry(self.rect().adjusted(2, 2, -2, -2))
        if initial is None:
            mhz = f"{self.value / 1e6:.6f}".rstrip("0").rstrip(".")
            self.edit.setText(mhz)
            self.edit.selectAll()
        else:
            self.edit.setText(initial)
            self.edit.end(False)
        self.edit.show()
        self.edit.setFocus()

    def _commit(self):
        text = self.edit.text().strip()
        self.edit.hide()
        self.setFocus()
        if not text:
            return
        try:
            f = parse_freq(text)
        except ValueError as e:
            if self.error:
                self.error(str(e))
            return
        self.setValue(f, emit=True)

    def _cancel(self):
        self.edit.hide()
        self.setFocus()

    def eventFilter(self, obj, ev):
        from PyQt6.QtCore import QEvent
        if obj is self.edit:
            if ev.type() == QEvent.Type.KeyPress and ev.key() == Qt.Key.Key_Escape:
                self._cancel()
                return True
            if ev.type() == QEvent.Type.FocusOut and self.edit.isVisible():
                self.edit.hide()
        return super().eventFilter(obj, ev)

    def keyPressEvent(self, ev):
        k = ev.key()
        txt = ev.text()
        if txt and (txt.isdigit() or txt == "."):
            self.start_edit(txt)
        elif k in (Qt.Key.Key_Return, Qt.Key.Key_Enter, Qt.Key.Key_F2):
            self.start_edit()
        elif k == Qt.Key.Key_Left:
            self.sel = min(9, self.sel + 1)
            self.update()
        elif k == Qt.Key.Key_Right:
            self.sel = max(0, self.sel - 1)
            self.update()
        elif k in (Qt.Key.Key_Up, Qt.Key.Key_Down):
            d = 1 if k == Qt.Key.Key_Up else -1
            self.setValue(self.value + d * 10 ** self.sel, emit=True)
        else:
            super().keyPressEvent(ev)

    def mouseDoubleClickEvent(self, ev):
        # the first click of the double-click stepped a digit; undo that before typing
        pre = getattr(self, "_pre_click", None)
        if pre is not None and pre != self.value:
            self.setValue(pre, emit=True)
        self.start_edit()

    # ------------------------------------------------------------ drawing
    def _text(self):
        s = f"{int(round(self.value)):010d}"
        return f"{s[0]}.{s[1:4]}.{s[4:7]}.{s[7:10]}"

    def paintEvent(self, ev):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.fillRect(self.rect(), QColor("#0b1015"))
        p.setPen(QPen(QColor("#3b9bd1") if self.hasFocus() else QColor("#22303c"), 1))
        p.drawRoundedRect(QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5), 6, 6)
        p.setFont(self.font_)
        fm = p.fontMetrics()
        txt = self._text()
        cw = fm.horizontalAdvance("0")
        sw = int(cw * 0.55)
        total = sum(sw if c == "." else cw for c in txt) + fm.horizontalAdvance(" Hz")
        x = (self.width() - total) / 2
        y = (self.height() + fm.ascent() - fm.descent()) / 2
        self._rects = []
        power = 9
        leading = True
        for c in txt:
            if c == ".":
                p.setPen(QColor("#3c5566"))
                p.drawText(QPointF(x + (sw - fm.horizontalAdvance(".")) / 2, y), ".")
                x += sw
                continue
            if c != "0":
                leading = False
            r = QRectF(x, 4, cw, self.height() - 8)
            if self._hover == power:
                p.fillRect(r, QColor("#16222c"))
            if self.hasFocus() and power == self.sel:
                p.fillRect(QRectF(x, self.height() - 7, cw, 3), QColor("#3b9bd1"))
            p.setPen(QColor("#2a3a46") if leading and power > 0 else QColor("#5cf2b0"))
            p.drawText(QPointF(x, y), c)
            self._rects.append((r, power))
            x += cw
            power -= 1
        p.setPen(QColor("#3c5566"))
        p.setFont(mono_font(12))
        p.drawText(QPointF(x + 6, y), "Hz")

    def _digit_at(self, pos):
        for r, pw in self._rects:
            if r.contains(QPointF(pos)):
                return r, pw
        return None, None

    def wheelEvent(self, ev):
        r, pw = self._digit_at(ev.position())
        if pw is None:
            pw = 3
        d = 1 if ev.angleDelta().y() > 0 else -1
        self.setValue(self.value + d * 10 ** pw, emit=True)
        ev.accept()

    def mousePressEvent(self, ev):
        self.setFocus()
        r, pw = self._digit_at(ev.position())
        if pw is None:
            return
        self.sel = pw
        self._pre_click = self.value
        d = 1 if ev.position().y() < r.center().y() else -1
        self.setValue(self.value + d * 10 ** pw, emit=True)

    def focusInEvent(self, ev):
        self.update()
        super().focusInEvent(ev)

    def focusOutEvent(self, ev):
        self.update()
        super().focusOutEvent(ev)

    def mouseMoveEvent(self, ev):
        _, pw = self._digit_at(ev.position())
        if pw != self._hover:
            self._hover = pw
            self.update()

    def leaveEvent(self, ev):
        self._hover = None
        self.update()


class TuneKnob(QWidget):
    """Endless rotary tuning knob (like a radio's encoder): 24 clicks per turn.

    Drag around it, use the mouse wheel over it (Shift = x10), or click it and use the
    arrow keys / PgUp-PgDn. Emits turned(clicks) with a signed number of detents.
    """
    turned = pyqtSignal(int)
    doubleClicked = pyqtSignal()
    DETENTS = 24

    def __init__(self, title, color="#5cf2b0", parent=None):
        super().__init__(parent)
        self.title = title
        self.color = QColor(color)
        self.caption = ""
        self.angle = 0.0                 # degrees, for drawing the pointer
        self._acc = 0.0                  # accumulated degrees not yet turned into a click
        self._last = None
        self.setFixedSize(122, 54)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setCursor(Qt.CursorShape.OpenHandCursor)

    def set_caption(self, text):
        self.caption = text
        self.update()

    # geometry: knob on the left, labels on the right
    def _center(self):
        return QPointF(27, self.height() / 2)

    def _radius(self):
        return 23.0

    def _emit(self, clicks):
        if clicks:
            self.angle = (self.angle + clicks * 360.0 / self.DETENTS) % 360
            self.turned.emit(int(clicks))
            self.update()

    def mousePressEvent(self, ev):
        if ev.button() == Qt.MouseButton.LeftButton:
            self.setFocus()
            self._last = self._ang(ev.position())
            self._acc = 0.0
            self.setCursor(Qt.CursorShape.ClosedHandCursor)

    def _ang(self, pos):
        c = self._center()
        import math
        return math.degrees(math.atan2(pos.x() - c.x(), -(pos.y() - c.y())))   # 0 = up, clockwise +

    def mouseMoveEvent(self, ev):
        if self._last is None:
            return
        a = self._ang(ev.position())
        d = a - self._last
        if d > 180:
            d -= 360
        elif d < -180:
            d += 360
        self._last = a
        self._acc += d
        step = 360.0 / self.DETENTS
        clicks = int(self._acc / step)
        if clicks:
            self._acc -= clicks * step
            self._emit(clicks)

    def mouseReleaseEvent(self, ev):
        self._last = None
        self.setCursor(Qt.CursorShape.OpenHandCursor)

    def mouseDoubleClickEvent(self, ev):
        self.doubleClicked.emit()

    def wheelEvent(self, ev):
        d = 1 if ev.angleDelta().y() > 0 else -1
        mult = 10 if ev.modifiers() & Qt.KeyboardModifier.ShiftModifier else 1
        self._emit(d * mult)
        ev.accept()

    def keyPressEvent(self, ev):
        k = ev.key()
        if k in (Qt.Key.Key_Up, Qt.Key.Key_Right):
            self._emit(1)
        elif k in (Qt.Key.Key_Down, Qt.Key.Key_Left):
            self._emit(-1)
        elif k == Qt.Key.Key_PageUp:
            self._emit(10)
        elif k == Qt.Key.Key_PageDown:
            self._emit(-10)
        else:
            super().keyPressEvent(ev)

    def focusInEvent(self, ev):
        self.update()
        super().focusInEvent(ev)

    def focusOutEvent(self, ev):
        self.update()
        super().focusOutEvent(ev)

    def paintEvent(self, ev):
        import math
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        c, r = self._center(), self._radius()
        # tick ring
        p.setPen(QPen(QColor("#33424e"), 1.2))
        for i in range(self.DETENTS):
            a = math.radians(i * 360 / self.DETENTS)
            p.drawLine(QPointF(c.x() + math.sin(a) * (r + 1), c.y() - math.cos(a) * (r + 1)),
                       QPointF(c.x() + math.sin(a) * (r + 4 if i % 6 == 0 else r + 2.5),
                               c.y() - math.cos(a) * (r + 4 if i % 6 == 0 else r + 2.5)))
        # knob body
        g = QLinearGradient(QPointF(c.x(), c.y() - r), QPointF(c.x(), c.y() + r))
        g.setColorAt(0, QColor("#2a3946"))
        g.setColorAt(1, QColor("#0e151b"))
        p.setBrush(g)
        p.setPen(QPen(QColor("#3b9bd1") if self.hasFocus() else QColor("#22303c"), 1.5))
        p.drawEllipse(c, r - 2, r - 2)
        # grip dimples
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(255, 255, 255, 18))
        for i in range(12):
            a = math.radians(self.angle + i * 30 + 15)
            p.drawEllipse(QPointF(c.x() + math.sin(a) * (r - 7), c.y() - math.cos(a) * (r - 7)), 1.6, 1.6)
        # pointer
        a = math.radians(self.angle)
        p.setPen(QPen(self.color, 3, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        p.drawLine(QPointF(c.x() + math.sin(a) * (r - 15), c.y() - math.cos(a) * (r - 15)),
                   QPointF(c.x() + math.sin(a) * (r - 5), c.y() - math.cos(a) * (r - 5)))
        # labels
        f = QFont(self.font())
        f.setPointSizeF(8)
        f.setBold(True)
        p.setFont(f)
        p.setPen(QColor("#8fb3c9"))
        p.drawText(QRectF(56, 8, self.width() - 56, 16), Qt.AlignmentFlag.AlignLeft, self.title)
        p.setFont(mono_font(9.5, True))
        p.setPen(self.color)
        p.drawText(QRectF(56, 26, self.width() - 56, 18), Qt.AlignmentFlag.AlignLeft, self.caption)


class KHzSpin(QDoubleSpinBox):
    """Bandwidth box: shows '12.5 kHz', '40 kHz', '8.33 kHz' (no padded zeros), right-aligned."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setDecimals(2)
        self.setSuffix(" kHz")
        self.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        self.setMinimumWidth(104)
        self.setAccelerated(True)

    def textFromValue(self, v):
        return f"{v:.2f}".rstrip("0").rstrip(".")


class SignalMeter(QWidget):
    """Horizontal SNR bar with dBFS readout and squelch marker."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.snr = 0.0
        self.level = -120.0
        self.squelch = 0.0
        self.peak = 0.0
        self.mode = "snr"          # "snr" or "s" (S-units / dBm)
        self.cal_k = -8.0          # dBm = dBFS - rf_gain + cal_k  (rough RTL-SDR default until calibrated)
        self.rf_gain = 40.0        # dB; auto gain assumed ~40
        self.freq = 100e6
        self.setMinimumSize(170, 30)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)

    def set(self, level, snr, squelch, freq=None):
        self.level = level
        self.snr = max(0.0, snr)
        self.squelch = squelch
        if freq is not None:
            self.freq = freq
        self.peak = max(self._value(), self.peak - 0.6)
        self.update()

    def dbm(self):
        return self.level - self.rf_gain + self.cal_k

    def s_units(self):
        """IARU: S9 = -73 dBm below 30 MHz, -93 dBm above; 6 dB per S-unit."""
        s9 = -73.0 if self.freq < 30e6 else -93.0
        return 9 + (self.dbm() - s9) / 6.0

    def s_text(self):
        s = self.s_units()
        if s <= 9:
            return f"S{max(0, int(round(s)))}"
        return f"S9+{int(round((s - 9) * 6))}"

    def _value(self):
        """Bar position 0..60 for either scale (S-scale: S0..S9 then +60 dB)."""
        if self.mode == "s":
            s = self.s_units()
            return max(0.0, min(60.0, s / 9 * 30 if s <= 9 else 30 + (s - 9) * 6 / 2))
        return self.snr

    def paintEvent(self, ev):
        p = QPainter(self)
        w, h = self.width(), self.height()
        bar = QRectF(2, 3, w - 4, 12)
        p.fillRect(bar, QColor("#10171d"))
        frac = min(self._value() / 60.0, 1.0)
        g = QLinearGradient(bar.topLeft(), bar.topRight())
        g.setColorAt(0.0, QColor("#2e7d32"))
        g.setColorAt(0.5, QColor("#c0ca33"))
        g.setColorAt(1.0, QColor("#e53935"))
        p.fillRect(QRectF(bar.x(), bar.y(), bar.width() * frac, bar.height()), g)
        px = bar.x() + bar.width() * min(self.peak / 60.0, 1.0)
        p.setPen(QPen(QColor("#ffffff"), 1))
        p.drawLine(QPointF(px, bar.top()), QPointF(px, bar.bottom()))
        if self.squelch > 0 and self.mode == "snr":
            sx = bar.x() + bar.width() * min(self.squelch / 60.0, 1.0)
            p.setPen(QPen(QColor("#ffb300"), 2))
            p.drawLine(QPointF(sx, bar.top() - 2), QPointF(sx, bar.bottom() + 2))
        p.setPen(QColor("#33424e"))
        for db in range(0, 61, 10):
            x = bar.x() + bar.width() * db / 60
            p.drawLine(QPointF(x, bar.bottom()), QPointF(x, bar.bottom() + 3))
        p.setPen(QColor("#9fb3c2"))
        p.setFont(mono_font(8.5))
        if self.mode == "s":
            left = f"{self.s_text():6s} SNR {self.snr:4.1f} dB"
            right = f"{self.dbm():6.1f} dBm"
        else:
            left = f"SNR {self.snr:4.1f} dB"
            right = f"{self.level:6.1f} dBFS"
        p.drawText(QRectF(2, 17, w - 4, h - 17), Qt.AlignmentFlag.AlignLeft, left)
        p.drawText(QRectF(2, 17, w - 4, h - 17), Qt.AlignmentFlag.AlignRight, right)


class Led(QWidget):
    def __init__(self, text, color="#5cf2b0", parent=None):
        super().__init__(parent)
        self.text = text
        self.color = QColor(color)
        self.on = False
        self.setFixedSize(max(40, 7 * len(text) + 20), 22)

    def set(self, on):
        if on != self.on:
            self.on = on
            self.update()

    def paintEvent(self, ev):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        c = self.color if self.on else QColor("#26323b")
        p.setBrush(c)
        p.setPen(Qt.PenStyle.NoPen)
        p.drawEllipse(QRectF(3, 7, 8, 8))
        p.setPen(QColor("#e6edf3") if self.on else QColor("#56656f"))
        f = QFont(self.font())
        f.setPointSizeF(8.5)
        f.setBold(True)
        p.setFont(f)
        p.drawText(QRectF(14, 0, self.width() - 14, self.height()), Qt.AlignmentFlag.AlignVCenter, self.text)


class TuneViewBox(pg.ViewBox):
    """Wheel tunes; Ctrl+wheel zooms; left-click tunes; right-click opens a menu."""
    sigClick = pyqtSignal(float, object)   # x (MHz), mouse event
    sigWheel = pyqtSignal(int, int)        # direction, modifiers
    sigHover = pyqtSignal(float, float)
    sigVfoDrag = pyqtSignal(float, float, bool)   # start x, current x (MHz), finished

    def __init__(self, draggable=True):
        super().__init__(enableMenu=False)
        self.draggable = draggable
        self.setMouseEnabled(x=draggable, y=False)
        self.vfo_hit = None        # callable(x_mhz, mhz_per_px) -> True if x is on the active VFO
        self._vfo_drag_from = None

    def mouseDragEvent(self, ev, axis=None):
        # a left-drag that starts on (or right next to) the active VFO moves the VFO, even when its
        # passband is only a few pixels wide; anywhere else the spectrum pans (when zoomed)
        if ev.button() == Qt.MouseButton.LeftButton:
            if ev.isStart():
                x0 = self.mapSceneToView(ev.buttonDownScenePos()).x()
                px = self.viewPixelSize()[0]
                self._vfo_drag_from = x0 if (self.vfo_hit and self.vfo_hit(x0, px)) else None
            if self._vfo_drag_from is not None:
                x = self.mapSceneToView(ev.scenePos()).x()
                self.sigVfoDrag.emit(self._vfo_drag_from, x, ev.isFinish())
                if ev.isFinish():
                    self._vfo_drag_from = None
                ev.accept()
                return
        if not self.draggable:
            ev.accept()   # swallow: this view is fixed (e.g. the waterfall)
            return
        super().mouseDragEvent(ev, axis)

    def wheelEvent(self, ev, axis=None):
        d = 1 if ev.delta() > 0 else -1
        mods = ev.modifiers()
        if mods & Qt.KeyboardModifier.ControlModifier:
            pt = self.mapToView(ev.pos())
            s = 0.8 if d > 0 else 1.25
            self.scaleBy(x=s, y=1, center=pt)
        else:
            self.sigWheel.emit(d, int(mods.value) if hasattr(mods, "value") else int(mods))
        ev.accept()

    def mouseClickEvent(self, ev):
        if ev.button() in (Qt.MouseButton.LeftButton, Qt.MouseButton.RightButton):
            pt = self.mapSceneToView(ev.scenePos())
            self.sigClick.emit(pt.x(), ev)
            ev.accept()
        else:
            super().mouseClickEvent(ev)


def speed_up_plot(plot, curves=()):
    """Make a pyqtgraph plot cheap to redraw 20-30 times a second.

    * Axes (with their grid lines) are drawn once into a cached pixmap and reused until the
      range or size changes, instead of re-rendering every label on every frame.
    * Curves are thinned to about one point per screen pixel (keeping peaks), and only the
      visible part is drawn when zoomed in.
    """
    from PyQt6.QtWidgets import QGraphicsItem
    for name in ("left", "bottom", "right", "top"):
        ax = plot.getAxis(name)
        if ax is not None:
            ax.setCacheMode(QGraphicsItem.CacheMode.DeviceCoordinateCache)
    for c in curves:
        c.setDownsampling(auto=True, method="peak")
        c.setClipToView(True)

