"""US band plan overlay + automatic mode selection."""
from __future__ import annotations

from dataclasses import dataclass


@dataclass
class Band:
    lo: float
    hi: float
    name: str
    mode: str
    bw: float
    step: float
    color: str


_C = {"bc": "#4fa3ff", "air": "#ffb347", "ham": "#7ddc6f", "marine": "#38d6c7", "wx": "#ff6f91",
      "pers": "#c792ea", "ism": "#9e9e9e", "sat": "#f78c6c", "rail": "#d4b483"}

BANDS = [
    Band(26.965e6, 27.405e6, "CB", "AM", 8e3, 10e3, _C["pers"]),
    Band(28.0e6, 29.7e6, "10 m Ham", "USB", 2.8e3, 100, _C["ham"]),
    Band(50.0e6, 54.0e6, "6 m Ham", "USB", 2.8e3, 100, _C["ham"]),
    Band(88.0e6, 108.0e6, "FM Broadcast", "WFM", 180e3, 200e3, _C["bc"]),
    Band(108.0e6, 118.0e6, "Air Nav (VOR/ILS)", "AM", 8e3, 50e3, _C["air"]),
    Band(118.0e6, 137.0e6, "Airband Voice", "AM", 8e3, 25e3, _C["air"]),
    Band(137.0e6, 138.0e6, "Weather Sats", "NFM", 40e3, 5e3, _C["sat"]),
    Band(144.0e6, 148.0e6, "2 m Ham", "NFM", 12.5e3, 5e3, _C["ham"]),
    Band(144.0e6, 144.3e6, "2 m SSB/CW", "USB", 2.8e3, 100, _C["ham"]),
    Band(151.82e6, 154.60e6, "MURS / Business", "NFM", 11e3, 2.5e3, _C["pers"]),
    Band(156.0e6, 162.025e6, "Marine VHF", "NFM", 12.5e3, 25e3, _C["marine"]),
    Band(160.215e6, 161.565e6, "Railroad", "NFM", 11e3, 7.5e3, _C["rail"]),
    Band(162.4e6, 162.55e6 + 12.5e3, "NOAA Weather", "NFM", 12.5e3, 25e3, _C["wx"]),
    Band(222.0e6, 225.0e6, "1.25 m Ham", "NFM", 12.5e3, 5e3, _C["ham"]),
    Band(420.0e6, 450.0e6, "70 cm Ham", "NFM", 12.5e3, 12.5e3, _C["ham"]),
    Band(433.05e6, 434.79e6, "ISM 433", "NFM", 25e3, 25e3, _C["ism"]),
    Band(462.55e6, 462.725e6 + 6.25e3, "FRS / GMRS", "NFM", 12.5e3, 12.5e3, _C["pers"]),
    Band(467.5625e6, 467.7125e6 + 6.25e3, "FRS", "NFM", 12.5e3, 25e3, _C["pers"]),
    Band(902.0e6, 928.0e6, "33 cm Ham / ISM", "NFM", 12.5e3, 12.5e3, _C["ism"]),
    Band(1089.0e6, 1091.0e6, "ADS-B 1090", "AM", 20e3, 100e3, _C["air"]),
    Band(1240.0e6, 1300.0e6, "23 cm Ham", "NFM", 12.5e3, 25e3, _C["ham"]),
    Band(1574.0e6, 1577.0e6, "GPS L1", "NFM", 20e3, 100e3, _C["sat"]),
]


def band_at(freq):
    """Narrowest band containing freq, or None."""
    hits = [b for b in BANDS if b.lo <= freq <= b.hi]
    if not hits:
        return None
    return min(hits, key=lambda b: b.hi - b.lo)


def bands_in(lo, hi):
    return [b for b in BANDS if b.hi >= lo and b.lo <= hi]


# Range-scan presets: (name, start, stop, step, mode, bw)
SCAN_PRESETS = [
    ("NOAA Weather 162.400–162.550", 162.400e6, 162.550e6, 25e3, "NFM", 12.5e3),
    ("Airband 118–137 MHz (AM)", 118.0e6, 137.0e6, 25e3, "AM", 8e3),
    ("Marine VHF 156–162.025", 156.0e6, 162.025e6, 25e3, "NFM", 12.5e3),
    ("FRS/GMRS 462.550–462.725", 462.550e6, 462.725e6, 12.5e3, "NFM", 12.5e3),
    ("2 m Ham FM 144.4–148", 144.4e6, 148.0e6, 5e3, "NFM", 12.5e3),
    ("70 cm Ham FM 440–450", 440.0e6, 450.0e6, 12.5e3, "NFM", 12.5e3),
    ("Railroad 160.215–161.565", 160.215e6, 161.565e6, 15e3, "NFM", 11e3),
    ("FM Broadcast 88.1–107.9", 88.1e6, 107.9e6, 200e3, "WFM", 180e3),
]
