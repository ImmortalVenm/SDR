import sys; sys.path.insert(0, '.')
from skywave.aprs import parse_aprs, enc_mic_e, enc_compressed, enc_uncompressed, distance_bearing
def near(a, b, tol=0.001): return abs(a - b) < tol
# spec examples
p = parse_aprs("=/5L!!<*e7> sTComment")
print("compressed spec:", p["lat"], p["lon"], p["symbol"], p["comment"]); assert near(p["lat"], 49.5) and near(p["lon"], -72.75)
p = parse_aprs("`(_fn\"Oj/", "S32UVT")  # 5th char P-Z = +100 deg longitude offset
print("mic-e spec:", p["lat"], p["lon"], p["speed_mph"], p["course"], p["symbol"])
assert near(p["lat"], 33 + 25.64 / 60) and near(p["lon"], -(112 + 7.74 / 60)) and p["course"] == 251 and near(p["speed_mph"], 20 * 1.150779, 0.1)
p = parse_aprs("@092345z4903.50N/07201.75W_090/005g010t066r002h55b10150 WX station")
print("weather:", p["lat"], p["lon"], p["symbol_name"], p["weather"], repr(p["comment"]))
assert p["weather"]["temp_f"] == 66 and p["weather"]["wind_mph"] == 5 and near(p["lat"], 49.058333)
p = parse_aprs(";EVENT    *111700z3403.00N/11805.00W.Field day")
print("object:", p["name"], p["lat"], p["lon"], p["comment"]); assert p["name"] == "EVENT"
p = parse_aprs("!3400.00N/11800.00W>270/035/A=000500 mobile")
print("course/speed/alt:", p["course"], p["speed_mph"], p["alt_ft"], p["comment"]); assert p["course"] == 270 and p["alt_ft"] == 500
p = parse_aprs("!34  .  N/118  .  W-ambiguous")
print("ambiguous:", p["lat"], p["lon"])
# encoder round trips
for lat, lon, kn, crs in ((34.95, -120.43, 30, 90), (-33.86, 151.21, 0, 0), (51.5, -0.12, 55, 359), (35.2, -105.0, 12, 180)):
    d, i = enc_mic_e(lat, lon, kn, crs)
    p = parse_aprs(i, d); assert near(p["lat"], lat, 0.0002) and near(p["lon"], lon, 0.0002) and p["course"] == crs, (lat, lon, p)
    p = parse_aprs("!" + enc_compressed(lat, lon, "/", ">", crs, kn))
    assert near(p["lat"], lat, 1e-4) and near(p["lon"], lon, 1e-4), p
    p = parse_aprs("!" + enc_uncompressed(lat, lon))
    assert near(p["lat"], lat, 0.0002) and near(p["lon"], lon, 0.0002), p
print("round trips OK")
d, b = distance_bearing(34.0, -118.0, 34.0, -117.0)
print(f"1 deg lon at 34N: {d:.1f} mi bearing {b:.0f}"); assert 56 < d < 58 and 89 < b < 91
