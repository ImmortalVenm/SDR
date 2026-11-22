"""Import frequency lists from other SDR programs: SDR# (frequencies.xml), Gqrx (bookmarks.csv),
SDR++ (frequency_manager_config.json) and generic CSV."""
from __future__ import annotations

import csv
import json
import xml.etree.ElementTree as ET

from .dsp import MODE_DEFAULTS, MODES
from .store import Bookmark

SDRSHARP_MODES = {"NFM": "NFM", "WFM": "WFM", "AM": "AM", "DSB": "AM", "LSB": "LSB", "USB": "USB",
                  "CW": "CW", "RAW": "NFM"}
GQRX_MODES = {"narrow fm": "NFM", "wfm (mono)": "WFM", "wfm (stereo)": "WFM", "wfm (oirt)": "WFM",
              "am": "AM", "am-sync": "AM", "lsb": "LSB", "usb": "USB", "cw-l": "CW", "cw-u": "CW",
              "raw i/q": "NFM", "demod off": "NFM"}
SDRPP_MODES = {0: "NFM", 1: "WFM", 2: "AM", 3: "AM", 4: "USB", 5: "CW", 6: "LSB", 7: "NFM"}


def _clamp_bw(mode, bw):
    lo, hi = MODE_DEFAULTS[mode]["limits"]
    try:
        bw = float(bw)
    except (TypeError, ValueError):
        return MODE_DEFAULTS[mode]["bw"]
    if bw <= 0:
        return MODE_DEFAULTS[mode]["bw"]
    return min(max(bw, lo), hi)


def import_sdrsharp(path):
    root = ET.parse(path).getroot()
    out = []
    for e in root.iter("MemoryEntry"):
        get = lambda tag, d="": (e.findtext(tag) or d).strip()
        try:
            f = float(get("Frequency")) + float(get("Shift", "0") or 0)
        except ValueError:
            continue
        mode = SDRSHARP_MODES.get(get("DetectorType", "NFM").upper(), "NFM")
        out.append(Bookmark(get("Name") or f"{f/1e6:.4f}", f, mode, _clamp_bw(mode, get("FilterBandwidth")),
                            get("GroupName") or "SDR#"))
    return out


def import_gqrx(path):
    out = []
    with open(path, encoding="utf-8", errors="replace") as fh:
        for line in fh:
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            parts = [p.strip() for p in line.split(";")]
            if len(parts) < 4:
                continue   # tag definition lines have two fields
            try:
                f = float(parts[0])
            except ValueError:
                continue
            mode = GQRX_MODES.get(parts[2].lower(), "NFM")
            tag = parts[4].split(",")[0].strip() if len(parts) > 4 and parts[4] else "Gqrx"
            out.append(Bookmark(parts[1] or f"{f/1e6:.4f}", f, mode, _clamp_bw(mode, parts[3]),
                                "Gqrx" if tag in ("", "Untagged") else tag))
    return out


def import_sdrpp(path):
    with open(path, encoding="utf-8") as fh:
        data = json.load(fh)
    out = []
    for lname, lst in data.get("lists", {}).items():
        for name, b in lst.get("bookmarks", {}).items():
            mode = SDRPP_MODES.get(int(b.get("mode", 0)), "NFM")
            f = float(b.get("frequency", 0))
            out.append(Bookmark(name, f, mode, _clamp_bw(mode, b.get("bandwidth")), lname))
    return out


def import_csv(path, parse_freq):
    out = []
    with open(path, newline="", encoding="utf-8") as fh:
        for row in csv.DictReader(fh):
            r = {(k or "").lower().strip(): v for k, v in row.items()}
            fr = parse_freq(r.get("frequency") or r.get("freq") or r.get("mhz") or "")
            mode = (r.get("mode") or "NFM").upper()
            mode = mode if mode in MODES else "NFM"
            bw = float(r.get("bandwidth") or r.get("bw") or MODE_DEFAULTS[mode]["bw"])
            if bw < 300:  # assume kHz
                bw *= 1e3
            out.append(Bookmark(r.get("name") or r.get("label") or f"{fr/1e6:.4f}", fr, mode,
                                _clamp_bw(mode, bw), r.get("group") or "Imported", r.get("notes") or ""))
    return out


def import_any(path, parse_freq):
    """Pick an importer from the file's name/contents."""
    low = path.lower()
    if low.endswith(".xml"):
        return import_sdrsharp(path)
    if low.endswith(".json"):
        with open(path, encoding="utf-8") as fh:
            head = fh.read(4096)
        if '"lists"' in head:
            return import_sdrpp(path)
        from .store import load_bookmarks
        return load_bookmarks(path)
    with open(path, encoding="utf-8", errors="replace") as fh:
        head = fh.read(4096)
    if ";" in head and ("# Frequency" in head or "# Tag name" in head):
        return import_gqrx(path)
    return import_csv(path, parse_freq)
