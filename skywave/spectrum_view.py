"""Spectrum + waterfall display with tuning overlays, band plan and bookmark markers."""
from __future__ import annotations

import time

import numpy as np
import pyqtgraph as pg
from PyQt6.QtCore import QRectF, Qt, QTimer, pyqtSignal
from PyQt6.QtWidgets import QVBoxLayout, QWidget

from .bandplan import bands_in
from .widgets import TuneViewBox

WF_ROWS = 360
WF_COLS = 1024


def _cached_text(*a, **kw):
    """A pyqtgraph TextItem whose text is rendered once into a pixmap, not on every frame."""
    from PyQt6.QtWidgets import QGraphicsItem
    t = pg.TextItem(*a, **kw)
    t.textItem.setCacheMode(QGraphicsItem.CacheMode.DeviceCoordinateCache)
    return t


def _pool_max(x, cols):
    n = len(x)
    if n <= cols:
        return x
    k = n // cols
    return x[: k * cols].reshape(cols, k).max(axis=1)


class SpectrumView(QWidget):
    tuneRequested = pyqtSignal(float)          # Hz
    wheelTune = pyqtSignal(int, int)           # dir, modifiers
    contextRequested = pyqtSignal(float, object)  # Hz, global QPoint
    vfoSelected = pyqtSignal(int)
    vfoDragged = pyqtSignal(int, float)        # id, Hz
    bwDragged = pyqtSignal(float)              # Hz (active VFO)

    def __init__(self, parent=None):
        super().__init__(parent)
        pg.setConfigOptions(antialias=False, imageAxisOrder="row-major")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        self.glw = pg.GraphicsLayoutWidget()
        self.glw.setBackground("#080c10")
        self.glw.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        lay.addWidget(self.glw)

        self.vb1 = TuneViewBox()
        self.vb2 = TuneViewBox(draggable=False)   # waterfall is fixed; it only follows the spectrum's zoom
        self.p1 = self.glw.addPlot(row=0, col=0, viewBox=self.vb1)
        self.p2 = self.glw.addPlot(row=1, col=0, viewBox=self.vb2)
        self.glw.ci.layout.setRowStretchFactor(0, 2)
        self.glw.ci.layout.setRowStretchFactor(1, 3)
        self.glw.ci.layout.setSpacing(0)
        self.p2.setXLink(self.p1)
        for p in (self.p1, self.p2):
            p.showGrid(x=True, y=(p is self.p1), alpha=0.12)
            p.getAxis("left").setWidth(44)
            for ax in ("left", "bottom"):
                p.getAxis(ax).setTextPen("#7f93a3")
                p.getAxis(ax).setPen("#24313b")
            p.hideButtons()
        self.p1.setLabel("bottom", "MHz")
        self.p2.hideAxis("bottom")
        self.p2.getAxis("left").setStyle(showValues=False)
        self.p2.getAxis("left").setTicks([[]])
        self.p2.invertY(True)
        self.p2.setYRange(0, WF_ROWS, padding=0)
        self.vb2.setLimits(yMin=0, yMax=WF_ROWS, minYRange=WF_ROWS, maxYRange=WF_ROWS)

        # spectrum curves
        self.peak_curve = self.p1.plot(pen=pg.mkPen("#ffcc66", width=1))
        self.peak_curve.setVisible(False)
        self.curve = self.p1.plot(pen=pg.mkPen("#7fd4ff", width=1.2),
                                  fillLevel=-300, brush=(80, 170, 230, 45))
        self.noise_line = pg.InfiniteLine(angle=0, pen=pg.mkPen("#3d5466", style=Qt.PenStyle.DashLine))
        self.p1.addItem(self.noise_line)
        from .widgets import speed_up_plot
        speed_up_plot(self.p1, (self.curve, self.peak_curve))
        speed_up_plot(self.p2)

        # waterfall
        self.img = pg.ImageItem()
        self.p2.addItem(self.img)
        self.wf = np.full((WF_ROWS, WF_COLS), -200.0, np.float32)
        self.row_t = np.zeros(WF_ROWS)
        self.time_marks = True
        self._tm_items = []
        for _ in range(16):
            t = _cached_text("", color=(220, 230, 240, 170), anchor=(0, 0.5))
            t.setZValue(40)
            self.p2.addItem(t, ignoreBounds=True)
            self._tm_items.append(t)
        self.set_colormap("inferno")

        # per-VFO overlays, created on demand in set_vfos()
        self._vfo_items = {}
        self._vfos = []
        self._edges = []
        for side in (0, 1):
            e = pg.InfiniteLine(angle=90, movable=True, pen=pg.mkPen((255, 255, 255, 0), width=6),
                                hoverPen=pg.mkPen((255, 255, 255, 120), width=2))
            e.setZValue(25)
            e.setCursor(Qt.CursorShape.SizeHorCursor)
            e.sigDragged.connect(self._edge_dragged)
            self.p1.addItem(e)
            self._edges.append(e)
        self.stopped_text = _cached_text("", color="#9fb3c2", anchor=(0.5, 0.5))
        self.stopped_text.setZValue(50)
        self.p1.addItem(self.stopped_text, ignoreBounds=True)
        self.rds_text = _cached_text("", color="#9fe6ff", anchor=(1, 0))
        self.rds_text.setZValue(30)
        self.p1.addItem(self.rds_text, ignoreBounds=True)

        self.hover = _cached_text("", color="#cfe3f1", anchor=(0, 1))
        self.hover.setZValue(30)
        self.p1.addItem(self.hover, ignoreBounds=True)
        self.p1.scene().sigMouseMoved.connect(self._mouse_moved)

        self._band_items = []
        self._bm_items = []
        self.bookmarks = []
        self.show_bands = True
        self.show_bookmarks = True
        self.peak_hold = False
        self.peak_decay = 0.3
        self.db_min, self.db_max = -110.0, -20.0
        self.wf_auto = True
        self.wf_levels = (-110.0, -40.0)
        self.wf_contrast = 50          # 0 = soft … 100 = only strong signals stand out
        self.style = "fill"            # line / fill / gradient / solid
        self.peak_marks = False
        self._pm_items = []
        self.center = None
        self.fs = None
        self.n = None
        self.freqs = None
        self._peak = None
        self._last_db = None
        self._overlay_timer = QTimer(self, singleShot=True, interval=120, timeout=self._rebuild_overlays)
        self.vb1.sigXRangeChanged.connect(lambda *a: self._overlay_timer.start())
        self.vb1.sigXRangeChanged.connect(lambda *a: self._update_edges())
        for vb in (self.vb1, self.vb2):
            vb.vfo_hit = self._vfo_hit
            vb.sigVfoDrag.connect(self._vfo_drag)
        self._drag_offset = 0.0
        self.vb1.sigClick.connect(self._click)
        self.vb2.sigClick.connect(self._click)
        self.vb1.sigWheel.connect(self.wheelTune)
        self.vb2.sigWheel.connect(self.wheelTune)
        self.set_db_range(self.db_min, self.db_max)

    # ------------------------------------------------------------- settings
    def set_colormap(self, name):
        try:
            cm = pg.colormap.get(name)
        except Exception:
            cm = pg.colormap.get("inferno")
        self.img.setLookupTable(cm.getLookupTable(nPts=256))

    def set_db_range(self, lo, hi):
        self.db_min, self.db_max = float(lo), float(hi)
        self.p1.setYRange(self.db_min, self.db_max, padding=0)
        self.curve.setFillLevel(self.db_min - 50)
        self._apply_style()
        self._overlay_timer.start()

    STYLES = [("Line + light fill", "fill"), ("Line only", "line"), ("Gradient fill", "gradient"),
              ("Solid fill", "solid")]

    def set_style(self, style):
        self.style = style if style in dict((b, a) for a, b in self.STYLES) else "fill"
        self._apply_style()

    def _apply_style(self):
        from PyQt6.QtGui import QBrush, QColor, QLinearGradient
        st = getattr(self, "style", "fill")
        c = self.curve
        if st == "line":
            c.setFillLevel(None)
            c.setBrush(None)
            return
        c.setFillLevel(self.db_min - 50)
        if st == "gradient":
            # in data coordinates: dark blue at the floor, warm at the top of the scale
            g = QLinearGradient(0, self.db_min, 0, self.db_max)
            g.setColorAt(0.0, QColor(30, 80, 160, 40))
            g.setColorAt(0.5, QColor(60, 190, 220, 120))
            g.setColorAt(1.0, QColor(255, 200, 90, 200))
            c.setBrush(QBrush(g))
        elif st == "solid":
            c.setBrush(pg.mkBrush(70, 150, 215, 150))
        else:
            c.setBrush(pg.mkBrush(80, 170, 230, 45))

    def set_wf_contrast(self, v):
        self.wf_contrast = int(v)

    def set_peak_marks(self, on):
        self.peak_marks = bool(on)
        if not on:
            for dot, txt in self._pm_items:
                dot.setVisible(False)
                txt.setVisible(False)

    def _update_peak_marks(self, db, noise_db):
        """Small markers on the strongest signals in view (up to 6), with their frequency."""
        if not self._pm_items:
            for _ in range(6):
                dot = pg.ScatterPlotItem(size=9, pen=pg.mkPen("#ffcc66", width=1.5), brush=None, symbol="o")
                txt = _cached_text("", color="#ffd98a", anchor=(0.5, 1.15))
                for it in (dot, txt):
                    it.setZValue(35)
                    self.p1.addItem(it, ignoreBounds=True)
                self._pm_items.append((dot, txt))
        (v0, v1), _ = self.vb1.viewRange()
        f = self.freqs
        i0, i1 = np.searchsorted(f, v0), np.searchsorted(f, v1)
        found = []
        if i1 - i0 > 8:
            seg = db[i0:i1]
            cols = min(600, len(seg))
            k = len(seg) // cols
            pooled = seg[:k * cols].reshape(cols, k).max(axis=1)
            arg = seg[:k * cols].reshape(cols, k).argmax(axis=1) + np.arange(cols) * k + i0
            thr = noise_db + 10
            gap = max(3, cols // 15)            # keep markers apart (one per signal, not per wiggle)
            for j in np.argsort(pooled)[::-1]:
                if pooled[j] < thr or len(found) >= len(self._pm_items):
                    break
                if all(abs(j - q) > gap for q, _ in found):
                    found.append((j, arg[j]))
        for n, (dot, txt) in enumerate(self._pm_items):
            if n < len(found):
                i = found[n][1]
                dot.setData([f[i]], [db[i]])
                txt.setText(f"{f[i]:.4f}")
                txt.setPos(f[i], db[i])
                dot.setVisible(True)
                txt.setVisible(True)
            else:
                dot.setVisible(False)
                txt.setVisible(False)

    def set_peak_hold(self, on):
        self.peak_hold = on
        self._peak = None
        self.peak_curve.setVisible(on)

    def set_overlays(self, bands=None, bookmarks=None):
        if bands is not None:
            self.show_bands = bands
        if bookmarks is not None:
            self.show_bookmarks = bookmarks
        self._rebuild_overlays()

    def set_bookmarks(self, bms):
        self.bookmarks = list(bms)
        self._rebuild_overlays()

    def clear_waterfall(self):
        self._wf2.fill(-200)

    # ------------------------------------------------------------- updates
    @staticmethod
    def passband(freq, mode, bw):
        if mode == "USB":
            return freq + 200, freq + bw
        if mode == "LSB":
            return freq - bw, freq - 200
        return freq - bw / 2, freq + bw / 2

    def set_vfos(self, vfos):
        """vfos: list of dicts id, freq, mode, bw, name, color, active."""
        self._vfos = vfos
        ids = {v["id"] for v in vfos}
        for vid in list(self._vfo_items):
            if vid not in ids:
                for it, plot in self._vfo_items.pop(vid):
                    plot.removeItem(it)
        for v in vfos:
            items = self._vfo_items.get(v["id"])
            col = pg.mkColor(v["color"])
            if items is None:
                line = pg.InfiniteLine(angle=90, movable=True, hoverPen=pg.mkPen("#ffffff", width=2))
                # grab handles at the top and bottom of the spectrum make a thin VFO easy to catch
                line.addMarker("v", position=0.97, size=14)
                line.addMarker("^", position=0.03, size=14)
                line.setCursor(Qt.CursorShape.SizeHorCursor)
                line.sigDragged.connect(lambda l, vid=v["id"]: self.vfoDragged.emit(vid, l.value() * 1e6))
                line.sigPositionChangeFinished.connect(
                    lambda l, vid=v["id"]: self.vfoDragged.emit(vid, l.value() * 1e6))
                r1 = pg.LinearRegionItem(movable=False, pen=pg.mkPen(None))
                r2 = pg.LinearRegionItem(movable=False, pen=pg.mkPen(None))
                line2 = pg.InfiniteLine(angle=90, movable=False)
                lbl = _cached_text("", anchor=(0, 1))
                for it in (r1, r2):
                    it.setZValue(5)
                line.setZValue(20)
                lbl.setZValue(21)
                items = [(r1, self.p1), (r2, self.p2), (line, self.p1), (line2, self.p2), (lbl, self.p1)]
                for it, plot in items:
                    plot.addItem(it, ignoreBounds=isinstance(it, pg.TextItem))
                self._vfo_items[v["id"]] = items
            (r1, _), (r2, _), (line, _), (line2, _), (lbl, _) = items
            a = 255 if v["active"] else 150
            fill1 = pg.mkColor(col)
            fill1.setAlpha(48 if v["active"] else 26)
            fill2 = pg.mkColor(col)
            fill2.setAlpha(30 if v["active"] else 16)
            r1.setBrush(fill1)
            r2.setBrush(fill2)
            for ln in r1.lines + r2.lines:
                ln.setPen(pg.mkPen((col.red(), col.green(), col.blue(), 90)))
            line.setPen(pg.mkPen((col.red(), col.green(), col.blue(), a), width=1.6 if v["active"] else 1))
            line2.setPen(pg.mkPen((col.red(), col.green(), col.blue(), 140), width=1))
            x = v["freq"] / 1e6
            if not line.moving:
                line.setValue(x)
            line2.setValue(x)
            lo, hi = self.passband(v["freq"], v["mode"], v["bw"])
            r1.setRegion((lo / 1e6, hi / 1e6))
            r2.setRegion((lo / 1e6, hi / 1e6))
            lbl.setText(v["name"])
            lbl.setColor(col)
            lbl.setPos(hi / 1e6, self.db_min + (self.db_max - self.db_min) * 0.06)
            if v["active"]:
                for e, xx in zip(self._edges, (lo, hi)):
                    if not e.moving:
                        e.setValue(xx / 1e6)
                self._active_vfo = v
        self._update_edges()

    def _update_edges(self):
        """Bandwidth handles only when the passband is wide enough on screen to tell them
        apart from the VFO line; otherwise they'd steal the drag meant for the VFO."""
        v = getattr(self, "_active_vfo", None)
        if v is None:
            return
        px = self.vb1.viewPixelSize()[0] or 1e-9
        lo, hi = self.passband(v["freq"], v["mode"], v["bw"])
        wide = (hi - lo) / 1e6 / px >= 36
        for e in self._edges:
            if e.moving:
                continue
            e.setVisible(wide)

    def _vfo_hit(self, x, px):
        v = getattr(self, "_active_vfo", None)
        if v is None:
            return False
        lo, hi = self.passband(v["freq"], v["mode"], v["bw"])
        tol = 10 * px
        if lo / 1e6 - tol <= x <= hi / 1e6 + tol:
            self._drag_offset = v["freq"] / 1e6 - x
            return True
        return False

    def _vfo_drag(self, x0, x, finished):
        v = getattr(self, "_active_vfo", None)
        if v is not None:
            self.vfoDragged.emit(v["id"], (x + self._drag_offset) * 1e6)

    def set_tuning(self, vfo, mode, bw):  # single-VFO convenience
        self.set_vfos([dict(id=0, freq=vfo, mode=mode, bw=bw, name="", color="#ff5a5a", active=True)])

    def _edge_dragged(self, line):
        v = getattr(self, "_active_vfo", None)
        if v is None:
            return
        d = abs(line.value() * 1e6 - v["freq"])
        bw = d if v["mode"] in ("USB", "LSB") else 2 * d
        self.bwDragged.emit(bw)

    def set_rds(self, info):
        if not info or not (info.get("ps") or info.get("call")):
            self.rds_text.setText("")
            return
        head = " · ".join(x for x in (info.get("call"), info.get("ps"), info.get("pty")) if x)
        rt = " ".join((info.get("rt") or "").split())       # tidy RadioText's padding spaces
        if len(rt) > 64:                                   # keep long song titles from sprawling
            rt = rt[:63].rstrip() + "…"
        self.rds_text.setText(head + ("\n" + rt if rt else ""))
        (v0, v1), _ = self.vb1.viewRange()
        self.rds_text.setPos(v1, self.db_max - (self.db_max - self.db_min) * 0.12)

    def set_stopped(self, stopped, text=None):
        """Show a hint over the spectrum while the radio isn't running."""
        if not stopped:
            self.stopped_text.setText("")
            return
        f = self.stopped_text.textItem.font()
        f.setPointSize(13)
        self.stopped_text.setFont(f)
        self.stopped_text.setText(text or "Radio stopped — press ▶ Start (or Space)")
        (v0, v1), _ = self.vb1.viewRange()
        self.stopped_text.setPos((v0 + v1) / 2, (self.db_min + self.db_max) / 2)
        self.curve.setData([], [])
        self.peak_curve.setData([], [])

    def set_waterfall_visible(self, on):
        self.p2.setVisible(on)
        self.glw.ci.layout.setRowStretchFactor(1, 3 if on else 0)

    def update_frame(self, fr):
        lin = fr["lin"]
        center, fs, n = fr["center"], fr["fs"], len(lin)
        db = 10.0 * np.log10(lin + 1e-20)
        if (center, fs, n) != (self.center, self.fs, self.n):
            self._retuned(center, fs, n, fr["vfo"])
        self.curve.setData(self.freqs, db)
        if self.peak_hold:
            if self._peak is None or len(self._peak) != n:
                self._peak = db
            else:
                self._peak = np.maximum(self._peak - self.peak_decay, db)
            self.peak_curve.setData(self.freqs, self._peak)
        noise_db = 10 * np.log10(fr["noise_bin"])
        self.noise_line.setValue(noise_db)
        if self.peak_marks:
            self._update_peak_marks(db, noise_db)
        # waterfall
        row = _pool_max(db, WF_COLS)
        if len(row) != self.wf.shape[1]:
            self.wf = np.full((WF_ROWS, len(row)), -200.0, np.float32)
        self._wf_push(row)
        self.row_t[1:] = self.row_t[:-1]
        self.row_t[0] = time.time()
        self._update_time_marks()
        c = self.wf_contrast
        if self.wf_auto:
            lo = noise_db - 4
            hi = noise_db + 80 - 0.6 * c          # contrast 50 -> noise + 50 dB, as before
            a, b = self.wf_levels
            self.wf_levels = (a + 0.1 * (lo - a), b + 0.1 * (hi - b))
        else:   # follow the spectrum's scale; contrast squeezes the top
            span = self.db_max - self.db_min
            self.wf_levels = (self.db_min, self.db_min + max(10.0, span * (1.0 - 0.007 * c)))
        self.img.setImage(self.wf, autoLevels=False, levels=self.wf_levels)
        self.img.setRect(QRectF((center - fs / 2) / 1e6, 0, fs / 1e6, WF_ROWS))

    def _update_time_marks(self, every=5):
        items = self._tm_items
        if not self.time_marks or not self.p2.isVisible():
            for it in items:
                it.setText("")
            return
        t = self.row_t
        k = np.floor(t / every)
        rows = np.nonzero((k[:-1] != k[1:]) & (t[1:] > 0))[0]
        (v0, _), _ = self.vb2.viewRange()
        for i, it in enumerate(items):
            if i < len(rows):
                r = rows[i]
                it.setText(time.strftime("%H:%M:%S", time.localtime(k[r] * every)))
                it.setPos(v0, r + 0.5)
            else:
                it.setText("")

    def _retuned(self, center, fs, n, vfo):
        old_c, old_fs = self.center, self.fs
        self.center, self.fs, self.n = center, fs, n
        self.freqs = (center + (np.arange(n) - n / 2) * fs / n) / 1e6
        self._peak = None
        # shift waterfall history so it stays aligned in absolute frequency
        cols = self.wf.shape[1]
        if old_c is not None and old_fs == fs:
            shift = int(round((old_c - center) / (fs / cols)))
            if abs(shift) >= cols:
                self._wf2.fill(-200)
            elif shift > 0:
                self.wf[:, shift:] = self.wf[:, :-shift].copy()
                self.wf[:, :shift] = -200
            elif shift < 0:
                self.wf[:, :shift] = self.wf[:, -shift:].copy()
                self.wf[:, shift:] = -200
            self._wf_sync()
        else:
            self._wf2.fill(-200)
        lo, hi = (center - fs / 2) / 1e6, (center + fs / 2) / 1e6
        self.vb1.setLimits(xMin=lo, xMax=hi)
        self.vb2.setLimits(xMin=lo, xMax=hi)
        (v0, v1), = [self.vb1.viewRange()[0]]
        span = v1 - v0
        full = fs / 1e6
        if old_fs != fs or span >= full * 0.98 or span <= 0:
            self.p1.setXRange(lo, hi, padding=0)
        else:  # keep zoom; recentre on VFO if it left the view
            x = vfo / 1e6
            if not (v0 < x < v1) or v0 < lo or v1 > hi:
                a = min(max(x - span / 2, lo), hi - span)
                self.p1.setXRange(a, a + span, padding=0)
        self._overlay_timer.start()

    # ------------------------------------------------------------------ waterfall buffer
    # A ring buffer twice the height, both halves kept identical: the newest WF_ROWS rows are
    # always one contiguous slice, so adding a line writes one row instead of shifting the
    # whole picture. `self.wf` is that slice (newest row first); code that edits it in place
    # (clear, sideways shift after a retune) calls _wf_sync() afterwards.
    @property
    def wf(self):
        return self._wf2[self._wfp:self._wfp + WF_ROWS]

    @wf.setter
    def wf(self, arr):
        arr = np.asarray(arr, np.float32)
        self._wf2 = np.concatenate((arr, arr))
        self._wfp = 0

    def _wf_sync(self):
        p, r = self._wfp, WF_ROWS
        self._wf2[p + r:] = self._wf2[p:r]
        self._wf2[:p] = self._wf2[r:r + p]

    def _wf_push(self, row):
        self._wfp = (self._wfp - 1) % WF_ROWS
        self._wf2[self._wfp] = row
        self._wf2[self._wfp + WF_ROWS] = row

    # ------------------------------------------------------------------ zoom
    def full_span(self):
        return float(self.fs) if self.fs else 0.0

    def view_span(self):
        (v0, v1), _ = self.vb1.viewRange()
        return (v1 - v0) * 1e6

    def zoom_to(self, span_hz, around=None):
        """Show `span_hz` of spectrum centred on `around` (Hz), kept inside what the dongle sees."""
        if self.center is None:
            return
        lo, hi = (self.center - self.fs / 2) / 1e6, (self.center + self.fs / 2) / 1e6
        span = min(max(span_hz, 10e3), self.fs) / 1e6
        x = (around if around is not None else self.center) / 1e6
        a = min(max(x - span / 2, lo), hi - span)
        self.p1.setXRange(a, a + span, padding=0)

    def zoom_by(self, factor, around=None):
        self.zoom_to(self.view_span() * factor, around)

    def keep_visible(self, f, margin=0.1):
        """When zoomed in, scroll so frequency `f` stays on screen (with a margin), like a
        receiver's display following the dial. Does nothing at full width."""
        if self.center is None:
            return
        (v0, v1), _ = self.vb1.viewRange()
        span = v1 - v0
        lo, hi = (self.center - self.fs / 2) / 1e6, (self.center + self.fs / 2) / 1e6
        if span >= (hi - lo) * 0.98:
            return
        x, m = f / 1e6, span * margin
        if x < v0 + m:
            a = x - m
        elif x > v1 - m:
            a = x + m - span
        else:
            return
        a = min(max(a, lo), hi - span)
        self.p1.setXRange(a, a + span, padding=0)

    def reset_zoom(self):
        if self.center is not None:
            self.p1.setXRange((self.center - self.fs / 2) / 1e6, (self.center + self.fs / 2) / 1e6, padding=0)

    # ------------------------------------------------------------- overlays
    def _rebuild_overlays(self):
        for it in self._band_items + self._bm_items:
            self.p1.removeItem(it)
        self._band_items, self._bm_items = [], []
        if self.center is None:
            return
        (v0, v1), _ = self.vb1.viewRange()
        px = max(self.vb1.width(), 1.0)
        mhz_per_px = (v1 - v0) / px
        if self.show_bands:
            label_ends = []  # (row -> right edge x) to stagger overlapping labels
            for b in sorted(bands_in(v0 * 1e6, v1 * 1e6), key=lambda b: (b.lo, -b.hi)):
                c = pg.mkColor(b.color)
                fill = pg.mkColor(c)
                fill.setAlpha(22)
                reg = pg.LinearRegionItem((b.lo / 1e6, b.hi / 1e6), movable=False, brush=fill, pen=pg.mkPen(None))
                for ln in reg.lines:
                    ln.setPen(pg.mkPen((c.red(), c.green(), c.blue(), 70)))
                reg.setZValue(-10)
                self.p1.addItem(reg, ignoreBounds=True)
                self._band_items.append(reg)
                x = max(b.lo / 1e6, v0)
                w = (len(b.name) * 7 + 12) * mhz_per_px
                row = next((i for i, end in enumerate(label_ends) if end < x), len(label_ends))
                if row >= 3:
                    continue
                if row == len(label_ends):
                    label_ends.append(0)
                label_ends[row] = x + w
                txt = _cached_text(b.name, color=c, anchor=(0, 0))
                txt.setPos(x, self.db_max - row * (self.db_max - self.db_min) * 0.07)
                self.p1.addItem(txt, ignoreBounds=True)
                self._band_items.append(txt)
        if self.show_bookmarks:
            vis = sorted((b for b in self.bookmarks if v0 * 1e6 <= b.freq <= v1 * 1e6), key=lambda b: b.freq)
            if len(vis) <= 200:
                top = self.db_max - (self.db_max - self.db_min) * 0.30
                ends = [-1e9, -1e9]
                if vis:   # all the marker lines as ONE item (was one item per bookmark)
                    xs = np.repeat([b.freq / 1e6 for b in vis], 2)
                    ys = np.tile([self.db_min, top], len(vis))
                    tick = pg.PlotDataItem(xs, ys, connect="pairs", pen=pg.mkPen((255, 230, 120, 45), width=1))
                    self.p1.addItem(tick, ignoreBounds=True)
                    self._bm_items.append(tick)
                for b in vis:
                    x = b.freq / 1e6
                    half = (len(b.name) * 3.6 + 6) * mhz_per_px
                    for row in range(2):
                        if x - half > ends[row]:
                            ends[row] = x + half
                            lbl = _cached_text(b.name, color="#ffe68a", anchor=(0.5, 1))
                            lbl.setPos(x, top + row * (self.db_max - self.db_min) * 0.07)
                            self.p1.addItem(lbl, ignoreBounds=True)
                            self._bm_items.append(lbl)
                            break

    # ------------------------------------------------------------- mouse
    def _click(self, x, ev):
        if ev.button() == Qt.MouseButton.LeftButton:
            f = x * 1e6
            for v in self._vfos:
                lo, hi = self.passband(v["freq"], v["mode"], v["bw"])
                if not v["active"] and lo <= f <= hi:
                    self.vfoSelected.emit(v["id"])
                    return
            self.tuneRequested.emit(f)
        else:
            self.contextRequested.emit(x * 1e6, ev.screenPos().toPoint())

    def _mouse_moved(self, pos):
        if self.p1.sceneBoundingRect().contains(pos) and self.freqs is not None:
            pt = self.vb1.mapSceneToView(pos)
            (v0, v1), _ = self.vb1.viewRange()
            self.hover.setText(f"{pt.x():.4f} MHz  {pt.y():.0f} dB")
            self.hover.setPos(v0, self.db_min)
        else:
            self.hover.setText("")
