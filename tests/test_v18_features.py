"""1.8.0: recording fixes (audio vs IQ, 4 GB split, 8-bit IQ), built-in player, Back to radio,
hint bar (mute / VFO mute / volume / tone squelch / decoder mode), decoder auto-NFM, FRS/GMRS
channel names and 20 kHz, map help text, zoom view (IF / MPX), level bar, spectrum styles + peak marks."""
import json, os, sys, tempfile, time, wave
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
HOME = tempfile.mkdtemp()
os.environ["SKYWAVE_HOME"] = HOME
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import numpy as np

from skywave import store
from skywave.recorder import WavRecorder, audio_filename, iq_filename
from skywave.sources import IQFileSource, SourceError, is_audio_recording

# --- 1. long IQ recordings continue in new files before 4 GB; 8-bit IQ plays back
d = tempfile.mkdtemp()
r = WavRecorder()
r.MAX_BYTES = 100_000
r.start(iq_filename(d, 162_550_000, 240_000), 240_000, bits=8)
t = np.arange(240_000) / 240_000
iq = (0.5 * np.exp(2j * np.pi * 1000 * t)).astype(np.complex64)
for k in range(0, len(iq), 4096):
    r.write_iq(iq[k:k + 4096])
last = r.stop()
parts = r.take_parts() + [last]
assert len(parts) == 5 and all(os.path.getsize(p) <= 100_000 + 44 for p, _ in parts), parts
assert abs(sum(s for _, s in parts) - 1.0) < 1e-6
assert parts[1][0].endswith("_part2.wav")
src = IQFileSource(parts[0][0])
x = src._generate(2000)
assert src.center_freq == 162_550_000 and src.file_rate == 240_000
assert abs(np.abs(x).mean() - 0.5) < 0.01, np.abs(x).mean()
r16 = WavRecorder()
r16.start(os.path.join(d, "x16.wav"), 240_000)
r16.write_iq(iq[:1000])
r16.stop()
assert os.path.getsize(os.path.join(d, "x16.wav")) == 44 + 4000
print("1. IQ recordings split before 4 GB; 8-bit IQ is half the size and plays back OK")

# --- 2. audio recordings are recognised and refused as IQ
ap = audio_filename(d, 124.93e6, "AM")
ar = WavRecorder()
ar.start(ap, 48_000)
ar.write_audio(np.zeros((4800, 2), np.float32))
ar.stop()
assert is_audio_recording(ap) and is_audio_recording("SCAN_462.5625MHz_NFM_x.wav")
assert not is_audio_recording(parts[0][0])
try:
    IQFileSource(ap)
    raise AssertionError("audio file accepted as IQ")
except SourceError as e:
    assert "audio recording" in str(e)
print("2. audio recordings are no longer played as IQ")

# --- 3. the player's reader (no sound card needed)
from skywave.player import WavPlayer
p = WavPlayer()
p.data = (np.arange(20_000, dtype=np.int16)[:, None] * np.array([[1, -1]], np.int16))
p.rate, p._scale, p._off, p.volume = 48_000, 1 / 32768, 0.0, 1.0
out = np.zeros((1024, 2), np.float32)
p.step = 1.0
p._cb(out, 1024, None, None)
assert p.pos == 1024 and abs(out[10, 0] - 10 / 32768) < 1e-7 and abs(out[10, 1] + 10 / 32768) < 1e-7
p.step = 0.5          # 24 kHz file on a 48 kHz device: every sample twice (interpolated)
p.pos = 0.0
p._cb(out, 1024, None, None)
assert abs(p.pos - 512) < 1e-9 and abs(out[3, 0] - 1.5 / 32768) < 1e-7
p.pos = 19_990.0
p.step = 1.0
p._cb(out, 1024, None, None)
assert np.all(out[10:] == 0) and not p.playing
print("3. player: plays, resamples, stops at the end")

