import sys, numpy as np; sys.path.insert(0,'.')
from skywave.dsp import Receiver
from skywave.sources import SimulatorSource
rng = np.random.default_rng(0)
res = []
for nb in (0, 9):
    sim = SimulatorSource(); sim.center_freq = 121_000_000
    sim.stations = [(121_500_000, "am_tone", 0.01, {})]
    rx = Receiver(); rx.configure(mode="AM", nb_level=nb); rx.offset = 500_000
    out = []
    for i in range(45):
        iq = sim._generate(sim.block_size())
        idx = rng.integers(0, len(iq), 40)          # ignition-style impulses
        iq[idx] += 0.8 * np.exp(1j * rng.uniform(0, 6.28, 40))
        out.append(rx.process(iq - iq.mean())[0][:, 0])
    a = np.concatenate(out)[24000:]
    F = np.abs(np.fft.rfft(a * np.hanning(len(a)))); fr = np.fft.rfftfreq(len(a), 1/48000)
    tone = F[np.abs(fr-800) < 5].max(); noise = np.median(F[(fr > 1500) & (fr < 4000)])
    res.append(20*np.log10(tone/noise))
    print(f"noise blanker {'on ' if nb else 'off'}: tone-to-noise {20*np.log10(tone/noise):.1f} dB")

assert res[1] - res[0] > 6, res
