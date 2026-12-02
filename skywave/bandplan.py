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
    # --- HF (needs a dongle with direct sampling, e.g. RTL-SDR Blog V3, and an HF antenna) ---
    # US amateur band edges; ITU shortwave broadcast bands. Ham voice: LSB below 10 MHz, USB above.
    Band(0.530e6, 1.700e6, "AM Broadcast", "AM", 9e3, 10e3, _C["bc"]),
    Band(1.800e6, 2.000e6, "160 m Ham", "LSB", 2.8e3, 100, _C["ham"]),
    Band(3.500e6, 4.000e6, "80 m Ham", "LSB", 2.8e3, 100, _C["ham"]),
    Band(5.900e6, 6.200e6, "49 m Shortwave", "AM", 9e3, 5e3, _C["bc"]),
    Band(7.000e6, 7.300e6, "40 m Ham", "LSB", 2.8e3, 100, _C["ham"]),
    Band(7.300e6, 7.450e6, "41 m Shortwave", "AM", 9e3, 5e3, _C["bc"]),
    Band(9.400e6, 9.900e6, "31 m Shortwave", "AM", 9e3, 5e3, _C["bc"]),
    Band(9.995e6, 10.005e6, "WWV 10 MHz", "AM", 9e3, 5e3, _C["bc"]),
    Band(10.100e6, 10.150e6, "30 m Ham", "USB", 2.8e3, 100, _C["ham"]),
    Band(11.600e6, 12.100e6, "25 m Shortwave", "AM", 9e3, 5e3, _C["bc"]),
    Band(13.570e6, 13.870e6, "22 m Shortwave", "AM", 9e3, 5e3, _C["bc"]),
    Band(14.000e6, 14.350e6, "20 m Ham", "USB", 2.8e3, 100, _C["ham"]),
    Band(15.100e6, 15.800e6, "19 m Shortwave", "AM", 9e3, 5e3, _C["bc"]),
    Band(18.068e6, 18.168e6, "17 m Ham", "USB", 2.8e3, 100, _C["ham"]),
    Band(21.000e6, 21.450e6, "15 m Ham", "USB", 2.8e3, 100, _C["ham"]),
    Band(24.890e6, 24.990e6, "12 m Ham", "USB", 2.8e3, 100, _C["ham"]),
    # --- VHF / UHF ---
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
    ("CB 26.965–27.405 (AM)", 26.965e6, 27.405e6, 10e3, "AM", 8e3),
    ("AM Broadcast 530–1700 kHz (HF)", 0.53e6, 1.70e6, 10e3, "AM", 9e3),
    ("Shortwave 31 m 9.4–9.9 (HF)", 9.4e6, 9.9e6, 5e3, "AM", 9e3),
]


# Band selector: (name, lo, hi, default frequency, mode, bandwidth, step).
# Each band remembers the last frequency/mode/bandwidth/step you used in it.
BAND_SELECT = [
    ("AM Broadcast", 0.530e6, 1.700e6, 1.000e6, "AM", 9e3, 10e3),
    ("80 m Ham", 3.500e6, 4.000e6, 3.850e6, "LSB", 2.8e3, 100),
    ("49 m Shortwave", 5.900e6, 6.200e6, 6.000e6, "AM", 9e3, 5e3),
    ("40 m Ham", 7.000e6, 7.300e6, 7.200e6, "LSB", 2.8e3, 100),
    ("31 m Shortwave", 9.400e6, 9.900e6, 9.600e6, "AM", 9e3, 5e3),
    ("WWV 10 MHz", 9.995e6, 10.005e6, 10.000e6, "AM", 9e3, 5e3),
    ("25 m Shortwave", 11.600e6, 12.100e6, 11.800e6, "AM", 9e3, 5e3),
    ("20 m Ham", 14.000e6, 14.350e6, 14.200e6, "USB", 2.8e3, 100),
    ("CB", 26.965e6, 27.405e6, 27.185e6, "AM", 8e3, 10e3),
    ("10 m Ham", 28.000e6, 29.700e6, 28.400e6, "USB", 2.8e3, 100),
    ("FM Broadcast", 88.0e6, 108.0e6, 98.1e6, "WFM", 180e3, 200e3),
    ("Airband", 118.0e6, 137.0e6, 121.5e6, "AM", 8e3, 25e3),
    ("2 m Ham", 144.0e6, 148.0e6, 146.52e6, "NFM", 12.5e3, 5e3),
    ("Marine VHF", 156.0e6, 162.025e6, 156.8e6, "NFM", 12.5e3, 25e3),
    ("NOAA Weather", 162.4e6, 162.55e6, 162.4e6, "NFM", 12.5e3, 25e3),
    ("70 cm Ham", 420.0e6, 450.0e6, 446.0e6, "NFM", 12.5e3, 12.5e3),
    ("FRS / GMRS", 462.5625e6, 467.7125e6, 462.5625e6, "NFM", 12.5e3, 12.5e3),
]
HF_BAND_NAMES = {b[0] for b in BAND_SELECT if b[2] <= 24e6}


def select_band_at(freq):
    """The Band-selector entry containing freq (narrowest), or None."""
    hits = [b for b in BAND_SELECT if b[1] <= freq <= b[2]]
    return min(hits, key=lambda b: b[2] - b[1]) if hits else None
