import time
import sys, os, numpy as np
os.environ["QT_QPA_PLATFORM"] = "offscreen"; sys.path.insert(0, '.')
from PyQt6.QtWidgets import QApplication
from PyQt6.QtCore import Qt, QPoint, QPointF
from PyQt6.QtTest import QTest
from skywave.spectrum_view import SpectrumView
app = QApplication([])
v = SpectrumView(); v.resize(1000, 700); v.show()
lin = np.full(4096, 1e-9); fr = dict(lin=lin, noise_bin=1e-9, vfo=100.1e6)
for _ in range(5):
    fr.update(center=100e6, fs=2.4e6); v.update_frame(fr); app.processEvents()
vp = v.glw.viewport()
def drag(p0, p1, button=Qt.MouseButton.LeftButton):
    QTest.mousePress(vp, button, Qt.KeyboardModifier.NoModifier, p0)
    for k in range(1, 11):
        QTest.mouseMove(vp, p0 + (p1 - p0) * k / 10); app.processEvents()
        time.sleep(0.015)   # human pace: pyqtgraph ignores moves <10 ms apart
    QTest.mouseRelease(vp, button, Qt.KeyboardModifier.NoModifier, p1); app.processEvents()
def ranges():
    return [tuple(round(x, 4) for x in r) for r in v.vb1.viewRange() + v.vb2.viewRange()]
before = ranges()
drag(QPoint(500, 550), QPoint(650, 450))          # drag on the waterfall
after_wf = ranges()
drag(QPoint(500, 550), QPoint(500, 650), Qt.MouseButton.RightButton)
after_wf_r = ranges()
drag(QPoint(500, 150), QPoint(650, 150))          # drag on the spectrum (not zoomed)
after_sp = ranges()
print("before            ", before)
print("after waterfall L ", after_wf)
print("after waterfall R ", after_wf_r)
print("after spectrum L  ", after_sp)
v.p1.setXRange(99.8, 100.4, padding=0); app.processEvents()
z0 = ranges()
drag(QPoint(500, 150), QPoint(300, 150))          # pan the zoomed spectrum
z1 = ranges()
drag(QPoint(500, 550), QPoint(300, 450))          # try to drag the waterfall while zoomed
z2 = ranges()
print("zoomed            ", z0); print("spectrum panned   ", z1); print("waterfall dragged ", z2)
assert z1[0] == z1[2] and z2 == z1, "waterfall out of sync or moved"
print("OK: waterfall locked, stays aligned with spectrum")
