"""Skywave's own Auto gain for 8-bit dongles.

The tuner's built-in AGC is made for wideband TV and often leaves the gain too high, so
strong signals clip the 8-bit converter. Instead, Auto here picks one of the dongle's fixed
gain steps from what the converter actually sees:

  - clipping (more than 1 sample in 1000 at the limit)  -> one step down at once
    (three steps when it's badly clipped), then no step up for 10 s;
  - peaks well below the limit for a while               -> one step up.

So the gain settles just below the point where the strongest signal clips. Each change waits
for the dongle to settle (rtl_tcp over Wi-Fi can take a few hundred ms) before looking again.
"""
from __future__ import annotations

OVERLOAD_SHARE = 1e-3      # same limit as the overload warning
BAD_SHARE = 0.02           # badly clipped: drop three steps at once
UP_PEAK = 0.4              # raise only if peaks stay under 40 % of full scale (about -8 dBFS)
LOW_PEAK = 0.1             # far below: climb faster
SETTLE_S = 0.6
QUIET_S = 2.0              # peaks must stay low this long before a step up
QUIET_FAST_S = 0.5
NO_UP_AFTER_CLIP_S = 10.0
CAP_DB = 42.1              # never above this: the top few steps mostly add noise


class AutoGain:
    def __init__(self, gains, idx):
        self.gains = list(gains)
        self.idx = max(0, min(int(idx), len(self.gains) - 1))
        self._settle_until = 0.0
        self._quiet_since = None
        self._no_up_until = 0.0
        self.clipping_at_floor = False

    def _top(self):
        ok = [k for k, g in enumerate(self.gains) if g <= CAP_DB + 0.05]
        return ok[-1] if ok else 0

    def update(self, now, clip, peak):
        """Feed one frame's clip share and peak (0..1). Returns a new gain index, or None."""
        if now < self._settle_until:
            return None
        if clip > OVERLOAD_SHARE:
            self._quiet_since = None
            self._no_up_until = now + NO_UP_AFTER_CLIP_S
            if self.idx == 0:
                self.clipping_at_floor = True
                return None
            self.idx = max(0, self.idx - (3 if clip > BAD_SHARE else 1))
            self._settle_until = now + SETTLE_S
            return self.idx
        self.clipping_at_floor = False
        if peak < UP_PEAK and self.idx < self._top() and now >= self._no_up_until:
            if self._quiet_since is None:
                self._quiet_since = now
            if now - self._quiet_since >= (QUIET_FAST_S if peak < LOW_PEAK else QUIET_S):
                self.idx += 1
                self._quiet_since = None
                self._settle_until = now + SETTLE_S
                return self.idx
        else:
            self._quiet_since = None
        return None
