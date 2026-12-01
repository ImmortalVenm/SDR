"""Weather alerts end to end: an IQ recording of a NOAA channel carrying a SAME Tornado Warning,
played through Skywave with the VFO's decoder on -> banner, alerts list and log file.
An alert for another county is listed but does not pop up."""
import os, sys, tempfile, time, wave
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
home = tempfile.mkdtemp(); os.environ["SKYWAVE_HOME"] = home
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import numpy as np
from PyQt6.QtWidgets import QApplication
app = QApplication.instance() or QApplication([])
from skywave import app as skapp, same

FS, CENTER, CH = 960_000, 162_300_000, 162_400_000
HDR = "ZCZC-WXR-TOR-006083+0045-3331420-KEC62/NW-"
msg = same.same_message(HDR, attention_s=1.0, voice_s=0.5)
msg = np.concatenate((np.zeros(48_000, np.float32), msg))
n = int(len(msg) * FS / 48_000)
audio = np.interp(np.arange(n) * 48_000 / FS, np.arange(len(msg)), msg)
t = np.arange(n) / FS
iq = np.exp(1j * (2 * np.pi * (CH - CENTER) * t + 2 * np.pi * 5_000 * np.cumsum(audio) / FS))
iq += 0.03 * (np.random.default_rng(1).standard_normal(n) + 1j * np.random.default_rng(2).standard_normal(n))
path = os.path.join(home, f"IQ_{CENTER}Hz_{FS}sps_test.wav")
with wave.open(path, "wb") as wf:
    wf.setnchannels(2); wf.setsampwidth(2); wf.setframerate(FS)
    wf.writeframes((np.stack((iq.real, iq.imag), 1) * 20000).astype("<i2").tobytes())

def pump(s):
    e = time.time() + s
    while time.time() < e:
        app.processEvents(); time.sleep(0.01)

w = skapp.MainWindow(); w.show()
w.alert_counties.setText("06083, 06079")
w.src_combo.setCurrentText("IQ file"); w.iq_path.setText(path)
w.start_radio(); pump(1.0)
w.auto_mode.setChecked(False); w.set_mode("NFM"); w.tune(CH); pump(0.5)
w.dec_combo.setCurrentText("Weather alerts (SAME)")
deadline = time.time() + 40
while time.time() < deadline and not w.alert_banner.isVisible():
    pump(0.25)
assert w.alert_banner.isVisible(), "banner should appear for my county"
txt = w.alert_banner_lbl.text()
assert "TORNADO WARNING" in txt and "SANTA BARBARA" in txt, txt
assert w.alert_table.rowCount() >= 1 and w.alert_table.item(0, 1).text() == "Tornado Warning"
assert os.path.exists(skapp.SAME_LOG) and "TOR" in open(skapp.SAME_LOG).read()
print("banner:", txt)
w.stop_radio()

# an alert for another county: listed, no banner
w.alert_banner.hide()
a = same.parse_header("ZCZC-WXR-SVR-006037+0030-3331500-KLOX/NWS-")
w._on_same(1, a)
assert not w.alert_banner.isVisible() and w.alert_table.item(0, 1).text() == "Severe Thunderstorm Warning"
# a weekly test: listed, no banner unless "Pop up for tests" is ticked
w._on_same(1, same.parse_header("ZCZC-WXR-RWT-006083+0015-3331700-KEC62/NW-"))
assert not w.alert_banner.isVisible()
w.alert_tests.setChecked(True)
w._on_same(1, same.parse_header("ZCZC-WXR-RWT-006083+0015-3331701-KEC62/NW-"))
assert w.alert_banner.isVisible() and "Required Weekly Test" in w.alert_banner_lbl.text()
w.close()
print("weather alerts end to end OK")
