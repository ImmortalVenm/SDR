"""1.7.0: HF direct sampling (USB + rtl_tcp), bias tee, Band selector with memory,
scanner presets that tune / switch while scanning, Skip with no signal."""
import os, socket, struct, sys, tempfile, threading, time
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ["SKYWAVE_HOME"] = tempfile.mkdtemp()
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import numpy as np
from skywave.sources import RtlSdrSource, RtlTcpSource

# --- 1. USB dongle: direct sampling switches at 24 MHz, gain re-applied after; bias tee
class FakeSdr:
    def __init__(self): self.calls = []
    def set_direct_sampling(self, v): self.calls.append(("ds", v))
    def set_bias_tee(self, on): self.calls.append(("bias", on))
    def __setattr__(self, k, v):
        if k != "calls": self.calls.append((k, v))
        object.__setattr__(self, k, v)
src = RtlSdrSource(); src.sdr = FakeSdr()
src.set_center_freq(7_200_000); src.set_center_freq(9_600_000); src.set_center_freq(146_520_000)
c = [x for x in src.sdr.calls]
assert c[0] == ("ds", 2) and c[1] == ("center_freq", 7_200_000), c
assert ("ds", 2) not in c[2:], "no repeat while staying on HF"
i = c.index(("ds", 0)); assert c[i + 1][0] == "gain" and c[i + 2] == ("center_freq", 146_520_000), c
src.set_bias_tee(True); assert src.sdr.calls[-1] == ("bias", True)
print("1. USB: direct sampling on below 24 MHz, off above (gain restored); bias tee OK")

# --- 2. rtl_tcp: same, as remote commands (direct sampling before the frequency)
cmds = []
srv = socket.socket(); srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
srv.bind(("127.0.0.1", 0)); srv.listen(1); port = srv.getsockname()[1]
def serve():
    c, _ = srv.accept(); c.sendall(b"RTL0" + struct.pack(">II", 5, 29))
    def rx():
        while True:
            b = c.recv(5)
            if len(b) < 5: return
            cmds.append(struct.unpack(">Bi", b))
    threading.Thread(target=rx, daemon=True).start()
    try:
        while True:
            c.sendall(bytes(16384)); time.sleep(0.02)
    except OSError:
        pass
threading.Thread(target=serve, daemon=True).start()
t = RtlTcpSource("127.0.0.1", port); t.sample_rate = 1_024_000; t.center_freq = 7_200_000; t.bias_tee = True
t.open(); time.sleep(0.3)
t.set_center_freq(146_520_000); t.set_center_freq(3_850_000); time.sleep(0.3)
t.close(); srv.close()
assert (9, 2) in cmds and cmds.index((9, 2)) < cmds.index((1, 7_200_000)), cmds
assert (14, 1) in cmds, "bias tee sent on connect"
assert cmds.index((9, 0)) < cmds.index((1, 146_520_000)) < cmds.index((9, 2), cmds.index((9, 0))), cmds
print("2. rtl_tcp: direct-sampling and bias-tee commands OK:", [x for x in cmds if x[0] in (9, 14)])

# --- 3. GUI: tune HF, Band selector memory, scanner presets, Skip
from PyQt6.QtWidgets import QApplication
app = QApplication.instance() or QApplication([])
from skywave import app as skapp
def pump(s):
    e = time.time() + s
    while time.time() < e:
        app.processEvents(); time.sleep(0.01)
w = skapp.MainWindow(); w.show(); w.start_radio(); pump(1.2)

w.tune(1_000_000); pump(0.6)
assert abs(w.vfo - 1_000_000) < 1, w.vfo
assert w.engine.center - w.engine.fs / 2 >= 0, "captured band must stay above 0 Hz"
print(f"3. HF tuning: 1.000 MHz OK (centre {w.engine.center/1e6:.3f} MHz)")

w.select_band("2 m Ham"); pump(0.3)
assert abs(w.vfo - 146.52e6) < 1 and w.mode == "NFM" and w.step["NFM"] == 5000, (w.vfo, w.mode)
assert w.band_combo.currentData() == "2 m Ham"
w.tune(147.0e6); pump(0.2)
w.select_band("FM Broadcast"); pump(0.3)
assert w.mode == "WFM" and 88e6 <= w.vfo <= 108e6
w.select_band("2 m Ham"); pump(0.3)
assert abs(w.vfo - 147.0e6) < 1, f"band memory: back to 147.000, got {w.vfo/1e6}"
w.select_band("40 m Ham"); pump(0.3)
assert abs(w.vfo - 7.2e6) < 1 and w.mode == "LSB", (w.vfo, w.mode)
w.select_band("20 m Ham"); pump(0.3)
assert w.mode == "USB"
w.tune(162.475e6); pump(0.2); assert w.band_combo.currentData() == "NOAA Weather", "selector follows tuning"
print("4. Band selector: defaults, memory, LSB/USB on HF, follows tuning OK")

def pick(prefix):
    i = next(k for k in range(w.scan_preset.count()) if w.scan_preset.itemText(k).startswith(prefix))
    w.scan_preset.setCurrentIndex(i); pump(0.4)
w.tune(93.3e6); pump(0.3)
pick("NOAA"); assert abs(w.vfo - 162.4e6) < 1 and w.mode == "NFM", w.vfo
print("5. picking a preset tunes the radio OK")
w._scan_button(); pump(1.0); assert w.scanner.active
pick("FRS"); pump(1.0)
assert w.scanner.active and 462e6 < w.vfo < 468e6, w.vfo
print("6. switching preset while scanning OK ->", round(w.vfo / 1e6, 4))

# Skip with nothing playing steps channel by channel
w._scan_toggle(False); pump(0.3)
w.scan_start.setValue(146.40); w.scan_stop.setValue(146.46); w.scan_step.setValue(20.0)
w.scan_range_rb.setChecked(True)
w.scanner.threshold = 99          # nothing counts as a signal
w._scan_button(); pump(0.5)
seen = [round(w.vfo / 1e3)]
for _ in range(3):
    w._scan_skip(); pump(0.2); seen.append(round(w.vfo / 1e3))
assert seen == [146400, 146420, 146440, 146460], seen
w._scan_skip(); pump(0.2); assert round(w.vfo / 1e3) == 146400, "wraps to the bottom of the list"
print("7. Skip with no signal steps to the next channel:", seen)
w._scan_toggle(False); w.stop_radio(); w.close()