# --- 4. bookmarks: old FRS names/bandwidths are updated; channels sort 1..22; band memory
old = [store.Bookmark(f"FRS {i}", 462.5625e6 + (i - 1) * 25e3, "NFM", 12.5e3, "FRS/GMRS") for i in range(1, 8)]
old += [store.Bookmark(f"FRS {i}", 467.5625e6 + (i - 8) * 25e3, "NFM", 12.5e3, "FRS/GMRS") for i in range(8, 15)]
old += [store.Bookmark(f"FRS/GMRS {i}", 462.55e6 + (i - 15) * 25e3, "NFM", 12.5e3, "FRS/GMRS")
        for i in range(15, 23)]
old.append(store.Bookmark("My GMRS", 462.575e6, "NFM", 25e3, "FRS/GMRS"))   # user's own: untouched
mig = store.migrate_frs_gmrs(old)
names = [b.name for b in sorted(mig, key=store.bookmark_sort_key)]
assert names[:22] == [f"FRS/GMRS {i}" for i in range(1, 23)], names
bw = {b.name: b.bw for b in mig}
assert bw["FRS/GMRS 1"] == 20e3 and bw["FRS/GMRS 8"] == 12.5e3 and bw["FRS/GMRS 16"] == 20e3
assert bw["My GMRS"] == 25e3
with open(store.SETTINGS_PATH, "w") as fh:
    json.dump({"band_memory": {"FRS / GMRS": {"freq": 462.575e6, "mode": "NFM", "bw": 12500, "step": 12500}},
               "source": "IQ file", "live_source": "Simulator", "iq_file": parts[0][0]}, fh)
s = store.load_settings()
assert s["band_memory"]["FRS / GMRS"]["bw"] == 20e3 and s["migrated_gmrs_bw"]
print("4. FRS/GMRS channels renamed 1–22, 20 kHz for GMRS channels; band memory updated")

# --- GUI
from PyQt6.QtWidgets import QApplication, QMessageBox
app = QApplication.instance() or QApplication([])
from skywave import app as skapp


def pump(sec):
    e = time.time() + sec
    while time.time() < e:
        app.processEvents()
        time.sleep(0.01)


w = skapp.MainWindow()
w.resize(1500, 900)
w.show()
# 5. a saved "IQ file" source does not come back on the next start
assert w.src_combo.currentText() == "Simulator", w.src_combo.currentText()
w.start_radio()
a = w.engine.audio                           # no sound card in CI: pretend there is one
a.available, a.check, a.open = True, (lambda: None), (lambda *x, **k: True)
pump(1.0)
print("5. starts on the radio, not on last session's recording")

# 6. playing: audio files go to the player, IQ files become the source; Back to radio
played = []
w._play_audio = lambda path: played.append(path)
w._play_recording(ap)
assert played == [ap] and w.src_combo.currentText() == "Simulator"
w._play_recording(parts[0][0])
pump(0.8)
assert w.engine.source.name == "IQ file"
w._update_hint()
assert w.hint_bar.isVisible() and w._hint_key == "iq", w._hint_key
w.hint_btn.click()
pump(0.8)
assert w.engine.source.name == "Simulator" and w.src_combo.currentText() == "Simulator"
print("6. audio → player, IQ → source with a Back to radio bar; back on the radio")

# 7. scanning during playback offers to go back to the radio, then scans
w._play_recording(parts[0][0])
pump(0.5)
orig_q = QMessageBox.question
QMessageBox.question = staticmethod(lambda *a, **k: QMessageBox.StandardButton.Yes)
w.scan_preset.setCurrentIndex(1)          # NOAA
w._scan_toggle(True)
pump(0.5)
QMessageBox.question = orig_q
assert w.engine.source.tunable and w.scanner.active
w._scan_toggle(False)
print("7. Scan during playback: switches back to the radio and scans")

