"""Recording scheduler: tune + record at set times (once, daily, or weekdays)."""
from __future__ import annotations

import datetime as dt
from dataclasses import asdict, dataclass

REPEATS = ["Once", "Daily", "Weekdays", "Weekends"]


@dataclass
class ScheduleEntry:
    name: str
    start: str                 # "YYYY-MM-DD HH:MM" local time
    minutes: float
    freq: float
    mode: str
    bw: float
    audio: bool = True
    iq: bool = False
    repeat: str = "Once"
    enabled: bool = True
    last_run: str = ""         # ISO date of the last run (prevents double runs)

    @property
    def start_dt(self):
        return dt.datetime.strptime(self.start, "%Y-%m-%d %H:%M")

    def occurrence(self, now: dt.datetime):
        """The start time of the occurrence relevant to `now` (today's for repeating entries)."""
        s = self.start_dt
        if self.repeat == "Once":
            return s
        occ = now.replace(hour=s.hour, minute=s.minute, second=0, microsecond=0)
        if occ.date() < s.date():
            return s
        return occ

    def _day_ok(self, d: dt.datetime):
        wd = d.weekday()
        return (self.repeat in ("Once", "Daily") or (self.repeat == "Weekdays" and wd < 5)
                or (self.repeat == "Weekends" and wd >= 5))

    def due(self, now: dt.datetime):
        """True if a recording should be running now and hasn't been started for this occurrence."""
        if not self.enabled:
            return False
        occ = self.occurrence(now)
        if not self._day_ok(occ):
            return False
        end = occ + dt.timedelta(minutes=self.minutes)
        if not (occ <= now < end):
            return False
        return self.last_run != occ.strftime("%Y-%m-%d %H:%M")

    def next_run(self, now: dt.datetime):
        if not self.enabled:
            return None
        if self.repeat == "Once":
            occ = self.start_dt
            return occ if occ + dt.timedelta(minutes=self.minutes) > now else None
        occ = self.occurrence(now)
        for _ in range(8):
            if occ + dt.timedelta(minutes=self.minutes) > now and self._day_ok(occ) \
                    and self.last_run != occ.strftime("%Y-%m-%d %H:%M"):
                return occ
            occ += dt.timedelta(days=1)
        return None

    def to_dict(self):
        return asdict(self)

    @classmethod
    def from_dict(cls, d):
        return cls(**{k: d[k] for k in cls.__dataclass_fields__ if k in d})
