"""Channel and fine-tune knobs."""
import os, sys, math, tempfile
os.environ["QT_QPA_PLATFORM"] = "offscreen"; os.environ["SKYWAVE_HOME"] = tempfile.mkdtemp()
sys.path.insert(0, '.')
from PyQt6.QtWidgets import QApplication
from PyQt6.QtCore import Qt, QPoint, QPointF
from PyQt6.QtTest import QTest
app = QApplication([])
from skywave.app import MainWindow, style
from skywave.widgets import TuneKnob
app.setStyleSheet(style())
# --- the widget itself: one full clockwise turn by dragging = 24 clicks
k = TuneKnob("CHANNEL"); k.show(); got = []; k.turned.connect(got.append)
c = k._center(); r = 15
pts = [QPoint(int(c.x() + r * math.sin(math.radians(a))), int(c.y() - r * math.cos(math.radians(a)))) for a in range(0, 361, 5)]
QTest.mousePress(k, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, pts[0])
for p in pts[1:]:
    QTest.mouseMove(k, p); app.processEvents()
QTest.mouseRelease(k, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, pts[-1])
print("one clockwise turn ->", sum(got), "clicks"); assert 22 <= sum(got) <= 24
got.clear()
for p in reversed(pts[:len(pts) // 4]):          # a quarter turn back
    pass
QTest.mousePress(k, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, pts[18])
for p in reversed(pts[:18]):
    QTest.mouseMove(k, p); app.processEvents()
QTest.mouseRelease(k, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, pts[0])
print("quarter turn back ->", sum(got), "clicks"); assert -6 <= sum(got) <= -5
# --- in the app
w = MainWindow(); w.no_save = True; w.show(); app.processEvents(); w.stop_radio()
w.tune(146.5779e6)                      # auto mode picks NFM / 5 kHz for the 2 m band
assert w.knob_ch.caption == "5 kHz"
w.set_mode("NFM"); w.step["NFM"] = 12500; w._apply_demod()
print("captions:", w.knob_ch.caption, "/", w.knob_fine.caption); assert w.knob_ch.caption == "12.5 kHz" and w.knob_fine.caption == "100 Hz"
w._knob_channel(1); print(f"channel +1 from 146.5779 -> {w.vfo/1e6:.4f}"); assert abs(w.vfo - 146.575e6) < 1 or abs(w.vfo - 146.5875e6) < 1
w.tune(146.5779e6); w._knob_channel(-1); print(f"channel -1 from 146.5779 -> {w.vfo/1e6:.4f}"); assert abs(w.vfo - 146.575e6) < 1
w._knob_channel(3); assert abs(w.vfo - 146.6125e6) < 1
w._knob_fine(4); print(f"fine +4 -> {w.vfo/1e6:.4f}"); assert abs(w.vfo - 146.6129e6) < 1
w.knob_fine.doubleClicked.emit(); print(f"double-click fine -> {w.vfo/1e6:.4f}"); assert abs(w.vfo - 146.6125e6) < 1
QTest.keyClick(w.knob_ch, Qt.Key.Key_Up); assert abs(w.vfo - 146.625e6) < 1
w.set_mode("USB"); w._apply_demod(); assert w.knob_fine.caption == "10 Hz"
f0 = w.vfo; w._knob_fine(-3); assert abs(w.vfo - (f0 - 30)) < 1
w.step_combo.setCurrentIndex(w.step_combo.findData(1000)); assert w.knob_ch.caption == "1 kHz"
w.close(); print("knobs OK")