# 8. hints: mute, volume, VFO mute, tone squelch, decoder mode; decoder switches to NFM
w.auto_mode.setChecked(False)
w.set_mode("NFM")
w.tune(162_550_000)
pump(0.6)
w.mute_btn.setChecked(True)
assert w._hint_key == "mute"
w.hint_btn.click()
assert not w.mute_btn.isChecked()
w.vol_slider.setValue(0)
assert w._hint_key == "vol"
w.hint_btn.click()
assert w.vol_slider.value() > 0
w._vfo_audio(w.av.id, muted=True)
w._update_hint()
assert w._hint_key == "vfomute"
w.hint_btn.click()
assert not w.av.muted
w.tone_combo.setCurrentIndex(w.tone_combo.findData(88.5))
pump(2.0)
assert w._hint_key == "tone" and "no tone" in w.hint_lbl.text(), (w._hint_key, w.hint_lbl.text())
w.hint_btn.click()
assert w.tone_combo.currentData() is None
w.set_mode("AM")
w.dec_combo.setCurrentText("APRS / AX.25 (1200 baud)")
assert w.mode == "NFM"
w.set_mode("WFM")
w._update_hint()
assert w._hint_key == "decmode"
w.hint_btn.click()
assert w.mode == "NFM"
w.dec_combo.setCurrentText("None")
print("8. hint bar: mute, volume, VFO mute, tone squelch, decoder mode — each with a working fix")

# 9. zoom view: channel close-up and FM MPX
w.audio_view.set_kind("if")
pump(1.0)
fr = {}
w.engine.frame.connect(lambda f: fr.update(f))
pump(0.5)
tp = fr.get("tapfft")
assert tp and tp["kind"] == "if" and tp["rate"] == 48_000 and len(tp["db"]) == 2048, tp and tp["rate"]
w.set_mode("WFM")
w.tune(99_100_000)
w.audio_view.set_kind("mpx")
pump(1.2)
tp = fr["tapfft"]
assert tp["kind"] == "mpx" and tp["real"]
k = tp["khz"]
pilot = tp["db"][np.argmin(abs(k - 19))]
near = np.median(tp["db"][(k > 15.5) & (k < 17.5)])
assert pilot > near + 15, (pilot, near)            # the 19 kHz stereo pilot stands out
w.audio_view.set_kind(None)
pump(0.3)
assert w.engine.tap_kind is None
print(f"9. zoom view: channel IF and FM MPX (pilot {pilot - near:.0f} dB above the floor)")

# 10. level bar: Range/Offset drive the spectrum scale; Zoom; Contrast; styles; peak marks
w.offset_sl.setValue(-30)
w.range_sl.setValue(70)
assert (w.db_max.value(), w.db_min.value()) == (-30, -100) and w.view.db_max == -30
w.db_max.setValue(-10)
assert w.offset_sl.value() == -10
w.zoom_sl.setValue(100)
pump(0.4)
assert w.view.view_span() < 15e3, w.view.view_span()
w.zoom_sl.setValue(0)
pump(0.4)
assert w.view.view_span() > 2e6
w.wf_auto.setChecked(False)
w.contrast_sl.setValue(100)
pump(0.3)
lo, hi = w.view.wf_levels
assert abs(lo - w.view.db_min) < 1 and hi < w.view.db_max - 50
for i in range(w.spec_style.count()):
    w.spec_style.setCurrentIndex(i)
    pump(0.15)
w.peak_marks.setChecked(True)
pump(0.6)
shown = [d for d, t in w.view._pm_items if d.isVisible()]
assert 1 <= len(shown) <= 6, len(shown)
print(f"10. level bar sliders, contrast, 4 spectrum styles, {len(shown)} peak markers")

# 11. map: help text when there are no stations / no tiles (paints without errors)
w.map.online = False
w.map.tile_errors, w.map.tiles_ok, w.map.last_error = 3, 0, "Host not found"
w.main_tabs.setCurrentIndex(1)
pump(0.3)
img = w.map.grab()
assert not img.isNull()
w.main_tabs.setCurrentIndex(0)
print("11. map shows help when it has no stations or can't load the street map")

w.no_save = True
w.close()
print("OK")
