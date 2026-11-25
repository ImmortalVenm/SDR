"""Persistent settings + bookmarks (JSON in ~/.skywave)."""
from __future__ import annotations

import json
import os
import shutil
import sys
from dataclasses import asdict, dataclass


def _data_dir():
    """Per-user settings folder: %APPDATA%\\Skywave on Windows, ~/.config/skywave on Linux,
    ~/Library/Application Support/Skywave on macOS. Override with SKYWAVE_HOME."""
    if os.environ.get("SKYWAVE_HOME"):
        return os.environ["SKYWAVE_HOME"]
    if sys.platform == "win32":
        base = os.environ.get("APPDATA") or os.path.join(os.path.expanduser("~"), "AppData", "Roaming")
        return os.path.join(base, "Skywave")
    if sys.platform == "darwin":
        return os.path.join(os.path.expanduser("~"), "Library", "Application Support", "Skywave")
    base = os.environ.get("XDG_CONFIG_HOME") or os.path.join(os.path.expanduser("~"), ".config")
    return os.path.join(base, "skywave")


HOME = _data_dir()
_LEGACY = os.path.join(os.path.expanduser("~"), ".skywave")
if not os.path.exists(HOME) and os.path.isdir(_LEGACY):  # migrate settings from v0.1/v0.2
    try:
        shutil.copytree(_LEGACY, HOME)
    except OSError:
        HOME = _LEGACY
SETTINGS_PATH = os.path.join(HOME, "settings.json")
BOOKMARKS_PATH = os.path.join(HOME, "bookmarks.json")
DEFAULT_REC_DIR = os.path.join(os.path.expanduser("~"), "Skywave Recordings")


@dataclass
class Bookmark:
    name: str
    freq: float
    mode: str
    bw: float
    group: str = "General"
    notes: str = ""
    squelch: int | None = None     # dB; None = leave the squelch as it is
    tone: float | None = None      # CTCSS Hz; 0.0 = tone squelch off; None = leave as it is


def _bm(group, mode, bw, items):
    return [Bookmark(n, f, mode, bw, group) for n, f in items]


def default_bookmarks():
    wx = [("NOAA WX1", 162.550e6), ("NOAA WX2", 162.400e6), ("NOAA WX3", 162.475e6),
          ("NOAA WX4", 162.425e6), ("NOAA WX5", 162.450e6), ("NOAA WX6", 162.500e6),
          ("NOAA WX7", 162.525e6)]
    frs = [(f"FRS {i}", 462.5625e6 + (i - 1) * 25e3) for i in range(1, 8)]
    frs += [(f"FRS {i}", 467.5625e6 + (i - 8) * 25e3) for i in range(8, 15)]
    frs += [(f"FRS/GMRS {i}", 462.550e6 + (i - 15) * 25e3) for i in range(15, 23)]
    murs = [("MURS 1", 151.820e6), ("MURS 2", 151.880e6), ("MURS 3", 151.940e6),
            ("MURS 4", 154.570e6), ("MURS 5", 154.600e6)]
    bms = []
    bms += _bm("Weather", "NFM", 12.5e3, wx)
    bms += _bm("Aviation", "AM", 8e3, [("Aviation Emergency (Guard)", 121.500e6)])
    bms += _bm("Marine", "NFM", 12.5e3, [("Marine Ch 16 Distress/Calling", 156.800e6),
                                         ("Marine Ch 9 Boater Calling", 156.450e6),
                                         ("Marine Ch 13 Bridge-to-Bridge", 156.650e6),
                                         ("Marine Ch 22A Coast Guard", 157.100e6)])
    bms += _bm("Ham", "NFM", 12.5e3, [("2 m National Simplex Calling", 146.520e6),
                                      ("APRS (US)", 144.390e6),
                                      ("ISS Voice Downlink", 145.800e6),
                                      ("1.25 m Calling", 223.500e6),
                                      ("70 cm National Simplex Calling", 446.000e6)])
    bms += _bm("FRS/GMRS", "NFM", 12.5e3, frs)
    bms += _bm("MURS", "NFM", 11e3, murs)
    return bms


def _load_json(path, default):
    try:
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return default


def _save_json(path, obj):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(obj, f, indent=2)
    os.replace(tmp, path)


def load_bookmarks(path=BOOKMARKS_PATH):
    data = _load_json(path, None)
    if data is None:
        return default_bookmarks()
    out = []
    for d in data:
        try:
            out.append(Bookmark(**{k: d[k] for k in ("name", "freq", "mode", "bw") },
                                group=d.get("group", "General"), notes=d.get("notes", ""),
                                squelch=d.get("squelch"), tone=d.get("tone")))
        except Exception:
            continue
    return out


def save_bookmarks(bms, path=BOOKMARKS_PATH):
    _save_json(path, [asdict(b) for b in bms])


DEFAULT_SETTINGS = {
    "source": "Simulator",
    "device_index": 0,
    "tcp_host": "127.0.0.1",
    "tcp_port": 1234,
    "iq_file": "",
    "sample_rate": 2_400_000,
    "gain": None,
    "ppm": 0,
    "vfo": 99_100_000,
    "mode": "WFM",
    "bw": {},
    "step": {},
    "volume": 60,
    "squelch": 0,
    "fft_size": 4096,
    "fft_avg": 0.6,
    "db_min": -110,
    "db_max": -20,
    "wf_auto": True,
    "colormap": "inferno",
    "show_bands": True,
    "show_bookmarks": True,
    "peak_hold": False,
    "auto_mode": True,
    "stereo": True,
    "deemph": 75,
    "tone_filter": True,
    "rec_dir": DEFAULT_REC_DIR,
    "rec_gate": True,
    "scan_threshold": 8.0,
    "scan_dwell_ms": 150,
    "scan_hang_s": 2.0,
    "scan_autorec": False,
    "geometry": None,
}


def load_settings():
    s = dict(DEFAULT_SETTINGS)
    s.update(_load_json(SETTINGS_PATH, {}))
    return s


def save_settings(s):
    _save_json(SETTINGS_PATH, s)
