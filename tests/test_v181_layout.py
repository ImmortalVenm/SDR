"""1.8.1: the window fits any screen size. The side panel keeps its share of the width, its
pages never scroll sideways (nothing cut off on the right), and long sound-device names
don't widen it; the drop-down still opens wide enough to read them."""
import os, sys, tempfile, time
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ["SKYWAVE_HOME"] = tempfile.mkdtemp()
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from PyQt6.QtWidgets import QApplication, QScrollArea
app = QApplication.instance() or QApplication([])
from skywave import app as skapp


def pump(sec):
    e = time.time() + sec
    while time.time() < e:
        app.processEvents()
        time.sleep(0.01)


w = skapp.MainWindow()
long_name = "Speakers (Sound Blaster GS3) - Windows WASAPI (default device, 48000 Hz) and then some"
w.audio_dev.addItem(long_name, long_name)
w.resize(1650, 1230)
w.show()
pump(0.5)
w._show_side_tab("Radio")
tb = w.tabs.tabBar()
for W, H in [(1650, 1230), (2576, 1000), (5000, 1400), (1300, 800)]:
    w.resize(W, H)
    pump(0.4)
    s = w.hsplit.sizes()
    frac = s[1] / sum(s)
    for i in range(w.tabs.count()):
        sa = w.tabs.widget(i)
        if isinstance(sa, QScrollArea):
            w.tabs.setCurrentIndex(i)
            pump(0.15)
            assert sa.widget().width() <= sa.viewport().width(), (W, w.tabs.tabText(i))
    assert all(tb.tabRect(i).right() <= tb.width() for i in range(tb.count())), W   # all tab names show
    if W >= 2000:
        assert abs(frac - 0.25) < 0.01, (W, frac)
    print(f"{W}x{H}: side panel {s[1]} px ({frac:.0%}), pages fit")
assert w.audio_dev.width() < 500
assert w.audio_dev.view().minimumWidth() > w.audio_dev.fontMetrics().horizontalAdvance(long_name)
# dragging the divider is remembered as a share of the width
w.resize(2400, 1000)
pump(0.3)
w.hsplit.setSizes([1600, 800])
w._side_moved()
w.resize(4800, 1300)
pump(0.4)
s = w.hsplit.sizes()
assert abs(s[1] / sum(s) - 800 / 2400) < 0.02, s
assert abs(w._collect_settings()["side_frac"] - 1 / 3) < 0.02
print("divider share kept when the window grows; long device names don't widen the panel")
w.no_save = True
w.close()
print("OK")
