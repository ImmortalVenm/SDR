"""1.9.0 in the main window: overload warning + Lower RF gain, "Use the scan step for tuning",
16 kHz on 2 m / 70 cm (with a one-time move of a remembered 12.5 kHz), D-STAR list, My callsigns
in gold, UTC clock, bug report."""
import json, os, sys, tempfile, time
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
HOME = tempfile.mkdtemp()
os.environ["SKYWAVE_HOME"] = HOME
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from skywave import store
from skywave.aprs import base_call, is_mine, parse_callsigns
from skywave.bandplan import BAND_SELECT, SCAN_PRESETS, band_at

# --- callsign helpers
assert parse_callsigns("kn6gwb, WSLN761;  ") == {"KN6GWB", "WSLN761"}
assert base_call("KN6GWB-9") == base_call("KN6GWB B") == base_call("kn6gwb/p") == "KN6GWB"
assert is_mine("KN6GWB-7", {"KN6GWB"}) and not is_mine("KN6GWX", {"KN6GWB"}) and not is_mine("KN6GWB", set())

# --- 16 kHz for 2 m / 70 cm, everywhere they're set
assert band_at(146.52e6).bw == 16e3 and band_at(446.0e6).bw == 16e3
assert {p[0]: p[5] for p in SCAN_PRESETS}["2 m Ham FM 144.4–148"] == 16e3
assert {b[0]: b[5] for b in BAND_SELECT}["70 cm Ham"] == 16e3
assert {b.name: b.bw for b in store.default_bookmarks()}["2 m National Simplex Calling"] == 16e3
with open(store.SETTINGS_PATH, "w") as fh:
    json.dump({"band_memory": {"2 m Ham": {"freq": 146.52e6, "mode": "NFM", "bw": 12500, "step": 5000},
                               "70 cm Ham": {"freq": 446e6, "mode": "NFM", "bw": 25000, "step": 12500}},
               "source": "Simulator"}, fh)
s = store.load_settings()
assert s["band_memory"]["2 m Ham"]["bw"] == 16e3, "remembered 12.5 kHz moves up once"
assert s["band_memory"]["70 cm Ham"]["bw"] == 25e3, "a width you chose yourself stays"
assert s["migrated_ham_bw"] and s["scan_tune_step"] is False and s["my_callsigns"] == ""
print("1. 2 m / 70 cm at 16 kHz; remembered 12.5 kHz moved up once")

from PyQt6.QtWidgets import QApplication
app = QApplication.instance() or QApplication([])
from skywave import app as skapp
from skywave.dstar import DECODER_NAME


def pump(sec):
    e = time.time() + sec
    while time.time() < e:
        app.processEvents()
        time.sleep(0.01)


w = skapp.MainWindow()
w.resize(1500, 900)
w.show()
w.start_radio()
a = w.engine.audio
a.available, a.check, a.open = True, (lambda: None), (lambda *x, **k: True)
pump(0.8)

# --- 2. overload: hint bar, status line, Lower RF gain
w.gain_auto.setChecked(True)
fr = dict(w._pending_frame or {})
w._frame_in(dict(fr, overload=True, clip=0.01) if fr else {"overload": True})
w._update_hint()
assert w._hint_key == "overload" and "Overload" in w.hint_lbl.text(), w._hint_key
w.hint_btn.click()
assert not w.gain_auto.isChecked() and abs(float(w.gain_lbl.text().split()[0]) - 20) < 2, w.gain_lbl.text()
w._update_hint()
assert w._hint_key != "overload"
w._ovl_t = time.monotonic()
before = float(w.gain_lbl.text().split()[0])
w._lower_gain()
assert float(w.gain_lbl.text().split()[0]) <= before - 9.5 or float(w.gain_lbl.text().split()[0]) == 0.0
print("2. overload: warning in the hint bar; Lower RF gain goes manual ~20 dB, then ~10 dB less")

# --- 3. scan step for tuning: off leaves your step alone, on sets it
w.scan_preset.setCurrentIndex([p[0] for p in SCAN_PRESETS].index("2 m Ham FM 144.4–148") + 1)
w.step["NFM"] = 12_500
w.scan_tune_step.setChecked(False)
w._scan_toggle(True)
pump(0.3)
assert w.scanner.active and w.step["NFM"] == 12_500
w._scan_toggle(False)
w.scan_tune_step.setChecked(True)
w._scan_toggle(True)
pump(0.3)
assert w.step["NFM"] == 5_000, w.step["NFM"]
w._scan_toggle(False)
assert w.step["NFM"] == 5_000, "kept after stopping"
assert w._collect_settings()["scan_tune_step"] is True
print("3. 'Use the scan step for tuning': off by default; on sets the step and keeps it")

# --- 4. D-STAR in the Decoder list; events fill one row per transmission; mine in gold
assert w.dec_combo.findText(DECODER_NAME) >= 0
w.my_calls_edit.setText("kn6gwb, WSLN761")
w._set_my_calls()
assert w.map.mine == {"KN6GWB", "WSLN761"}
vid = w.av.id
t0 = time.time()
base = dict(type="dstar", time=t0, started=t0, my="KN6GWB", my2="D74", ur="CQCQCQ", rpt1="DIRECT",
            rpt2="DIRECT", text="", freq=145.0e6)
w._on_packet(vid, dict(base, event="header"))
w._on_packet(vid, dict(base, event="text", text="Hello from Skywave"))
w._on_packet(vid, dict(base, event="gps", gps="$$CRC...", lat=34.95, lon=-120.4333))
assert w.dstar_table.rowCount() == 1
row = [w.dstar_table.item(0, c).text() for c in range(6)]
assert row[1] == "KN6GWB / D74" and row[2] == "CQCQCQ" and row[3] == "direct" and row[4] == "Hello from Skywave"
assert row[5] == "34.9500, -120.4333", row
assert w.dstar_table.item(0, 1).font().bold()
w._on_packet(vid, dict(base, event="header", started=t0 + 5, my="W1AW"))
assert w.dstar_table.rowCount() == 2 and not w.dstar_table.item(0, 1).font().bold()
# D-PRS position arrives like an APRS packet: table + map, and it's mine
from skywave.aprs import parse_aprs
info = "!3457.00N/12026.00W>test"
pkt = dict(src="KN6GWB", dest="API74", path=["DSTAR*"], info=info, ctrl=3, pid=0xF0, via="D-PRS",
           tnc2="KN6GWB>API74,DSTAR*:" + info, time=t0)
pkt.update(parse_aprs(info, "API74"))
w._on_packet(vid, pkt)
assert w.pkt_table.item(0, 1).text() == "KN6GWB" and w.pkt_table.item(0, 1).font().bold()
st = w.aprs.stations.get("KN6GWB")
assert st is not None and w.map._is_mine(st)
assert os.path.exists(os.path.join(HOME, "dstar.log"))
print("4. D-STAR rows (callsign, to, via, message, GPS); D-PRS on the map; my calls in gold")

# --- 5. UTC clock; bug report
w._tick_clock()
assert w.utc_lbl.text().endswith("UTC") and "Local:" in w.utc_lbl.toolTip()
from skywave.bugreport import build_report
rep = build_report(w)
assert "Skywave SDR 1.9.0" in rep and "## Scanner" in rep and "log lines" in rep
assert "KN6GWB" not in rep.split("## Last")[0], "callsigns are not put in the report"
print("5. UTC clock in the status bar; bug report builds (no callsigns, no home location)")

s = w._collect_settings()
assert s["my_callsigns"] == "kn6gwb, WSLN761"
w.engine.stop()
print("OK")
