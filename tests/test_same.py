"""NOAA weather alert (SAME) decoder: header parsing, county filter, and decoding from audio —
clean, noisy, slightly off-speed, through the NFM demodulator, and fed in small chunks."""
import os, sys, time, datetime as dt
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import numpy as np
from skywave import same

HDR = "ZCZC-WXR-TOR-006083-006079+0045-3331420-KEC62/NW-"   # day 333 = 29 Nov, 14:20 UTC

# 1) parsing
now = dt.datetime(2026, 11, 29, 15, 0, tzinfo=dt.timezone.utc)
a = same.parse_header(HDR, now)
assert a["event"] == "TOR" and a["event_name"] == "Tornado Warning" and not a["test"]
assert a["areas"] == ["Santa Barbara County, CA", "San Luis Obispo County, CA"], a["areas"]
assert a["issued"] == dt.datetime(2026, 11, 29, 14, 20, tzinfo=dt.timezone.utc), a["issued"]
assert a["expires"] - a["issued"] == dt.timedelta(minutes=45)
assert a["station"] == "KEC62/NW" and a["org_name"] == "National Weather Service"
assert same.parse_header("ZCZC-WXR-TOR-0060X3+0045-3331420-KEC62/NW-") is None
jan = same.parse_header("ZCZC-WXR-RWT-006083+0015-3651800-KEC62/NW-",
                        dt.datetime(2027, 1, 2, tzinfo=dt.timezone.utc))
assert jan["issued"].year == 2026, "header from 31 Dec decoded in January belongs to last year"
print("1. header parsing OK:", a["event_name"], "|", ", ".join(a["areas"]))

# 2) county filter
assert same.matches_counties(a, ["006083"]) and same.matches_counties(a, ["06079"])
assert not same.matches_counties(a, ["006111"])
assert same.matches_counties(a, [])                     # no filter = everything
st = same.parse_header("ZCZC-WXR-SVR-006000+0100-3331420-KEC62/NW-", now)
assert same.matches_counties(st, ["006083"]), "whole-state alert includes my county"
print("2. county filter OK")

def decode(audio, chunk=1600):
    d = same.SameDecoder(); out = []
    for i in range(0, len(audio), chunk):
        out += d.process(audio[i:i + chunk])
    out += d.process(np.zeros(48_000 * 3, np.float32))   # flush
    return out

# 3) clean audio, fed in ~33 ms chunks like the engine does
t0 = time.time()
res = decode(same.same_message(HDR))
alerts = [r for r in res if r["kind"] == "alert"]; ends = [r for r in res if r["kind"] == "end"]
assert len(alerts) == 1 and alerts[0]["raw"] == HDR, res
assert len(ends) == 1, res
print(f"3. clean: 1 alert + 1 end-of-message (3 copies merged)  [{time.time()-t0:.1f}s for {len(same.same_message(HDR))/48000:.0f}s of audio]")

# 4) noisy and 0.5% off-speed
for noise, err in ((0.25, 1.0), (0.35, 1.005), (0.35, 0.995)):
    res = decode(same.same_message(HDR, noise=noise, rate_error=err, seed=7))
    alerts = [r for r in res if r["kind"] == "alert"]
    assert len(alerts) == 1 and alerts[0]["raw"] == HDR, (noise, err, [r.get("raw") for r in res])
print("4. noisy (SNR ~3 dB) and ±0.5% off-speed: decoded OK")

# 5) a weekly test is flagged as a test
res = decode(same.same_message("ZCZC-WXR-RWT-006083-006079+0015-3331700-KEC62/NW-", attention_s=0))
assert res and res[0]["test"] and res[0]["event_name"] == "Required Weekly Test"
print("5. Required Weekly Test recognised as a test")

# 6) through the real NFM demodulator: FM-modulate the audio onto IQ and receive it
from skywave.dsp import Receiver
fs = 240_000
msg = same.same_message(HDR, attention_s=1, voice_s=0.5)
up = np.interp(np.arange(int(len(msg) * fs / 48_000)) / fs * 48_000, np.arange(len(msg)), msg)
dev = 5_000
iq = np.exp(1j * 2 * np.pi * dev * np.cumsum(up) / fs).astype(np.complex64)
iq = iq + 0.05 * (np.random.default_rng(3).standard_normal(len(iq)) + 1j * np.random.default_rng(4).standard_normal(len(iq))).astype(np.complex64)
rx = Receiver(fs); rx.configure(mode="NFM", bw=12_500)
d = same.SameDecoder(); res = []
blk = 8000
for i in range(0, len(iq), blk):
    rx.process(iq[i:i + blk])
    res += d.process(rx.last_raw)
res += d.process(np.zeros(48_000 * 3, np.float32))
alerts = [r for r in res if r["kind"] == "alert"]
assert len(alerts) == 1 and alerts[0]["raw"] == HDR, [r.get("raw") for r in res]
print("6. through the NFM demodulator: decoded OK")
