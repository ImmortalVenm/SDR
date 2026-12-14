"""Bottom panels: audio spectrum + waterfall (like HDSDR/Gqrx) and signal history (like SDR Console)."""
from __future__ import annotations

import collections
import csv
import time

import numpy as np
import pyqtgraph as pg
from PyQt6.QtCore import QRectF, Qt, pyqtSignal
from PyQt6.QtWidgets import QHBoxLayout, QLabel, QPushButton, QComboBox, QVBoxLayout, QWidget

from .dsp import AUDIO_RATE


def _style(p):
    p.showGrid(x=True, y=True, alpha=0.12)
    for ax in ("left", "bottom"):
        p.getAxis(ax).setTextPen("#7f93a3")
        p.getAxis(ax).setPen("#24313b")
    p.hideButtons()
    p.setMenuEnabled(False)


class AudioView(QWidget):
    """Zoom view under the spectrum (like SDR#'s Zoom FFT). Three views:
      Audio   – spectrum of the sound you hear (0–6 kHz, or 0–16 kHz for WFM)
      Channel – close-up of the tuned channel before the channel filter, with the filter edges
      FM MPX  – WFM only: the FM baseband with the 19 kHz stereo pilot, the 38 kHz stereo
                sub-channel (23–53 kHz) and RDS at 57 kHz."""
    ROWS = 120
    KINDS = [("Audio", None), ("Channel (IF)", "if"), ("FM MPX (WFM)", "mpx")]
    viewChanged = pyqtSignal(object)        # None / "if" / "mpx"

    def __init__(self, parent=None):
        super().__init__(parent)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        top = QHBoxLayout()
        title = QLabel("Zoom")
        title.setObjectName("dim")
        top.addWidget(title)
        self.kind_combo = QComboBox()
        for name, k in self.KINDS:
            self.kind_combo.addItem(name, k)
        self.kind_combo.setToolTip("Audio: the sound you hear.\n"
                                   "Channel (IF): a close-up of the tuned channel, with the filter edges.\n"
                                   "FM MPX: for WFM, the stereo pilot (19 kHz), stereo (38 kHz) and RDS (57 kHz).")
        self.kind_combo.currentIndexChanged.connect(self._kind_changed)
        top.addWidget(self.kind_combo)
        self.note = QLabel("")
        self.note.setObjectName("dim")
        top.addWidget(self.note, 1)
        lay.addLayout(top)
        self.glw = pg.GraphicsLayoutWidget()
        self.glw.setBackground("#080c10")
        self.glw.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        lay.addWidget(self.glw)
        self.p = self.glw.addPlot(row=0, col=0)
        self.w = self.glw.addPlot(row=1, col=0)
        _style(self.p)
        _style(self.w)
        self.w.setXLink(self.p)
        self.w.hideAxis("bottom")
        self.w.getAxis("left").setStyle(showValues=False)
        self.w.invertY(True)
        self.p.getAxis("left").setWidth(36)
        self.w.getAxis("left").setWidth(36)
        self.p.setMouseEnabled(x=False, y=False)
        self.w.setMouseEnabled(x=False, y=False)
        self.p.setLabel("bottom", "kHz")
        self.freqs = np.fft.rfftfreq(2048, 1 / AUDIO_RATE) / 1e3
        self.curve = self.p.plot(pen=pg.mkPen("#5cf2b0", width=1), fillLevel=-140, brush=(92, 242, 176, 35))
        from .widgets import speed_up_plot
        speed_up_plot(self.p, (self.curve,))
        speed_up_plot(self.w)
        # passband edges (Channel view) and MPX markers
        self.edges = [pg.InfiniteLine(angle=90, pen=pg.mkPen("#ff6b6b", width=1, style=Qt.PenStyle.DashLine))
                      for _ in range(2)]
        self.marks = []
        for khz, txt in ((19, "pilot 19"), (38, "stereo 38"), (57, "RDS 57")):
            ln = pg.InfiniteLine(pos=khz, angle=90, pen=pg.mkPen((255, 204, 102, 120), width=1))
            lb = pg.TextItem(txt, color=(255, 204, 102, 200), anchor=(0.5, 0))
            self.marks.append((ln, lb, khz))
        for it in self.edges:
            self.p.addItem(it)
            it.setVisible(False)
        for ln, lb, _ in self.marks:
            self.p.addItem(ln)
            self.p.addItem(lb, ignoreBounds=True)
            ln.setVisible(False)
            lb.setVisible(False)
        self.p.setYRange(-110, -10, padding=0)
        self.img = pg.ImageItem()
        self.w.addItem(self.img)
        self.img.setLookupTable(pg.colormap.get("inferno").getLookupTable(nPts=256))
        self.w.setYRange(0, self.ROWS, padding=0)
        self.glw.ci.layout.setRowStretchFactor(0, 3)
        self.glw.ci.layout.setRowStretchFactor(1, 2)
        self.kind = None
        self.max_khz = 6
        self._reset(len(self.freqs))
        self.set_max_khz(6)

    def _reset(self, cols):
        self.cols = cols
        self.wf = np.full((self.ROWS, cols), -140.0, np.float32)
        self.avg = None
        self.floor = None

    def _kind_changed(self):
        self.kind = self.kind_combo.currentData()
        self._reset(len(self.freqs) if self.kind is None else 1)
        for it in self.edges:
            it.setVisible(False)
        for ln, lb, _ in self.marks:
            ln.setVisible(self.kind == "mpx")
            lb.setVisible(self.kind == "mpx")
        if self.kind is None:
            self.p.getAxis("left").setTicks([[(-100, "-100"), (-60, "-60"), (-20, "-20")]])
            self.p.setYRange(-110, -10, padding=0)
            self.set_max_khz(self.max_khz)
        else:
            self.p.getAxis("left").setTicks(None)
        self.note.setText("")
        self.viewChanged.emit(self.kind)

    def set_kind(self, kind):
        i = next((j for j, (_, k) in enumerate(self.KINDS) if k == kind), 0)
        self.kind_combo.setCurrentIndex(i)

    def set_max_khz(self, k):
        self.max_khz = k
        if self.kind is None:
            self.p.setXRange(0, k, padding=0)

    def update_frame(self, afft, tap=None, mode=None, bw=None):
        if self.kind is None:
            self._draw(self.freqs, afft, (-105, -35))
            return
        if self.kind == "mpx" and mode != "WFM":
            self.note.setText("FM MPX needs WFM (FM broadcast)")
            return
        if tap is None or tap.get("kind") != self.kind:
            return
        self.note.setText(f"{tap['rate']/1e3:g} kHz wide" if self.kind == "if" else "")
        khz, db = tap["khz"], tap["db"]
        if self.cols != len(khz):
            self._reset(len(khz))
            lo, hi = float(khz[0]), float(khz[-1])
            self.p.setXRange(0 if self.kind == "mpx" else lo, 100 if self.kind == "mpx" else hi, padding=0)
        if self.kind == "if" and bw:
            if mode == "USB":
                a, b = 0.2, bw / 1e3
            elif mode == "LSB":
                a, b = -bw / 1e3, -0.2
            else:
                a, b = -bw / 2e3, bw / 2e3
            for it, x in zip(self.edges, (a, b)):
                it.setValue(x)
                it.setVisible(True)
        # follow the noise floor so weak and strong signals both fit
        fl = float(np.percentile(db, 20))
        self.floor = fl if self.floor is None else self.floor + 0.1 * (fl - self.floor)
        lo, hi = self.floor - 10, self.floor + 70
        self.p.setYRange(lo, hi, padding=0)
        t0 = int(np.ceil(lo / 10.0)) * 10
        self.p.getAxis("left").setTicks([[(v, f"{v}") for v in (t0, t0 + 30, t0 + 60)]])
        for ln, lb, k in self.marks:
            lb.setPos(k, hi)
        self._draw(khz, db, (self.floor - 3, self.floor + 45))

    def _draw(self, x, y, levels):
        if y is None:
            return
        self.avg = y if self.avg is None or len(self.avg) != len(y) else 0.5 * self.avg + 0.5 * y
        self.curve.setData(x, self.avg)
        if self.wf.shape[1] != len(y):
            self._reset(len(y))
        self.wf[1:] = self.wf[:-1]
        self.wf[0] = y
        self.img.setImage(self.wf, autoLevels=False, levels=levels)
        self.img.setRect(QRectF(float(x[0]), 0, float(x[-1] - x[0]), self.ROWS))


