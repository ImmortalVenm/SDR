"""1.9.0: D-STAR decoder (header callsigns, slow-data text, D-PRS GPS; no voice).

The over-the-air layout was compared bit for bit with the MMDVM modem firmware's transmit
code while it was written; the fixed values below (first scrambler bits, first interleave
positions, frame sync) come from that comparison, so a change to the layout fails here."""
import os, sys
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import numpy as np
from skywave import dstar as D
from skywave.dsp import Receiver

# --- fixed layout values
assert "".join(map(str, D.SCRAMBLE[:20])) == "00001110111100101100"
assert list(D.INTERLEAVE[:14]) == [0, 28, 56, 84, 112, 140, 168, 196, 224, 252, 280, 308, 336, 363]
assert sorted(D.INTERLEAVE) == list(range(660))
assert "".join(map(str, D.HEADER_SYNC[8:])) == "01010111" "01100101" "0000"

# --- header round trip, with errors the FEC must fix
h = D.build_header("KN6GWB", "D74", "CQCQCQ", "DIRECT", "DIRECT")
assert len(h) == 41 and D.parse_header(h)["my"] == "KN6GWB"
tx = D.encode_header(h)
assert D.decode_header_bits(tx) == h
rng = np.random.default_rng(3)
bad = tx.copy()
bad[rng.choice(660, 20, replace=False)] ^= 1
assert D.parse_header(D.decode_header_bits(bad)) == D.parse_header(h)
assert D.parse_header(h[:5] + b"X" + h[6:]) is None, "CRC must catch a damaged header"

# --- GPS checks
line = D.dprs_line("KN6GWB", "API74", ["DSTAR*"], "!3457.00N/12026.00W>test")
assert D._dprs(line)[0] == "KN6GWB"
assert D._dprs(line.replace("3457", "3458")) is None, "D-PRS CRC must catch damage"
assert D.nmea_ok("$GPGGA,123519,4807.038,N,01131.000,E,1,08,0.9,545.4,M,46.9,M,,*47")
assert not D.nmea_ok("$GPGGA,123519,4807.038,N,01131.000,E,1,08,0.9,545.4,M,46.9,M,,*48")
lat, lon = D._nmea_pos("$GPRMC,123519,A,3457.000,N,12026.000,W,0.0,0.0,231226,,*00")
assert abs(lat - 34.95) < 1e-6 and abs(lon + 120.4333333) < 1e-6


def events_from(x, chunk=1024):
    d = D.DStarDecoder()
    ev = []
    for i in range(0, len(x), chunk):
        ev += d.process(x[i:i + chunk])
    return ev


bits = D.build_stream(h, text="Hello from Skywave", gps=line, superframes=4)

# --- discriminator-level: both polarities, noise, clock error, off-frequency (DC)
for inv, noise, drift, dc in ((False, 0.1, 1.0, 0.0), (True, 0.3, 1.0, 0.0), (False, 0.3, 1.0002, 0.2)):
    x = D.gmsk_baseband(bits, invert=inv)
    x = np.concatenate((np.random.default_rng(0).normal(0, 0.3, 3000).astype(np.float32), x,
                        np.zeros(3000, np.float32)))
    if drift != 1.0:
        x = np.interp(np.arange(int(len(x) / drift)) * drift, np.arange(len(x)), x).astype(np.float32)
    x = x + np.random.default_rng(2).normal(0, noise, len(x)).astype(np.float32) + dc
    ev = events_from(x)
    kinds = [e.get("event") or e.get("via") for e in ev]
    assert kinds[0] == "header" and ev[0]["my"] == "KN6GWB" and ev[0]["my2"] == "D74", kinds
    assert any(e.get("type") == "dstar" and e["text"] == "Hello from Skywave" for e in ev), kinds
    pos = [e for e in ev if e.get("via") == "D-PRS"]
    assert pos and abs(pos[0]["lat"] - 34.95) < 1e-4 and abs(pos[0]["lon"] + 120.4333) < 1e-3, kinds
    assert kinds.count("D-PRS") == 1, "the same position line is shown once per transmission"
    assert kinds[-1] == "end", kinds

# --- late entry: tuned in after the header; the D-PRS line still gives the callsign
x = D.gmsk_baseband(D.build_stream(h, text="Hello from Skywave", gps=line, superframes=8))[48000:]
ev = events_from(x)
assert any(e.get("via") == "D-PRS" and e["src"] == "KN6GWB" for e in ev), ev

# --- noise alone gives nothing
assert events_from(np.random.default_rng(9).normal(0, 0.5, 48000 * 5).astype(np.float32)) == []

# --- through the real receiver: IQ at 2.4 Msps, NFM 16 kHz, 300 Hz off frequency
fs, off = 2_400_000, 200e3
short = D.build_stream(h, text="Hello from Skywave", gps=line, superframes=3)
f = np.repeat(D.gmsk_baseband(short).astype(np.float64), fs // 48000) * 1200.0 + 300.0
ph = 2 * np.pi * np.cumsum(f + off) / fs
g = np.random.default_rng(1)
iq = (0.3 * np.exp(1j * ph) + g.normal(0, 0.05, len(ph)) + 1j * g.normal(0, 0.05, len(ph))).astype(np.complex64)
rx = Receiver(fs)
rx.mode, rx.bw, rx._dirty, rx.offset = "NFM", 16000, True, off
dec = D.DStarDecoder()
ev = []
for i in range(0, len(iq), fs // 20):
    rx.process(iq[i:i + fs // 20])
    ev += dec.process(rx.last_disc)
kinds = [e.get("event") or e.get("via") for e in ev]
assert kinds[:1] == ["header"] and "D-PRS" in kinds, kinds
assert any(e.get("type") == "dstar" and e["text"] == "Hello from Skywave" for e in ev), kinds
print("test_dstar OK")
