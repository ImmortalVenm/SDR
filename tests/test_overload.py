"""1.9.0: an overloaded dongle (a handheld transmitting next to the antenna) shows phantom
signals. The scanner must not stop on anything while the engine reports overload, and must
stop normally again once the overload clears. The engine must flag clipped 8-bit samples."""
import os, sys, time
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import numpy as np
from skywave.scanner import Scanner
from skywave import engine as E
from skywave.sources import u8_to_iq

FS = 2.4e6
N = 16384


def frame(center, signals, overload=False):
    f = center - FS / 2 + (np.arange(N) + 0.5) * FS / N
    lin = np.ones(N)
    for s in signals:
        lin[np.abs(f - s) < 3e3] += 200.0
    return dict(lin=lin, enbw=1.0, noise_bin=1.0, center=center, fs=FS, overload=overload)


tuned = []
centre = [None]


def tune(f, mode, bw, c):
    tuned.append(f)
    if c is not None:
        centre[0] = c


sc = Scanner(tune)
sc.dwell = 0.05
msgs = []
sc.on_status = msgs.append
hits = []
sc.on_hit_start = hits.append
chans = Scanner.range_channels(146.31e6, 146.6e6, 5e3, "NFM", 16e3)
sc.start(chans, FS)
# phantom at 146.370 plus the real signal at 146.525, while overloaded: no stop at all
t0 = time.monotonic()
while time.monotonic() - t0 < 0.6:
    sc.on_frame(frame(centre[0], [146.370e6, 146.525e6], overload=True))
    time.sleep(0.01)
assert not hits, [h.freq for h in hits]
assert sc.overload_frames > 0 and any("Overload" in m for m in msgs)
# overload gone (radio moved away): the phantom is gone too, and it stops on 146.525
t0 = time.monotonic()
while time.monotonic() - t0 < 1.2 and not hits:
    sc.on_frame(frame(centre[0], [146.525e6]))
    time.sleep(0.01)
assert hits and abs(hits[0].freq - 146.525e6) < 1, [h.freq for h in hits]

# the engine's clip measure on real 8-bit samples
rng = np.random.default_rng(0)
quiet = u8_to_iq(rng.integers(100, 156, 200_000, dtype=np.uint8).tobytes())
loud = rng.integers(0, 256, 200_000, dtype=np.uint8)
loud[::50] = 255                                       # 2 % of values at the rail
loud = u8_to_iq(loud.tobytes())
def share(iq):
    pk = np.maximum(np.abs(iq.real), np.abs(iq.imag))
    return np.count_nonzero(pk > E.CLIP_LEVEL) / len(iq)
assert share(quiet) == 0
assert share(loud) > E.OVERLOAD_SHARE
print("test_overload OK")
