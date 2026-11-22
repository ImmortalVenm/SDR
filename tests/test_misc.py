import sys, datetime as dt; sys.path.insert(0, '.')
from skywave.importers import import_any
from skywave.widgets import parse_freq
from skywave.scheduler import ScheduleEntry
for f in ("frequencies.xml", "bookmarks.csv", "frequency_manager_config.json"):
    bms = import_any("tests/data/" + f, parse_freq)
    print(f, [(b.name, b.freq, b.mode, b.bw, b.group) for b in bms])
e = ScheduleEntry("WX", "2026-11-11 09:00", 10, 162.55e6, "NFM", 12500, repeat="Daily")
for t in ("2026-11-11 08:59", "2026-11-11 09:05", "2026-11-11 09:10", "2026-11-12 09:01"):
    now = dt.datetime.strptime(t, "%Y-%m-%d %H:%M")
    print(t, "due", e.due(now), "next", e.next_run(now))
e.last_run = "2026-11-11 09:00"
print("after run, 09:05 due:", e.due(dt.datetime(2026, 11, 11, 9, 5)), "next:", e.next_run(dt.datetime(2026, 11, 11, 9, 5)))
w = ScheduleEntry("wkday", "2026-11-14 07:00", 5, 1e8, "WFM", 180e3, repeat="Weekdays")  # Sat
print("weekday entry next from Sat:", w.next_run(dt.datetime(2026, 11, 14, 6, 0)))

assert len(import_any("tests/data/frequencies.xml", parse_freq)) == 2
assert len(import_any("tests/data/bookmarks.csv", parse_freq)) == 2
assert len(import_any("tests/data/frequency_manager_config.json", parse_freq)) == 2
