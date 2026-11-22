import sys, time, numpy as np; sys.path.insert(0,'.')
from skywave.dsp import Spectrum
from skywave.sources import SimulatorSource
from skywave.scanner import Scanner
import skywave.scanner as sc

sim = SimulatorSource(); sp = Spectrum()
state = {'vfo':0}
def tune(f, mode, bw, center):
    state['vfo']=f
    if center is not None and int(round(center)) != sim.center_freq:
        sim.center_freq = int(round(center)); sp.reset()
hits=[]
s = Scanner(tune); s.on_hit_start=lambda h: hits.append(h); s.dwell=0.15; s.hang=0.5
# fake clock: advance monotonic per block
clock=[0.0]; sc.time.monotonic=lambda: clock[0]
chans = Scanner.range_channels(118e6, 137e6, 25e3, 'AM', 8e3)
s.start(chans, 2.4e6)
print("windows:", len(s.windows), "channels:", len(chans))
for i in range(30*40):  # 40 simulated seconds
    sim.t = clock[0]
    iq = sim._generate(sim.block_size()); clock[0] += sim.block_size()/2.4e6
    lin = sp(iq)
    s.on_frame(dict(lin=lin, enbw=sp.enbw, noise_bin=sp.noise_bin(), center=sim.center_freq, fs=2.4e6))
print("sweeps:", s.sweeps)
print(sorted(set(round(h.freq/1e3,3) for h in hits)), "kHz hits; n=",len(hits))

assert 121500.0 in set(round(h.freq/1e3,3) for h in hits)
