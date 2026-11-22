import sys, numpy as np; sys.path.insert(0,'.')
from skywave.rds import crc10, pi_to_callsign, callsign_to_pi, OFFSETS
from skywave.dsp import Receiver
from skywave.sources import SimulatorSource
assert pi_to_callsign(callsign_to_pi("KSKY")) == "KSKY" and pi_to_callsign(callsign_to_pi("WABC")) == "WABC"
sim = SimulatorSource(); sim.center_freq = 99_000_000
rx = Receiver(); rx.configure(mode="WFM"); rx.offset = 100_000
for i in range(30*6):
    iq = sim._generate(sim.block_size()); rx.process(iq - iq.mean())
    if i % 30 == 29: print(f"t={(i+1)/30:.0f}s", rx.rds_info())

assert rx.rds_info()["ps"] == "SKYWAVE" and rx.rds_info()["call"] == "KSKY"
