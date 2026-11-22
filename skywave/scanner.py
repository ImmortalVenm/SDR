"""Spectrum-parallel scanner.

Instead of stepping one channel at a time like a hardware scanner, every channel that
fits inside the current SDR bandwidth is checked at once from the FFT. The receiver only
moves on to the next window of spectrum when the whole window is quiet. A 2.4 MHz dongle
covers ~96 airband channels per window, so a sweep of 118-137 MHz takes ~8 hops.
"""
from __future__ import annotations

import time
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
        self.lockouts = set()
        self.on_hit_start = None
        self.on_hit_end = None
        self.on_status = None
        self.windows = []
        self.wi = 0
        self.state = "idle"
        self.cur = None
        self.hit = None
        self.sweeps = 0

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
            wins.append(w)
        return wins

    def start(self, channels, fs):
        self.windows = self.plan(channels, fs)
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
        self._next_window()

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
        self.state = "settle"
        self._t_search = time.monotonic()
        first = w.channels[0]
        self.tune_cb(first.freq, first.mode, first.bw, w.center)
        lo = w.channels[0].freq / 1e6
        hi = w.channels[-1].freq / 1e6
        self._status(f"Scanning {lo:.4f}–{hi:.4f} MHz  ·  window {self.wi + 1}/{len(self.windows)}  ·  sweep {self.sweeps}")

    def _start_hit(self, ch, snr):
        self.cur = ch
        self.hit = Hit(start=time.time(), freq=ch.freq, mode=ch.mode, label=ch.label, peak_snr=snr)
        self.tune_cb(ch.freq, ch.mode, ch.bw, None)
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
            if self._frames_ok < self.settle_frames:
                return
            self.state = "search"
            self._t_search = now

        def snr_of(ch):
            return band_snr_db(fr["lin"], fr["enbw"], fr["noise_bin"], fr["center"], fr["fs"], ch.freq, ch.bw * self.passband_ratio)

        if self.held and self.state != "hold":
            return                        # paused while searching: stay put
        if self.state == "search":
            best, best_snr = None, -1e9
            for ch in w.channels:
                if round(ch.freq) in self.lockouts:
                    continue
                if abs(ch.freq - fr["center"]) > fr["fs"] / 2 - ch.bw:
                    continue
                s = snr_of(ch)
                if s >= self.threshold and s > best_snr:
                    best, best_snr = ch, s
            if best is not None:
                self.state = "hold"
                self._t_last = now
                self._start_hit(best, best_snr)
            elif now - self._t_search > self.dwell and not self.held:
                if len(self.windows) > 1:
                    self._next_window()
                else:
                    self._t_search = now
        elif self.state == "hold":
            s = snr_of(self.cur)
            if s >= self.threshold - 3:
                self._t_last = now
                if self.hit:
                    self.hit.peak_snr = max(self.hit.peak_snr, s)
            elif now - self._t_last > self.hang and not self.held:
                self._end_hit()
                if len(self.windows) > 1:
                    self._next_window()
                else:
                    self.state = "search"
                    self._t_search = now
