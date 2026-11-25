"""Grabbing and dragging a narrow VFO on the spectrum and waterfall."""
import os, sys, time, numpy as np
os.environ["QT_QPA_PLATFORM"] = "offscreen"; sys.path.insert(0, '.')
from PyQt6.QtWidgets import QApplication
from PyQt6.QtCore import Qt, QPoint, QPointF
from PyQt6.QtTest import QTest
from skywave.spectrum_view import SpectrumView
app = QApplication([])
v = SpectrumView(); v.resize(1000, 700); v.show()
fr = dict(lin=np.full(4096, 1e-9), noise_bin=1e-9, vfo=146.52e6)
for _ in range(3):
    fr.update(center=146.0e6, fs=2.4e6); v.update_frame(fr); app.processEvents()
state = {"f": 146.52e6, "bw": 12.5e3}
def push():
    v.set_vfos([dict(id=1, freq=state["f"], mode="NFM", bw=state["bw"], name="", color="#ff5a5a", active=True)])
    app.processEvents()
v.vfoDragged.connect(lambda vid, f: (state.__setitem__("f", f), push()))
v.bwDragged.connect(lambda bw: (state.__setitem__("bw", bw), push()))
push()
vp = v.glw.viewport()
def to_px(mhz, y):
    sp = v.vb1.mapViewToScene(QPointF(mhz, -60)); return QPoint(int(v.glw.mapFromScene(sp).x()), y)
def drag(p0, p1):
    QTest.mousePress(vp, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, p0)
    for k in range(1, 13):
        QTest.mouseMove(vp, p0 + (p1 - p0) * k / 12); app.processEvents()
        time.sleep(0.015)   # human pace: pyqtgraph ignores moves <10 ms apart
    QTest.mouseRelease(vp, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, p1); app.processEvents()
pxw = 12.5e3 / 1e6 / v.vb1.viewPixelSize()[0]
print(f"NFM passband is {pxw:.1f} px wide; edge handles visible: {[e.isVisible() for e in v._edges]}")
assert not any(e.isVisible() for e in v._edges)
# 1) grab 4 px to the right of the thin line on the SPECTRUM and drag +200 px
x0 = to_px(146.52, 150); drag(x0 + QPoint(4, 0), x0 + QPoint(204, 0))
moved = state["f"] - 146.52e6
print(f"spectrum drag moved VFO by {moved/1e3:.0f} kHz, bandwidth still {state['bw']/1e3:g} kHz")
assert 400e3 < moved < 560e3 and state["bw"] == 12.5e3
# 2) grab the VFO on the WATERFALL and drag back
f1 = state["f"]; x1 = to_px(f1 / 1e6, 450); drag(x1 + QPoint(-3, 0), x1 + QPoint(-103, 0))
print(f"waterfall drag moved VFO by {(state['f']-f1)/1e3:.0f} kHz")
assert -280e3 < state["f"] - f1 < -200e3
# 3) dragging empty waterfall does nothing, view doesn't move
f2 = state["f"]; r0 = v.vb2.viewRange()[0]; drag(QPoint(100, 450), QPoint(300, 420))
assert state["f"] == f2 and v.vb2.viewRange()[0] == r0
# 4) zoom in: passband becomes wide, edge handles appear and change bandwidth
v.p1.setXRange(state["f"]/1e6 - 0.05, state["f"]/1e6 + 0.05, padding=0); app.processEvents(); push()
print("zoomed: edge handles visible:", [e.isVisible() for e in v._edges])
assert all(e.isVisible() for e in v._edges)
hi = to_px((state["f"] + 6.25e3) / 1e6, 150); drag(hi, hi + QPoint(60, 0))
print(f"edge drag set bandwidth to {state['bw']/1e3:.1f} kHz")
assert state["bw"] > 15e3
print("VFO drag OK")
