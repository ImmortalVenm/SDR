"""VFO fixes: new VFO never lands on another, copies squelch/tone; bookmarks keep squelch/tone;
VFO presets save/load; ★ favourites toggle."""
import os, sys, tempfile
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ["SKYWAVE_HOME"] = tempfile.mkdtemp()
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from PyQt6.QtWidgets import QApplication
app = QApplication.instance() or QApplication([])
from skywave import app as skapp, store

w = skapp.MainWindow()
w.auto_mode.setChecked(False)
w.set_mode("NFM"); w.step["NFM"] = 12500
w.tune(462.5625e6)
w.sq_slider.setValue(12)
w.tone_combo.setCurrentIndex(w.tone_combo.findData(88.5))
first = w.av.id

# --- bug 1 + 2: user's exact sequence
w.add_vfo()                              # VFO 2
assert w.av.squelch == 12 and w.sq_slider.value() == 12, "new VFO must copy the squelch"
assert w.av.tone == 88.5, "new VFO must copy the tone squelch"
w.select_vfo(first)
w.add_vfo()                              # VFO 3 — used to land on VFO 2
fs = [v.freq for v in w.vfo_list.values()]
assert len(set(round(f) for f in fs)) == len(fs), f"two VFOs on the same frequency: {fs}"
for a in fs:
    for b in fs:
        assert a == b or abs(a - b) >= 12500 * 0.9, (a, b)
print("new VFOs on free channels, squelch/tone copied:", [round(f / 1e6, 4) for f in fs])

# --- bug 5: bookmarks remember squelch + tone
b = store.Bookmark("Rpt", 462.675e6, "NFM", 12500, "GMRS", squelch=9, tone=141.3)
w.sq_slider.setValue(0); w.tone_combo.setCurrentIndex(0)
w.tune_bookmark(b)
assert w.sq_slider.value() == 9 and w.av.tone == 141.3, (w.sq_slider.value(), w.av.tone)
store.save_bookmarks([b]); bb = store.load_bookmarks()[0]
assert bb.squelch == 9 and bb.tone == 141.3
old = store.Bookmark("Old", 146.52e6, "NFM", 12500)          # older bookmarks leave squelch alone
w.tune_bookmark(old); assert w.sq_slider.value() == 9
print("bookmarks keep squelch + tone OK")

# --- bug 6: presets
w.sq_slider.setValue(7)
n = w.save_vfo_preset("GMRS watch")
before = [(round(v.freq), v.squelch, v.tone) for v in w.vfo_list.values()]
w.remove_active_vfo(); w.add_vfo(146.52e6, "NFM", 12500, squelch=0)
w.tune(156.8e6)
assert w.load_vfo_preset("GMRS watch")
after = [(round(v.freq), v.squelch, v.tone) for v in w.vfo_list.values()]
assert after == before, (before, after)
s2 = store.load_settings(); assert "GMRS watch" in s2.get("vfo_presets", {})
print(f"preset saved/loaded ({n} VFOs) OK")

# --- bug 7: ★ favourites
w.tune(462.7125e6)
assert w.fav_btn.text() == "☆"
w.toggle_favourite(); assert w.fav_btn.text() == "★" and any(b.group == "Favorites" for b in w.bookmarks)
w.bm_fav_only.setChecked(True)
groups = [w.bm_tree.topLevelItem(i).text(0) for i in range(w.bm_tree.topLevelItemCount())]
assert groups == ["Favorites"], groups
w.tune(462.725e6); assert w.fav_btn.text() == "☆"
w.tune(462.7125e6); assert w.fav_btn.text() == "★"
w.toggle_favourite(); assert w.fav_btn.text() == "☆" and not any(b.group == "Favorites" for b in w.bookmarks)
print("★ favourites OK")
w.close()
