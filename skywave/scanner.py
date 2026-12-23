"""Spectrum-parallel scanner.

Instead of stepping one channel at a time like a hardware scanner, every channel that
fits inside the current SDR bandwidth is checked at once from the FFT. The receiver only
moves on to the next window of spectrum when the whole window is quiet. A 2.4 MHz dongle
covers ~96 airband channels per window, so a sweep of 118-137 MHz takes ~8 hops.
"""
from __future__ import annotations

import time
from bisect import bisect_left
from dataclasses import dataclass, field

import numpy as np

from .dsp import band_snr_db


@dataclass
class Channel:
    freq: float
    mode: str
    bw: float
    label: str = ""


@dataclass
class Hit:
    start: float
    freq: float
    mode: str
    label: str
    peak_snr: float
    end: float | None = None
    recording: str | None = None

    @property
    def duration(self):
        return (self.end or time.time()) - self.start


@dataclass
class Window:
    center: float
    channels: list = field(default_factory=list)


class Scanner:
    def __init__(self, tune_cb):
        self.tune_cb = tune_cb            # tune_cb(freq, mode, bw, center)
        self.active = False
        self.held = False                 # True while paused (kept under its old name)
        self.threshold = 8.0              # dB SNR
        self.dwell = 0.15                 # s spent looking at a quiet window
        self.hang = 2.0                   # s to wait after a signal drops
        self.settle_frames = 3
        self.passband_ratio = 0.6         # share of channel bw checked for energy
        self.image_reject_db = 15.0       # ignore a channel whose mirror image is this much stronger
        self.settle_s = 0.0               # extra settle time after a hop (set higher for rtl_tcp)
        self.lockouts = set()
        self.on_hit_start = None
        self.on_hit_end = None
        self.on_status = None
        self.windows = []
        self._by_freq = []
        self.wi = 0
        self.state = "idle"
        self.cur = None
        self.hit = None
        self.sweeps = 0
        self._last_idx = -1               # channel index (within the window) of the last stop
        self.overload_hold = 0.5          # s to keep ignoring signals after the last overloaded frame
        self.overload_frames = 0
        self._t_overload = -1e9
        self._t_ovl_msg = -1e9

    # ------------------------------------------------------------------
    @staticmethod
    def range_channels(start, stop, step, mode, bw):
        n = int(np.floor((stop - start) / step + 1e-6)) + 1
        return [Channel(start + i * step, mode, bw) for i in range(max(n, 0))]

    def plan(self, channels, fs):
        chans = sorted(channels, key=lambda c: c.freq)
        usable = fs * 0.80
        wins = []
        i = 0
        while i < len(chans):
            lo = chans[i].freq - chans[i].bw / 2
            w = Window(center=lo + usable / 2)
            while i < len(chans) and chans[i].freq + chans[i].bw / 2 <= lo + usable:
                w.channels.append(chans[i])
                i += 1
            if not w.channels:  # a single channel wider than the window
                w.channels.append(chans[i])
                w.center = chans[i].freq
                i += 1
            # centre the window on its own channels so edges stay away from roll-off
            f0 = w.channels[0].freq
            f1 = w.channels[-1].freq
            w.center = (f0 + f1) / 2
            if len(w.channels) == 1:
                w.center = f0 - fs / 8  # keep a lone channel off the DC bin
            else:
                # the dongle's centre spike sits at w.center: move the centre half-way between two
                # channels so none of them lands on it (or near it)
                near = min(w.channels, key=lambda c: abs(c.freq - w.center))
                half = (w.channels[1].freq - w.channels[0].freq) / 2
                if abs(near.freq - w.center) < half:
                    w.center = near.freq + half * (1 if near.freq <= w.center else -1)
            wins.append(w)
        return wins

    def start(self, channels, fs):
        self.windows = self.plan(channels, fs)
        self._by_freq = [(c.freq, w_i, c_i) for w_i, w in enumerate(self.windows)
                         for c_i, c in enumerate(w.channels)]      # already sorted by frequency
        if not self.windows:
            self._status("Nothing to scan")
            return False
        self.active = True
        self.held = False
        self.wi = -1
        self.sweeps = 0
        self._next_window()
        return True

    def stop(self):
        if self.hit:
            self._end_hit()
        self.active = False
        self.held = False
        self.state = "idle"
        self._status("Stopped")

    @property
    def paused(self):
        return self.active and self.held

    def pause(self):
        """Stay on the current frequency until resume(). An active hit keeps logging."""
        if not self.active or self.held:
            return
        self.held = True
        f = self.cur.freq if (self.state == "hold" and self.cur) else None
        if f is None and self.windows:
            f = self.windows[self.wi].channels[0].freq
        self._status(f"Paused on {f/1e6:.4f} MHz — F5 resumes" if f else "Paused")

    def resume(self):
        if not self.active or not self.held:
            return
        self.held = False
        now = time.monotonic()
        self._t_last = now                # give the current channel a fresh hang time
        self._t_search = now
        if self.state == "hold" and self.cur:
            self._status(f"Signal  {self.cur.freq/1e6:.4f} MHz  {self.cur.label}")
        elif self.windows:
            w = self.windows[self.wi]
            self._status(f"Scanning {w.channels[0].freq/1e6:.4f}–{w.channels[-1].freq/1e6:.4f} MHz  ·  "
                         f"window {self.wi + 1}/{len(self.windows)}  ·  sweep {self.sweeps}")

    def toggle_hold(self):
        if self.held:
            self.resume()
        else:
            self.pause()
        return self.held

    def lockout_current(self):
        if self.cur is not None:
            self.lockouts.add(round(self.cur.freq))
            if self.hit:
                self._end_hit()
            self.held = False
            self.state = "search"
            self._t_search = time.monotonic()
            return self.cur.freq
        return None

    def skip(self):
        if self.hit:
            self._end_hit()
        self.held = False
        if self.state == "hold":
            self._continue_up(time.monotonic())   # next channel up, like a scanner's Skip
        else:
            self._step_to_next_channel()

    def _step_to_next_channel(self):
        """Skip with nothing playing: go to the next channel above the one you're on (wrapping
        to the bottom of the list), then carry on scanning from there."""
        if not self.windows:
            return
        cur = getattr(self, "_tuned_f", None)
        order = [(w_i, c_i, ch) for w_i, w in enumerate(self.windows) for c_i, ch in enumerate(w.channels)
                 if round(ch.freq) not in self.lockouts]
        if not order:
            return
        nxt = next((x for x in order if cur is None or x[2].freq > cur + 1), order[0])
        w_i, c_i, ch = nxt
        self.wi = w_i
        w = self.windows[w_i]
        self._target_center = w.center
        self._last_idx = c_i
        self.state = "search"
        self._t_search = time.monotonic()
        self._tune(ch.freq, ch.mode, ch.bw, w.center)
        self._status(f"Skipped to {ch.freq/1e6:.4f} MHz {ch.label}".rstrip() + "  ·  scanning on from here")

    def _tune(self, f, mode, bw, center):
        self._tuned_f = f
        self.tune_cb(f, mode, bw, center)

    def _continue_up(self, now):
        """After a stop: keep searching the channels above it in this window; the window is
        left after one quiet dwell (or straight away at the top)."""
        w = self.windows[self.wi]
        # with small steps the next channels up are still inside the signal just heard: pass them
        while self.cur is not None and self._last_idx + 1 < len(w.channels) \
                and w.channels[self._last_idx + 1].freq - self.cur.freq < self.cur.bw * 0.9:
            self._last_idx += 1
        if self._last_idx >= len(w.channels) - 1:
            if len(self.windows) > 1:
                self._next_window()
                return
            self._last_idx = -1               # single window: start again from the bottom
            self.sweeps += 1
        self.state = "search"
        self._t_search = now

    def _signal_channel(self, fr, ch):
        """(window index, channel index) of the scan channel nearest the middle of the signal on ch.

        A signal is wider than a small channel step (a 2 m FM signal covers three or more 5 kHz
        channels), so the first channel over the threshold going up is usually one just below the
        real one. Follow the centre of energy to the middle of the signal instead."""
        lin, fs, n = fr["lin"], fr["fs"], len(fr["lin"])
        base, binw = fr["center"] - fs / 2, fs / n
        f = ch.freq
        for _ in range(10):
            a = max(int(np.ceil((f - ch.bw / 2 - base) / binw)), 0)
            b = min(int((f + ch.bw / 2 - base) / binw) + 1, n)
            p = np.clip(lin[a:b] - 2 * fr["noise_bin"], 0, None)
            total = float(p.sum())
            if total <= 0:
                break
            f_new = base + float(np.dot(p, np.arange(a, b))) / total * binw
            if abs(f_new - ch.freq) > ch.bw * 1.5:     # walked off to some other signal
                break
            moved, f = abs(f_new - f), f_new
            if moved < binw / 4:
                break
        i = bisect_left(self._by_freq, (f,))
        near = min(self._by_freq[max(i - 1, 0):i + 1], key=lambda x: abs(x[0] - f))
        return near[1], near[2]

    # ------------------------------------------------------------------
    def _status(self, s):
        if self.on_status:
            self.on_status(s)

    def _next_window(self):
        self.wi = (self.wi + 1) % len(self.windows)
        if self.wi == 0:
            self.sweeps += 1
        w = self.windows[self.wi]
        self._target_center = w.center
        self._frames_ok = 0
        self._last_idx = -1
        self._t_hop = time.monotonic()
        self.state = "settle"
        self._t_search = time.monotonic()
        first = w.channels[0]
        self._tune(first.freq, first.mode, first.bw, w.center)
        lo = w.channels[0].freq / 1e6
        hi = w.channels[-1].freq / 1e6
        self._status(f"Scanning {lo:.4f}–{hi:.4f} MHz  ·  window {self.wi + 1}/{len(self.windows)}  ·  sweep {self.sweeps}")

    def _start_hit(self, ch, snr):
        self.cur = ch
        self.hit = Hit(start=time.time(), freq=ch.freq, mode=ch.mode, label=ch.label, peak_snr=snr)
        self._tune(ch.freq, ch.mode, ch.bw, None)
        if self.on_hit_start:
            self.on_hit_start(self.hit)
        self._status(f"Signal  {ch.freq/1e6:.4f} MHz  {ch.label}  ({snr:.0f} dB)")

    def _end_hit(self):
        h = self.hit
        self.hit = None
        if h:
            h.end = time.time()
            if self.on_hit_end:
                self.on_hit_end(h)

    def on_frame(self, fr):
        if not self.active:
            return
        now = time.monotonic()
        w = self.windows[self.wi]
        if self.state == "settle":
            if abs(fr["center"] - round(self._target_center)) > 1 and abs(fr["center"] - self._target_center) > 1:
                # hardware may clamp; accept if the window is in view anyway
                if not all(abs(c.freq - fr["center"]) < fr["fs"] / 2 for c in w.channels):
                    return
            self._frames_ok += 1
            if self._frames_ok < self.settle_frames or now - self._t_hop < self.settle_s:
                return
            self.state = "search"
            self._t_search = now

        def snr_of(ch):
            return band_snr_db(fr["lin"], fr["enbw"], fr["noise_bin"], fr["center"], fr["fs"], ch.freq, ch.bw * self.passband_ratio)

        if self.held and self.state != "hold":
            return                        # paused while searching: stay put
        if fr.get("overload"):
            self._t_overload = now
        overloaded = now - self._t_overload < self.overload_hold
        if self.state == "search" and overloaded:
            # a very strong signal (often a handheld right next to the antenna) swamps the dongle
            # and phantom signals appear all over the window: don't stop on any of them
            self.overload_frames += 1
            if now - self._t_ovl_msg > 2.0:
                self._t_ovl_msg = now
                self._status("⚠ Overload — the dongle is swamped by a very strong signal. "
                             "Not stopping here; lower the RF gain or move the radio away.")
            if now - self._t_search > self.dwell and not self.held:
                if len(self.windows) > 1:
                    self._next_window()
                else:
                    self._last_idx = -1
                    self._t_search = now
            return
        if self.state == "search":
            # like a hardware scanner: take the next active channel ABOVE the last stop, so each
            # sweep goes up the band in order instead of jumping to the loudest signal
            n = len(w.channels)
            best, best_snr, best_i = None, -1e9, -1
            for i in range(self._last_idx + 1, n):
                ch = w.channels[i]
                if round(ch.freq) in self.lockouts:
                    continue
                if abs(ch.freq - fr["center"]) > fr["fs"] / 2 - ch.bw:
                    continue
                s = snr_of(ch)
                if s < self.threshold:
                    continue
                # an RTL dongle shows a weak mirror of strong signals on the other side of the
                # centre; skip a "signal" whose mirror is much stronger — it's only the image
                mirror = 2 * fr["center"] - ch.freq
                if abs(mirror - fr["center"]) < fr["fs"] / 2 - ch.bw:
                    m = band_snr_db(fr["lin"], fr["enbw"], fr["noise_bin"], fr["center"], fr["fs"],
                                    mirror, ch.bw * self.passband_ratio)
                    if m - s > self.image_reject_db:
                        continue
                w_i, c_i = self._signal_channel(fr, ch)
                if w_i != self.wi or c_i <= self._last_idx:
                    continue                  # the edge of a signal in the next window, or of the last one
                if round(w.channels[c_i].freq) in self.lockouts:
                    continue                  # the edge of a locked-out signal
                best, best_i = w.channels[c_i], c_i
                best_snr = max(s, snr_of(best))
                break
            if best is not None:
                self.state = "hold"
                self._t_last = now
                self._last_idx = best_i
                self._start_hit(best, best_snr)
            elif now - self._t_search > self.dwell and not self.held:
                if len(self.windows) > 1:
                    self._next_window()
                else:
                    if self._last_idx >= 0:
                        self.sweeps += 1
                    self._last_idx = -1           # single window: back to the bottom
                    self._t_search = now
        elif self.state == "hold":
            s = snr_of(self.cur)
            if s >= self.threshold - 3:
                self._t_last = now
                if self.hit:
                    self.hit.peak_snr = max(self.hit.peak_snr, s)
            elif now - self._t_last > self.hang and not self.held:
                self._end_hit()
                self._continue_up(now)
