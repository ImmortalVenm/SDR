"""1.8.2: on 2 m the scan step (5 kHz) is smaller than the channel bandwidth (12.5 kHz), so a
signal is heard by several neighbouring channels. The scanner used to stop on the lowest of them,
5 kHz below the real frequency (off-centre, distorted, and the real channel never showed in the
log). It must stop on the channel the signal is centred on, and not stop again on its neighbour
when the signal comes back after the hang time."""
import os, sys, time
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import numpy as np
from skywave.scanner import Scanner

FS = 2.4e6
N = 16384


def frame(center, signals):
    """A spectrum frame: flat noise of 1 per bin plus a ±3 kHz NFM-like bump for each signal."""
    f = center - FS / 2 + (np.arange(N) + 0.5) * FS / N
    lin = np.ones(N)
    for s in signals:
        lin[np.abs(f - s) < 3e3] += 200.0
    return dict(lin=lin, enbw=1.0, noise_bin=1.0, center=center, fs=FS)


def run(signals_at, seconds, sc, centre_ref):
    """Feed frames for `seconds`; signals_at(t) gives the frequencies on air at time t."""
    t0 = time.monotonic()
    while time.monotonic() - t0 < seconds:
        sc.on_frame(frame(centre_ref[0], signals_at(time.monotonic() - t0)))
        time.sleep(0.01)


tuned = []
centre = [None]


def tune(f, mode, bw, c):
    tuned.append(f)
    if c is not None:
        centre[0] = c


sc = Scanner(tune)
sc.hang, sc.dwell = 0.15, 0.05
hits = []
sc.on_hit_start = lambda h: hits.append(h.freq)
chans = Scanner.range_channels(144.4e6, 148.0e6, 5e3, "NFM", 12.5e3)
sc.start(chans, FS)

# 1. one signal on 146.520, on for 0.4 s then off for 0.3 s, repeating
on = lambda t: (t % 0.7) < 0.4
run(lambda t: [146.52e6] if on(t) else [], 6.0, sc, centre)
assert hits, "no stop at all"
assert set(hits) == {146.52e6}, sorted(set(hits))
print(f"1. stops on 146.520 every time ({len(hits)} stops), never 146.515 or 146.525")

# 2. two stations 10 kHz apart taking turns (146.52, then 146.53): each found on its own channel
hits.clear()
turns = lambda t: [146.52e6] if (t % 1.0) < 0.4 else ([146.53e6] if 0.5 <= (t % 1.0) < 0.9 else [])
run(turns, 8.0, sc, centre)
assert {146.52e6, 146.53e6} <= set(hits) <= {146.52e6, 146.53e6}, sorted(set(hits))
print("2. two stations 10 kHz apart: both found on their own channels")

# 3. 12.5 kHz steps (70 cm): unchanged — each channel is its own
sc.stop()
hits.clear()
sc.start(Scanner.range_channels(440e6, 450e6, 12.5e3, "NFM", 12.5e3), FS)
turns70 = lambda t: [446.0e6] if (t % 1.0) < 0.4 else ([446.0125e6] if 0.5 <= (t % 1.0) < 0.9 else [])
run(turns70, 12.0, sc, centre)
assert {446.0e6, 446.0125e6} <= set(hits) <= {446.0e6, 446.0125e6}, sorted(set(hits))
print("3. 70 cm 12.5 kHz channels: adjacent channels both found")
print("OK")
