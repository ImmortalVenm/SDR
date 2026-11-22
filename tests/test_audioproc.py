import sys, numpy as np; sys.path.insert(0, '.')
from skywave.audioproc import AudioProcessor, CtcssDetector
from skywave.dsp import Receiver
from skywave.sources import SimulatorSource
fs = 48000; rng = np.random.default_rng(0)
t = np.arange(fs * 4) / fs

def band_db(x, lo, hi):
    F = np.abs(np.fft.rfft(x * np.hanning(len(x)))) ** 2; fr = np.fft.rfftfreq(len(x), 1 / fs)
    return 10 * np.log10(F[(fr >= lo) & (fr <= hi)].sum())

# --- noise reduction: 800 Hz 'voice' burst + white noise
sig = 0.2 * np.sin(2 * np.pi * 800 * t) * (np.sin(2 * np.pi * 1.5 * t) > 0)
x = (sig + 0.03 * rng.standard_normal(len(t))).astype(np.float32)
for lvl in ("Off", "Light", "Medium", "Strong"):
    ap = AudioProcessor(); ap.configure(nr=lvl)
    y = np.concatenate([ap(x[i:i + 1600]) for i in range(0, len(x), 1600)])[fs:]
    print(f"NR {lvl:6s}: tone {band_db(y,780,820):6.1f} dB   noise 2-4k {band_db(y,2000,4000):6.1f} dB")

# --- automatic notch: speech-like signal + steady 1500 Hz whistle
voice = 0.15 * np.sin(2 * np.pi * np.cumsum(180 + 60 * np.sin(2 * np.pi * 0.8 * t)) / fs * 3)
x = (voice + 0.1 * np.sin(2 * np.pi * 1500 * t) + 0.003 * rng.standard_normal(len(t))).astype(np.float32)
for anf in (False, True):
    ap = AudioProcessor(); ap.configure(anf=anf)
    y = np.concatenate([ap(x[i:i + 1600]) for i in range(0, len(x), 1600)])[2 * fs:]
    print(f"ANF {anf!s:5s}: whistle 1500 Hz {band_db(y,1490,1510):6.1f} dB  voice 400-900 {band_db(y,400,900):6.1f} dB")

# --- CTCSS through the full NFM chain (simulator 146.52 uses 100.0 Hz, 462.5625 uses 141.3 Hz)
for f, center, want in ((146_520_000, 146_000_000, 100.0), (462_562_500, 462_000_000, 141.3)):
    sim = SimulatorSource(); sim.center_freq = center
    for st in sim.stations:
        pass
    sim.stations = [(f, "nfm_voice", 0.05, {"ctcss": want})]
    rx = Receiver(); rx.configure(mode="NFM"); rx.offset = f - center
    for _ in range(30 * 6):
        rx.process(sim._generate(sim.block_size()))
    print(f"CTCSS {f/1e6:.4f}: detected {rx.ctcss_tone} (want {want})")
    assert rx.ctcss_tone == want
    rx.configure(tone_sql=123.0)
    for _ in range(10):
        rx.process(sim._generate(sim.block_size()))
    print(f"   tone squelch 123.0 -> open={rx.squelch_open}; ", end="")
    assert not rx.squelch_open
    rx.configure(tone_sql=want)
    for _ in range(10):
        rx.process(sim._generate(sim.block_size()))
    print(f"tone squelch {want} -> open={rx.squelch_open}")
