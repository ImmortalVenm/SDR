import sys, time, numpy as np
sys.path.insert(0, '.')
from skywave.dsp import Receiver, Spectrum, band_snr_db, AUDIO_RATE
from skywave.sources import SimulatorSource

def run(center, vfo, mode, seconds=1.0, fs=2_400_000, bw=None, sq=None):
    sim = SimulatorSource(); sim.sample_rate = fs; sim.center_freq = center
    rx = Receiver(fs); rx.configure(mode=mode, bw=bw); rx.offset = vfo - center
    out = []; t0=time.perf_counter(); n=sim.block_size(); total=0
    while total < seconds*fs:
        iq = sim._generate(n); total += n
        a, lvl = rx.process(iq - iq.mean()); out.append(a)
    dt = time.perf_counter()-t0
    a = np.concatenate(out)[AUDIO_RATE//4:]
    return a, rx, dt/seconds

def peak_freq(x):
    w = np.hanning(len(x)); f = np.abs(np.fft.rfft(x*w)); fr = np.fft.rfftfreq(len(x), 1/AUDIO_RATE)
    f[fr<100]=0; return fr[np.argmax(f)], f, fr

def tone_db(x, hz):
    _, f, fr = peak_freq(x); i = np.argmin(abs(fr-hz)); return 20*np.log10(f[i-3:i+4].max()+1e-12)

a, rx, load = run(99_000_000, 99_100_000, 'WFM', 1.5)
L, R = a[:,0], a[:,1]
assert rx.stereo and tone_db(L,440)-tone_db(L,1000) > 20 and tone_db(R,1000)-tone_db(R,440) > 20
print(f"WFM stereo: stereo={rx.stereo} L peak={peak_freq(L)[0]:.0f} R peak={peak_freq(R)[0]:.0f} "
      f"sepL={tone_db(L,440)-tone_db(L,1000):.1f}dB sepR={tone_db(R,1000)-tone_db(R,440):.1f}dB load={load*100:.0f}%")
a, rx, load = run(101_000_000, 101_300_000, 'WFM', 1.0)
print(f"WFM mono 101.3: stereo={rx.stereo} rms={np.sqrt(np.mean(a**2)):.3f} load={load*100:.0f}%")
a, rx, load = run(121_000_000, 121_500_000, 'AM', 1.0)
print(f"AM 121.5: peak={peak_freq(a[:,0])[0]:.0f} Hz (want 800) load={load*100:.0f}%")
a, rx, load = run(144_000_000, 144_200_000, 'USB', 1.0)
print(f"USB 144.2: peak={peak_freq(a[:,0])[0]:.0f} Hz (want 1000)")
a, rx, load = run(144_000_000, 144_200_000, 'LSB', 1.0)
print(f"LSB on USB signal: rms={np.sqrt(np.mean(a**2)):.4f} (AGC'd noise)")
a, rx, load = run(144_000_000, 144_280_000, 'CW', 1.0)
print(f"CW 144.28: peak={peak_freq(a[:,0])[0]:.0f} Hz (want 700)")
assert abs(peak_freq(a[:,0])[0] - 700) < 20
a, rx, load = run(162_000_000, 162_550_000, 'NFM', 1.0)
print(f"NFM 162.55: level={rx.level_db:.1f} dBFS rms={np.sqrt(np.mean(a**2)):.3f} peak={peak_freq(a[:,0])[0]:.0f} load={load*100:.0f}%")
# CTCSS removal
a, rx, _ = run(146_000_000, 146_520_000, 'NFM', 1.5)
print(f"NFM ctcss 100Hz with tone filter: 100Hz={tone_db(a[:,0],100):.1f} dB vs 140Hz voice={tone_db(a[:,0],140):.1f}")
# squelch on empty channel
sim = SimulatorSource(); sim.center_freq=162_000_000
rx = Receiver(); rx.configure(mode='NFM'); rx.offset = 162_300_000-162_000_000
sp = Spectrum()
for _ in range(20):
    iq = sim._generate(sim.block_size()); lin = sp(iq)
    nb = sp.noise_bin(); nbd = 10*np.log10(nb*(rx.bw/(2.4e6/sp.n))/sp.enbw)
    rx.squelch_db = nbd + 6
    a, lvl = rx.process(iq)
print(f"empty channel: level={lvl:.1f} noise_est={nbd:.1f} open={rx.squelch_open} rms={np.sqrt(np.mean(a**2)):.4f}")
rx.offset = 550_000
for _ in range(10):
    iq = sim._generate(sim.block_size()); a,lvl = rx.process(iq)
print(f"WX1 channel: level={lvl:.1f} open={rx.squelch_open}")
snr = band_snr_db(sp.lin, sp.enbw, sp.noise_bin(), 162e6, 2.4e6, 162.55e6, 12.5e3)
snr0 = band_snr_db(sp.lin, sp.enbw, sp.noise_bin(), 162e6, 2.4e6, 162.3e6, 12.5e3)
print(f"band snr WX1={snr:.1f} dB, empty={snr0:.1f} dB")
