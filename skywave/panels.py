"""Bottom panels: audio spectrum + waterfall (like HDSDR/Gqrx) and signal history (like SDR Console)."""
from __future__ import annotations

import collections
import csv
import time

import numpy as np
import pyqtgraph as pg
from PyQt6.QtCore import QRectF, Qt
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
    ROWS = 120

    def __init__(self, parent=None):
        super().__init__(parent)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        title = QLabel("Audio spectrum")
        title.setObjectName("dim")
        lay.addWidget(title)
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
        self.p.setYRange(-110, -10, padding=0)
        self.p.getAxis("left").setTicks([[(-100, "-100"), (-60, "-60"), (-20, "-20")]])
        self.set_max_khz(6)
        self.img = pg.ImageItem()
        self.w.addItem(self.img)
        self.img.setLookupTable(pg.colormap.get("inferno").getLookupTable(nPts=256))
        self.cols = len(self.freqs)
        self.wf = np.full((self.ROWS, self.cols), -140.0, np.float32)
        self.w.setYRange(0, self.ROWS, padding=0)
        self.glw.ci.layout.setRowStretchFactor(0, 3)
        self.glw.ci.layout.setRowStretchFactor(1, 2)
        self.avg = None

    def set_max_khz(self, k):
        self.max_khz = k
        self.p.setXRange(0, k, padding=0)

    def update_frame(self, afft):
        if afft is None:
            return
        self.avg = afft if self.avg is None else 0.5 * self.avg + 0.5 * afft
        self.curve.setData(self.freqs, self.avg)
        self.wf[1:] = self.wf[:-1]
        self.wf[0] = afft
        self.img.setImage(self.wf, autoLevels=False, levels=(-105, -35))
        self.img.setRect(QRectF(0, 0, self.freqs[-1], self.ROWS))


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