class HistoryView(QWidget):
    """Signal level/SNR of the active VFO over time, with CSV logging."""

    def __init__(self, parent=None):
        super().__init__(parent)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        top = QHBoxLayout()
        lbl = QLabel("Signal history")
        lbl.setObjectName("dim")
        top.addWidget(lbl)
        top.addStretch(1)
        self.span = QComboBox()
        for name, secs in (("1 min", 60), ("5 min", 300), ("15 min", 900), ("1 hour", 3600)):
            self.span.addItem(name, secs)
        self.span.setCurrentIndex(1)
        top.addWidget(self.span)
        self.log_btn = QPushButton("Log to CSV")
        self.log_btn.setCheckable(True)
        self.log_btn.setToolTip("Append a timestamped level reading every 0.1 s to a CSV file")
        top.addWidget(self.log_btn)
        self.export_btn = QPushButton("Export…")
        top.addWidget(self.export_btn)
        lay.addLayout(top)
        self.pw = pg.PlotWidget()
        self.pw.setBackground("#080c10")
        self.pw.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        _style(self.pw.getPlotItem())
        from .widgets import speed_up_plot
        speed_up_plot(self.pw.getPlotItem())
        self.pw.setLabel("bottom", "seconds ago")
        self.pw.getAxis("left").setWidth(36)
        self.pw.addLegend(offset=(6, 4), labelTextColor="#9fb3c2")
        self.c_lvl = self.pw.plot(pen=pg.mkPen("#7fd4ff", width=1.2), name="level dBFS")
        self.c_snr = self.pw.plot(pen=pg.mkPen("#ffb347", width=1.2), name="SNR dB")
        self.pw.setMouseEnabled(x=False, y=False)
        lay.addWidget(self.pw)
        self.data = collections.deque(maxlen=36_000)  # (t, freq, level, snr) at 10 Hz, 1 hour
        self._last = 0.0
        self._logfile = None
        self._writer = None
        self._redraw = 0

    def add(self, t, freq, level, snr):
        if t - self._last < 0.1:
            return
        self._last = t
        self.data.append((t, freq, level, snr))
        if self._writer:
            self._writer.writerow([time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(t)) + f".{int(t*10)%10}",
                                   f"{freq/1e6:.6f}", f"{level:.1f}", f"{snr:.1f}"])
        self._redraw += 1
        if self._redraw % 3:
            return
        span = self.span.currentData()
        recent = list(self.data)[-int(span * 10 + 10):]
        arr = np.array([d for d in recent if d[0] >= t - span])
        if len(arr) < 2:
            return
        x = arr[:, 0] - t
        self.c_lvl.setData(x, arr[:, 2])
        self.c_snr.setData(x, arr[:, 3])
        self.pw.setXRange(-span, 0, padding=0)

    def start_log(self, path):
        self.stop_log()
        self._logfile = open(path, "a", newline="", encoding="utf-8")
        self._writer = csv.writer(self._logfile)
        if self._logfile.tell() == 0:
            self._writer.writerow(["time", "freq_mhz", "level_dbfs", "snr_db"])

    def stop_log(self):
        if self._logfile:
            self._logfile.close()
        self._logfile = None
        self._writer = None

    def export(self, path):
        with open(path, "w", newline="", encoding="utf-8") as fh:
            w = csv.writer(fh)
            w.writerow(["time", "freq_mhz", "level_dbfs", "snr_db"])
            for t, f, lv, sn in self.data:
                w.writerow([time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(t)), f"{f/1e6:.6f}",
                            f"{lv:.1f}", f"{sn:.1f}"])
