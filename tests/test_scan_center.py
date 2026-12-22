"""1.8.2: the scanner stops on the middle of a signal, not on the first channel at its edge.

Uses the real 2 m / 70 cm / GMRS / shortwave presets with modulated signals through the real FFT."""
import os, sys
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import numpy as np
import skywave.scanner as sc
from skywave.bandplan import SCAN_PRESETS
from skywave.dsp import Spectrum
from skywave.scanner import Scanner

FS, N = 2.4e6, 65536
clock = [0.0]; sc.time.monotonic = lambda: clock[0]
rng = np.random.default_rng(5)


def baseband(kind):
    """0.5 s of voice-like modulation (several tones, chopped into syllables)."""
    t = np.arange(int(FS / 2)) / FS
    v = sum(a * np.sin(2 * np.pi * f * t + p) for a, f, p in
            ((.4, 420, 0), (.3, 910, 1), (.2, 1730, 2), (.1, 2600, 3))) * (.3 + .7 * np.sin(2 * np.pi * 4 * t) ** 2)
    if kind == "AM":
        return (1 + .8 * v) / 1.8
    return np.exp(2j * np.pi * np.cumsum(5000 * v + 600 * np.sin(2 * np.pi * 100 * t)) / FS)


BB = {k: baseband(k).astype(np.complex64) for k in ("NFM", "AM")}


def preset(prefix):
    return next(p for p in SCAN_PRESETS if p[0].startswith(prefix))


def scan(prefix, signals, secs, button=None):
    """Signals: (freq, dB over the noise in 12.5 kHz), always on. button: Scanner method pressed
    0.3 s into every stop. Returns the frequencies stopped on, in kHz."""
    _, a, b, step, mode, bw = preset(prefix)
    clock[0] = 0.0
    center, spec, stops, since = [0], Spectrum(4096), [], [None]

    def tune(f, m, w, c):
        if c is not None and round(c) != center[0]:
            center[0] = round(c); spec.reset()

    s = Scanner(tune)
    s.hang = 0.3
    s.on_hit_start = lambda h: (stops.append(round(h.freq / 1e3, 2)), since.__setitem__(0, clock[0]))
    s.start(Scanner.range_channels(a, b, step, mode, bw), FS)
    n0 = 0.04
    while clock[0] < secs:
        x = n0 * (rng.standard_normal(N) + 1j * rng.standard_normal(N)) / 2 ** .5
        t = np.arange(N) / FS
        k = int(clock[0] * FS) % (len(BB["NFM"]) - N)
        for f, db in signals:
            off = f - center[0]
            if abs(off) < FS * .48:
                amp = n0 * 10 ** ((db - 10 * np.log10(FS / 12500)) / 20)
                x = x + amp * BB[mode][k:k + N] * np.exp(2j * np.pi * off * t)
        lin = spec(x.astype(np.complex64))
        clock[0] += 1 / 30
        s.on_frame(dict(lin=lin, enbw=spec.enbw, noise_bin=spec.noise_bin(), center=center[0], fs=FS))
        if button and s.state == "hold" and clock[0] - since[0] > .3:
            getattr(s, button)()
    return stops


# 1) one station, weak to very strong: the stop is on its own channel
for prefix, f in (("2 m", 146.52e6), ("2 m", 145.14e6), ("70 cm", 446.0e6), ("70 cm", 445.24e6),
                  ("FRS", 462.675e6), ("Shortwave", 9.58e6)):
    for db in (15, 25, 42):
        got = scan(prefix, [(f, db)], 4)
        assert got and got[0] == round(f / 1e3, 2), f"{prefix} {f/1e6} at {db} dB stopped on {got[:3]}"
print("1. stops on the signal's own channel OK")

# 2) a station at the seam between two windows of the sweep is still reported on its own channel
_, a, b, step, mode, bw = preset("2 m")
s = Scanner(lambda *x: None)
s.start(Scanner.range_channels(a, b, step, mode, bw), FS)
seam = s.windows[0].channels[-1].freq
for d in (-5e3, 0, 5e3, 10e3):
    got = scan("2 m", [(seam + d, 38)], 3)
    assert got and set(got) == {round((seam + d) / 1e3, 2)}, (d, got)
print("2. window seam OK")

# 3) one press of Lock out silences a station, however strong
for prefix, f in (("2 m", 146.52e6), ("70 cm", 446.0e6)):
    for db in (25, 42):
        got = scan(prefix, [(f, db)], 6, "lockout_current")
        assert got == [round(f / 1e3, 2)], (prefix, db, got)
print("3. one Lock out is enough OK")

# 4) Skip leaves the signal for the next station, and a neighbour 15 kHz up is not swallowed
got = scan("2 m", [(146.52e6, 30), (146.535e6, 27)], 5, "skip")
assert got[:4] == [146520.0, 146535.0, 146520.0, 146535.0], got
print("4. Skip goes to the next station OK")
