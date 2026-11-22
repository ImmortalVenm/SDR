"""Scan / Pause / Resume on one button (F5), Stop on Shift+F5."""
import os, sys
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from skywave.dsp import Spectrum
from skywave.sources import SimulatorSource
from skywave.scanner import Scanner
import skywave.scanner as sc

sim = SimulatorSource(); sp = Spectrum()
def tune(f, mode, bw, center):
    if center is not None and int(round(center)) != sim.center_freq:
        sim.center_freq = int(round(center)); sp.reset()
clock = [0.0]; sc.time.monotonic = lambda: clock[0]
hits = []
s = Scanner(tune); s.on_hit_start = hits.append; s.dwell = 0.15; s.hang = 0.5
s.start(Scanner.range_channels(118e6, 137e6, 25e3, "AM", 8e3), 2.4e6)
def run(seconds):
    for _ in range(int(seconds * 30)):
        sim.t = clock[0]
        iq = sim._generate(sim.block_size()); clock[0] += sim.block_size() / 2.4e6
        s.on_frame(dict(lin=sp(iq), enbw=sp.enbw, noise_bin=sp.noise_bin(), center=sim.center_freq, fs=2.4e6))
run(1.0)
s.pause(); assert s.paused
wi, n_hits, center = s.wi, len(hits), sim.center_freq
run(10.0)
assert s.wi == wi and sim.center_freq == center, "moved while paused"
assert s.state == "hold" or len(hits) == n_hits, "started a new hit while paused in search"
s.resume(); assert not s.paused
run(10.0)
assert s.sweeps >= 2 or s.wi != wi, "did not carry on after resume"
s.pause(); s.skip(); assert not s.paused, "Skip should resume"
s.stop(); assert not s.active and not s.paused
print("scanner pause/resume OK")

# --- GUI: the button cycles Scan → Pause → Resume → Pause, Stop ends it
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
import tempfile
os.environ["SKYWAVE_HOME"] = tempfile.mkdtemp()
from PyQt6.QtWidgets import QApplication
app = QApplication.instance() or QApplication([])
from skywave import app as skapp
w = skapp.MainWindow()
w.scan_start.setValue(162.4); w.scan_stop.setValue(162.55)
texts = []
w._scan_button(); texts.append(w.scan_btn.text()); assert w.scanner.active and not w.scanner.paused
w._scan_button(); texts.append(w.scan_btn.text()); assert w.scanner.paused
w._scan_button(); texts.append(w.scan_btn.text()); assert w.scanner.active and not w.scanner.paused
assert w.scan_stop_btn.isEnabled()
w._scan_toggle(False); texts.append(w.scan_btn.text())
assert not w.scanner.active and not w.scan_stop_btn.isEnabled()
print(texts)
assert [t.split()[1] for t in texts] == ["Pause", "Resume", "Pause", "Scan"], texts
w.stop_radio() if hasattr(w, "stop_radio") else None
w.close()
print("scan button OK")
