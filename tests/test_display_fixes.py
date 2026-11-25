"""Display fixes: typing box closes when tuned elsewhere; zoom controls; view follows the VFO when zoomed."""
import os, sys, tempfile, time
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ["SKYWAVE_HOME"] = tempfile.mkdtemp()
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from PyQt6.QtWidgets import QApplication
from PyQt6.QtCore import Qt
from PyQt6.QtTest import QTest
app = QApplication.instance() or QApplication([])
from skywave import app as skapp, store

def pump(t=0.3):
    e = time.time() + t
    while time.time() < e:
        app.processEvents(); time.sleep(0.01)

w = skapp.MainWindow(); w.resize(1400, 900); w.show()
w.auto_mode.setChecked(False); w.set_mode("NFM"); w.step["NFM"] = 12500
w.start_radio(); pump(1.5)
w.tune(462.5625e6); pump(0.8)

# --- bug 4: typing box
fd = w.freq_disp
QTest.mouseDClick(fd, Qt.MouseButton.LeftButton, pos=fd.rect().center()); pump(0.1)
assert fd.edit.isVisible()
w._knob_channel(3); pump(0.1)
assert not fd.edit.isVisible(), "typing box must close when you tune another way"
QTest.keyClick(fd, Qt.Key.Key_Return); pump(0.1)
assert abs(w.vfo - (462.5625e6 + 3 * 12500)) < 1, w.vfo / 1e6
fd.start_edit("146.52"); QTest.keyClick(fd.edit, Qt.Key.Key_Return); pump(0.1)   # typing still works
assert abs(w.vfo - 146.52e6) < 1
print("typing box OK")

# --- bug 3: zoom controls
w.tune(462.6e6); pump(1.0)
i = w.zoom_combo.findText("200 kHz"); w._zoom_preset(w.zoom_combo.itemData(i)); pump(0.4)
assert abs(w.view.view_span() - 200e3) < 2e3, w.view.view_span()
(v0, v1), _ = w.view.vb1.viewRange(); assert v0 < 462.6 < v1
w._zoom_step(0.5); pump(0.4); assert abs(w.view.view_span() - 100e3) < 2e3
assert w.zoom_combo.currentText() == "100 kHz", w.zoom_combo.currentText()
w._zoom_step(2.0); w._zoom_step(2.0); pump(0.4); assert abs(w.view.view_span() - 400e3) < 4e3
assert w.zoom_combo.currentText().startswith("Custom"), w.zoom_combo.currentText()
w._zoom_preset(0); pump(0.4); assert w.view.view_span() >= w.view.full_span() * 0.98
assert w.zoom_combo.currentText() == "Full"
print("zoom controls OK")

# --- bug 8: zoomed in, knob tuning keeps the line on screen
w._zoom_preset(200e3); pump(0.4)
for _ in range(40):
    w._knob_channel(1); pump(0.03)
pump(0.5)
(v0, v1), _ = w.view.vb1.viewRange()
assert v0 < w.vfo / 1e6 < v1, (v0, w.vfo / 1e6, v1)
assert abs((v1 - v0) * 1e6 - 200e3) < 5e3, "zoom level should stay the same while following"
for _ in range(400):
    w._knob_fine(-10)
    if _ % 20 == 0: pump(0.02)
pump(0.5)
(v0, v1), _ = w.view.vb1.viewRange()
assert v0 < w.vfo / 1e6 < v1, (v0, w.vfo / 1e6, v1)
print("display follows VFO when zoomed OK")

# zoom remembered for next time
store.save_settings(w._collect_settings())
assert abs(store.load_settings()["zoom_span"] - 200e3) < 5e3
w.stop_radio(); w.close()
print("zoom remembered OK")
