"""APRS station database: latest state per station/object, movement tracks, persistence."""
from __future__ import annotations

import json
import os
import re
import time
from dataclasses import asdict, dataclass, field

from .aprs import distance_bearing, parse_aprs

TRACK_MAX = 500           # points kept per station
TRACK_MIN_MOVE_MI = 0.02  # ignore GPS jitter below ~30 m
KEEP_DAYS = 7


@dataclass
class Station:
    key: str                       # callsign, or object/item name
    src: str                       # who sent it
    lat: float
    lon: float
    first: float
    last: float
    symbol: str = "//"
    symbol_name: str = ""
    category: str = "other"
    comment: str = ""
    path: str = ""
    count: int = 0
    course: float | None = None
    speed_mph: float | None = None
    alt_ft: float | None = None
    weather: dict | None = None
    device: str | None = None
    is_object: bool = False
    last_tnc2: str = ""
    freq: float = 0.0
    track: list = field(default_factory=list)   # [[t, lat, lon], ...]

    def moving(self):
        return len(self.track) > 1 or (self.speed_mph or 0) > 2


class StationDB:
    def __init__(self, path=None):
        self.path = path
        self.stations: dict[str, Station] = {}
        self.home = None   # (lat, lon)

    # ------------------------------------------------------------------ updates
    def update(self, pkt):
        """Add a decoded packet. Returns the Station it updated, or None if it had no position."""
        if pkt.get("lat") is None or pkt.get("lon") is None:
            # still count non-position traffic for known stations
            st = self.stations.get(pkt.get("src", ""))
            if st:
                st.last = pkt.get("time", time.time())
                st.count += 1
                if pkt.get("type") == "Status" and pkt.get("comment"):
                    st.comment = pkt["comment"]
            return None
        if pkt.get("killed") and pkt.get("name"):
            self.stations.pop(pkt["name"], None)
            return None
        t = pkt.get("time", time.time())
        key = pkt.get("name") or pkt["src"]
        st = self.stations.get(key)
        if st is None:
            st = Station(key=key, src=pkt["src"], lat=pkt["lat"], lon=pkt["lon"], first=t, last=t,
                         is_object=bool(pkt.get("name")))
            st.track.append([t, pkt["lat"], pkt["lon"]])
            self.stations[key] = st
        else:
            d, _ = distance_bearing(st.lat, st.lon, pkt["lat"], pkt["lon"])
            if d >= TRACK_MIN_MOVE_MI:
                st.track.append([t, pkt["lat"], pkt["lon"]])
                del st.track[:-TRACK_MAX]
            st.lat, st.lon = pkt["lat"], pkt["lon"]
        st.last = t
        st.src = pkt["src"]
        st.count += 1
        for k in ("symbol", "symbol_name", "category", "course", "speed_mph", "alt_ft", "weather", "device"):
            v = pkt.get(k)
            if v not in (None, ""):
                setattr(st, k, v)
        if pkt.get("comment"):
            st.comment = pkt["comment"]
        st.path = ",".join(pkt.get("path", []))
        st.last_tnc2 = pkt.get("tnc2", "")
        st.freq = pkt.get("freq", st.freq)
        return st

    # ------------------------------------------------------------------ queries
    def visible(self, max_age_s=None, now=None):
        now = now or time.time()
        return [s for s in self.stations.values() if max_age_s is None or now - s.last <= max_age_s]

    def dist_brg(self, st):
        if not self.home:
            return None, None
        return distance_bearing(self.home[0], self.home[1], st.lat, st.lon)

    def prune(self, days=KEEP_DAYS):
        cut = time.time() - days * 86400
        for k in [k for k, s in self.stations.items() if s.last < cut]:
            del self.stations[k]

    def clear(self):
        self.stations.clear()

    # ------------------------------------------------------------------ persistence
    def save(self, path=None):
        path = path or self.path
        if not path:
            return
        os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
        tmp = path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump({"version": 1, "stations": [asdict(s) for s in self.stations.values()]}, fh)
        os.replace(tmp, path)

    def load(self, path=None):
        path = path or self.path
        try:
            with open(path, encoding="utf-8") as fh:
                data = json.load(fh)
        except (OSError, ValueError):
            return 0
        n = 0
        for d in data.get("stations", []):
            try:
                st = Station(**{k: d[k] for k in Station.__dataclass_fields__ if k in d})
                self.stations[st.key] = st
                n += 1
            except TypeError:
                continue
        self.prune()
        return n

    def import_log(self, path, since_s=86400):
        """Rebuild stations from packets.log ('YYYY-MM-DD HH:MM:SS SRC>DEST,PATH:info')."""
        n = 0
        cut = time.time() - since_s
        try:
            fh = open(path, encoding="utf-8", errors="replace")
        except OSError:
            return 0
        with fh:
            for line in fh:
                m = re.match(r"(\d{4}-\d\d-\d\d \d\d:\d\d:\d\d) ([^>]+)>([^,:]+)((?:,[^,:]+)*):(.*)", line.rstrip("\n"))
                if not m:
                    continue
                t = time.mktime(time.strptime(m.group(1), "%Y-%m-%d %H:%M:%S"))
                if t < cut:
                    continue
                info = m.group(5)
                pkt = dict(src=m.group(2), dest=m.group(3), path=[p for p in m.group(4).split(",") if p],
                           info=info, time=t, tnc2=line[20:].rstrip("\n"))
                pkt.update(parse_aprs(info, m.group(3)))
                if self.update(pkt):
                    n += 1
        return n
