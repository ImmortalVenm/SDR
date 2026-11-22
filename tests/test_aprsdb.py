import sys, os, time, tempfile; sys.path.insert(0, '.')
from skywave.aprsdb import StationDB
from skywave.aprs import parse_aprs, enc_uncompressed
db = StationDB(); db.home = (34.0, -118.0)
t0 = time.time() - 600
for i in range(5):   # a car moving east, one beacon a minute
    info = "!" + enc_uncompressed(34.0, -118.0 + 0.01 * i, "/", ">") + "090/030 test"
    pkt = dict(src="KD6SIM-9", dest="APRS", path=["WIDE1-1"], info=info, time=t0 + 60 * i, tnc2="x")
    pkt.update(parse_aprs(info)); db.update(pkt)
info = ";FIELDDAY *111530z" + enc_uncompressed(34.1, -118.1, "/", ";") + "obj"
pkt = dict(src="KD6HOM", dest="APRS", path=[], info=info, time=t0); pkt.update(parse_aprs(info)); db.update(pkt)
st = db.stations["KD6SIM-9"]
d, b = db.dist_brg(st)
print("car track points:", len(st.track), f"dist {d:.2f} mi brg {b:.0f}", st.speed_mph, st.course)
assert len(st.track) == 5 and 2.2 < d < 2.4 and 85 < b < 95 and st.count == 5
assert db.stations["FIELDDAY"].is_object and db.stations["FIELDDAY"].src == "KD6HOM"
# kill the object
info = ";FIELDDAY _111530z" + enc_uncompressed(34.1, -118.1, "/", ";")
pkt = dict(src="KD6HOM", dest="APRS", path=[], info=info, time=t0); pkt.update(parse_aprs(info)); db.update(pkt)
assert "FIELDDAY" not in db.stations
# persistence
tmp = tempfile.mkdtemp(); path = os.path.join(tmp, "s.json")
db.save(path); db2 = StationDB(); n = db2.load(path)
assert n == 1 and len(db2.stations["KD6SIM-9"].track) == 5
# rebuild from packets.log
log = os.path.join(tmp, "packets.log")
with open(log, "w") as fh:
    ts = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(time.time() - 30))
    fh.write(f"{ts} KD6MIC-7>SUSRPY,WIDE1-1:" + "`" + "".join(chr(v) for v in (46, 28 + 12, 28, 31, 28, 28)) + ">/test\n")
    fh.write(f"{ts} KD6HOM>APRS:=" + enc_uncompressed(34.05, -118.33, "/", "-") + "Home\n")
    fh.write("2000-01-01 00:00:00 OLD>APRS:!3400.00N/11800.00W-too old\n")
db3 = StationDB(); n = db3.import_log(log)
print("from log:", {k: (round(s.lat, 4), round(s.lon, 4), s.symbol_name) for k, s in db3.stations.items()})
assert n == 2 and "OLD" not in db3.stations and abs(db3.stations["KD6HOM"].lat - 34.05) < 1e-4
print("aprsdb OK")
