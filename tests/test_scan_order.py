"""Scanner order: up the band like a hardware scanner, no DC-spike stops, mirror images ignored."""
import os, sys
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import numpy as np
import skywave.scanner as sc
from skywave.scanner import Scanner

FS, N = 2.4e6, 8192
clock = [0.0]; sc.time.monotonic = lambda: clock[0]

def frame(center, sigs):
    lin = np.ones(N)
    base = center - FS / 2
    for f, snr_db in sigs:
        i = int((f - base) / (FS / N))
        if 0 <= i < N:
            lin[i - 10:i + 10] = 10 ** (snr_db / 10)
    return dict(lin=lin, enbw=1.0, noise_bin=1.0, center=center, fs=FS)

tuned = []
s = Scanner(lambda f, m, b, c: tuned.append((f, c)))
s.dwell, s.hang = 0.15, 0.3
hits = []
s.on_hit_start = lambda h: hits.append(round(h.freq / 1e3, 1))
chans = Scanner.range_channels(144e6, 148e6, 12.5e3, "NFM", 12.5e3)

# 1) no window is centred on (or right next to) a channel: the DC spike can't cause stops
for w in s.plan(chans, FS):
    if len(w.channels) > 1:
        assert min(abs(c.freq - w.center) for c in w.channels) >= 6.25e3, w.center
print("window centres clear of channels OK")

# 2) three busy channels in the first window are visited low -> high, every sweep
s.start(chans, FS)
w0 = s.windows[0]
busy = [w0.channels[60].freq, w0.channels[10].freq, w0.channels[35].freq]   # given out of order
loud = {busy[0]: 40, busy[1]: 15, busy[2]: 25}                              # loudest is NOT lowest
for step in range(3000):
    clock[0] += 0.033
    c = round(s.windows[s.wi].center)
    # the lowest busy channel talks for 1 s, the middle one for 3 s, the top one for 5 s
    # (repeating every 10 s), so after each stop the scanner should find the next one UP
    t = clock[0] % 10
    on = {busy[1]: t < 1, busy[2]: t < 3, busy[0]: t < 5}
    sigs = [(f, loud[f]) for f in busy if on[f]] if s.wi == 0 else []
    s.on_frame(frame(c, sigs))
order = [h for h in hits]
first3 = order[:3]
want = sorted(round(f / 1e3, 1) for f in busy)
assert first3 == want, f"expected {want} (low to high), got {first3}"
print("visit order:", order[:9], "OK (ascending within each sweep)")

# 3) a strong signal's mirror image is not reported as a hit
hits.clear(); clock[0] = 0
s2 = Scanner(lambda *a: None); s2.on_hit_start = lambda h: hits.append(round(h.freq / 1e3, 1))
s2.start(Scanner.range_channels(146e6, 147.5e6, 12.5e3, "NFM", 12.5e3), FS)
c = s2.windows[0].center
real = s2.windows[0].channels[75].freq
mirror_f = 2 * c - real
mirror_ch = min(s2.windows[0].channels, key=lambda ch: abs(ch.freq - mirror_f)).freq
for _ in range(40):
    clock[0] += 0.033
    s2.on_frame(frame(c, [(real, 45), (mirror_ch, 12)]))   # image ~33 dB below the real signal
assert hits and hits[0] == round(real / 1e3, 1), hits
assert round(mirror_ch / 1e3, 1) not in hits, hits
print("mirror image ignored OK:", hits[:3])
