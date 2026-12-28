"""1.9.1: Skywave's own Auto gain, Auto off -> back to your setting, overload messages
(how much is clipped; a different one at the lowest gain), gain/overload in the log,
the Windows priority fix and the slow-link warning soon after boot."""
import json, os, sys, tempfile, time
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
HOME = tempfile.mkdtemp()
os.environ["SKYWAVE_HOME"] = HOME
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from skywave.autogain import AutoGain, CAP_DB
from skywave.sources import R820T_GAINS

G = R820T_GAINS


def run(ag, seconds, clip_of_gain, t0=0.0, dt=0.04):
    """Simulate frames: clip_of_gain(g) -> (clip share, peak)."""
    t = t0
    while t < t0 + seconds:
        c, p = clip_of_gain(G[ag.idx])
        ag.update(t, c, p)
        t += dt
    return t


# --- 1. Auto: a station that clips above 30 dB. Auto settles just under it and stays.
def station(g):
    peak = 0.9 * 10 ** ((g - 30) / 20)          # reaches full scale at about 31 dB
    return (0.05 if peak > 1.0 else 0.0), min(peak, 1.0)


ag = AutoGain(G, G.index(12.5))
t = run(ag, 60, station)
settled = G[ag.idx]
assert 25 <= settled <= 30.5, settled
t = run(ag, 60, station, t)
assert abs(G[ag.idx] - settled) <= 3.5, (settled, G[ag.idx])   # no runaway; at most one step of wobble
# starting far too high: three steps at a time down, then settles the same way
ag = AutoGain(G, len(G) - 1)
run(ag, 60, station)
assert 25 <= G[ag.idx] <= 30.5, G[ag.idx]
# nothing strong: climbs to the cap, no higher
ag = AutoGain(G, 0)
run(ag, 60, lambda g: (0.0, 0.02))
assert G[ag.idx] <= CAP_DB + 0.05 and G[ag.idx] >= CAP_DB - 2, G[ag.idx]
# clipping even at 0 dB: says so, doesn't crash
ag = AutoGain(G, 2)
run(ag, 5, lambda g: (0.2, 1.0))
assert ag.idx == 0 and ag.clipping_at_floor
print("1. Auto settles just below clipping, climbs when quiet (cap", CAP_DB, "dB), reports clipping at 0 dB")

# --- 2. Windows priority fix (the call that failed in 1.6.0-1.9.0)
from skywave import realtime
src = open(realtime.__file__).read()
assert "SetPriorityClass.argtypes = [wintypes.HANDLE, wintypes.DWORD]" in src
assert "SetThreadPriority.argtypes = [wintypes.HANDLE" in src
print("2. Windows priority call declares its argument types (the frozen self-test checks it on Windows)")

# --- 3. slow rtl_tcp warning also works on a machine that booted a minute ago
from unittest import mock
from skywave.sources import RtlTcpSource, SourceWarning
s = RtlTcpSource("127.0.0.1", 1)
s.sample_rate = 1_000_000
clock = [30.0]                         # 30 s since boot
put = []
s._put = put.append
with mock.patch("skywave.sources.time.monotonic", lambda: clock[0]):
    s._rx_t0 = clock[0]
    for _ in range(12):
        clock[0] += 1.0
        s._count(int(2 * s.sample_rate * 0.7))     # 70 % of the data arrives each second
assert any(isinstance(x, SourceWarning) and "can't keep up" in str(x) for x in put), put
print("3. slow-link warning shows even in the first two minutes after boot")

# --- 4. main window: Auto/manual switching, hint texts, log lines
from PyQt6.QtWidgets import QApplication
app = QApplication.instance() or QApplication([])
from skywave import app as skapp, logsetup
logsetup.setup()


def pump(sec):
    e = time.time() + sec
    while time.time() < e:
        app.processEvents()
        time.sleep(0.01)


# old settings (gain None = Auto was on) load as Auto, manual at 28 dB
from skywave import store
with open(store.SETTINGS_PATH, "w") as fh:
    json.dump({"gain": None, "source": "Simulator"}, fh)
w = skapp.MainWindow()
w.show()
w.start_radio()
au = w.engine.audio
au.available, au.check, au.open = True, (lambda: None), (lambda *x, **k: True)
pump(0.8)
assert w.gain_auto.isChecked() and w.gain_lbl.text().startswith("auto")
assert not w.gain_slider.isEnabled()
w.gain_auto.setChecked(False)
assert w.gain_lbl.text() == "28.0 dB" and w.gain_slider.isEnabled()
w.gain_slider.setValue(G.index(37.2))
w.gain_auto.setChecked(True)
assert w.gain_lbl.text().startswith("auto")
w._autogain.idx = G.index(12.5)
w._apply_gain_idx(w._autogain.idx)
w.gain_auto.setChecked(False)
assert w.gain_lbl.text() == "37.2 dB", "unticking Auto goes back to your own setting"
w.gain_auto.setChecked(True)
assert w.gain_lbl.text() == "auto 12.5 dB", "Auto starts where it was last time"
st = w._collect_settings()
assert st["gain"] == 37.2 and st["gain_auto"] is True and st["gain_auto_db"] == 12.5, st

# Auto reacts to frames only for a real dongle (RTL-SDR / rtl_tcp), not the simulator or files
w._auto_gain_step(dict(clip=0.05, peak=1.0), time.monotonic() + 10)
assert w.gain_lbl.text() == "auto 12.5 dB"

# hints: Auto on -> no nagging; Auto at the floor or manual at 0 dB -> "Still overloaded"
fr = dict(overload=True, clip=0.034, center=99.1e6)
w._frame_in(dict(w._pending_frame or {}, **fr))
w._update_hint()
assert w._hint_key != "overload", "Auto handles it: no warning"
w._autogain.clipping_at_floor = True
w._update_hint()
assert w._hint_key == "overload" and "Still overloaded" in w.hint_lbl.text() and not w.hint_btn.isVisible()
w.gain_auto.setChecked(False)
w.gain_slider.setValue(0)
w._frame_in(dict(w._pending_frame or {}, **fr))
w._update_hint()
assert "Still overloaded" in w.hint_lbl.text() and "3.4%" in w.hint_lbl.text(), w.hint_lbl.text()
w.gain_slider.setValue(G.index(40.2))
w._frame_in(dict(w._pending_frame or {}, **fr))
w._update_hint()
assert w.hint_lbl.text().startswith("⚠ Overload:") and w.hint_btn.isVisible()
# overload start/end and gain changes go into the log
w._ovl_t -= 10
w._frame_in(dict(w._pending_frame or {}, overload=False, clip=0.0))
pump(1.8)                                     # manual gain is logged after you stop moving the slider
w.engine.stop()
for h in __import__("logging").getLogger().handlers:
    h.flush()
text = open(logsetup.LOG_PATH, encoding="utf-8").read()
assert "overload: 3.40% of samples clipped" in text and "overload cleared" in text, text[-800:]
assert "RF gain: manual 40.2 dB" in text and "RF gain: Auto (starting at" in text, text[-800:]
print("4. Auto/manual switching, overload hints and log lines OK")

# --- 5. Decode tab explains itself; callsign example is a ham call
assert any("digital data" in lbl.text() for lbl in w.findChildren(skapp.QLabel))
assert "WSLN" not in w.my_calls_edit.placeholderText() and "GMRS" in w.my_calls_edit.toolTip()
print("5. Decode tab explanation; callsign help says GMRS voice has no callsigns")
print("OK")
