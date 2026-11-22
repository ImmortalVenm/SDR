"""Audio-domain processing: spectral noise reduction, automatic notch filter, CTCSS detection.

Noise reduction is an STFT (512-point, 50 % overlap, sqrt-Hann) spectral-subtraction/Wiener
gain with a minimum-statistics noise tracker, so it adapts as the band noise changes. The
automatic notch finds bins that stay far above the spectrum's median for a long time
(heterodynes, whistles, carriers) and suppresses them; speech harmonics move too much to
trigger it.
"""
from __future__ import annotations

import numpy as np
from scipy import signal

from .dsp import AUDIO_RATE, FIRDecimator

NR_LEVELS = {  # name: (over-subtraction, gain floor)
    "Off": None,
    "Light": (1.5, 0.25),
    "Medium": (2.5, 0.12),
    "Strong": (4.0, 0.06),
}


class AudioProcessor:
    N = 512
    HOP = 256

    def __init__(self, rate=AUDIO_RATE):
        self.rate = rate
        self.win = np.sqrt(np.hanning(self.N + 1)[:-1]).astype(np.float32)
        self.freqs = np.fft.rfftfreq(self.N, 1 / rate)
        self.nr = None
        self.anf = False
        self.reset()

    def configure(self, nr=None, anf=None):
        if nr is not None:
            self.nr = NR_LEVELS.get(nr)
        if anf is not None:
            self.anf = bool(anf)

    @property
    def active(self):
        return self.nr is not None or self.anf

    def reset(self):
        nb = self.N // 2 + 1
        self.inbuf = np.zeros(self.N - self.HOP, np.float32)
        self.outbuf = np.zeros(self.N, np.float32)
        self.pending = np.zeros(0, np.float32)
        self.P = None
        self.noise = None
        self.G = np.ones(nb, np.float32)
        self.Plong = None
        self.notch = np.ones(nb, np.float32)
        self.tone_cnt = np.zeros(nb, np.int32)
        self.frames = 0

    def __call__(self, x):
        """Mono float32 in, mono float32 out (same length, one hop of latency)."""
        if not self.active or len(x) == 0:
            return x
        data = np.concatenate((self.inbuf, x.astype(np.float32)))
        nfr = (len(data) - (self.N - self.HOP)) // self.HOP
        out = []
        for k in range(nfr):
            seg = data[k * self.HOP:k * self.HOP + self.N]
            X = np.fft.rfft(seg * self.win)
            X = X * self._gain(X.real ** 2 + X.imag ** 2)
            y = np.fft.irfft(X).astype(np.float32) * self.win
            self.outbuf += y
            out.append(self.outbuf[:self.HOP].copy())
            self.outbuf = np.concatenate((self.outbuf[self.HOP:], np.zeros(self.HOP, np.float32)))
        self.inbuf = data[nfr * self.HOP:]
        res = np.concatenate(out) if out else np.zeros(0, np.float32)
        # keep the output length equal to the input length (pad/trim via a small FIFO)
        self.pending = np.concatenate((self.pending, res))
        if len(self.pending) >= len(x):
            r, self.pending = self.pending[:len(x)], self.pending[len(x):]
            return r
        r = np.concatenate((np.zeros(len(x) - len(self.pending), np.float32), self.pending))
        self.pending = np.zeros(0, np.float32)
        return r

    def _gain(self, P):
        self.frames += 1
        if self.P is None:
            self.P = P.copy()
            self.noise = P.copy() + 1e-12
            self.Plong = P.copy()
        self.P = 0.7 * self.P + 0.3 * P
        g = np.ones_like(self.G)
        if self.nr is not None:
            # minimum statistics: follow drops immediately, rise slowly (~+1.5 dB/s)
            self.noise = np.where(self.P < self.noise, self.P, self.noise * 1.004) + 1e-15
            beta, floor = self.nr
            wiener = np.maximum(1.0 - beta * self.noise / (self.P + 1e-15), floor)
            self.G = 0.55 * self.G + 0.45 * wiener.astype(np.float32)
            g = self.G
        if self.anf:
            self.Plong = 0.993 * self.Plong + 0.007 * P
            band = (self.freqs > 150) & (self.freqs < 5000)
            # a steady tone is narrow: it towers over the bins a few steps away on both sides,
            # whereas moving speech harmonics smear across neighbours in the long-term average
            pl = self.Plong
            nb = np.zeros_like(pl)
            for d in (3, 4, 5, 6):
                nb += np.roll(pl, d) + np.roll(pl, -d)
            nb /= 8
            ps = self.P
            nbs = np.zeros_like(ps)
            for d in (3, 4, 5, 6):
                nbs += np.roll(ps, d) + np.roll(ps, -d)
            nbs /= 8
            now = band & (pl > 25 * nb) & (pl > 10 * np.median(pl[band])) & (ps > 10 * nbs)
            # must be continuously present for ~0.6 s before it is notched
            self.tone_cnt = np.where(now, self.tone_cnt + 1, 0)
            tone = self.tone_cnt > 110
            tone = tone | np.roll(tone, 1) | np.roll(tone, -1)
            target = np.where(tone, 0.03, 1.0).astype(np.float32)
            self.notch = 0.8 * self.notch + 0.2 * target
            g = g * self.notch
        return g


# ---------------------------------------------------------------------------- CTCSS
CTCSS_TONES = [67.0, 69.3, 71.9, 74.4, 77.0, 79.7, 82.5, 85.4, 88.5, 91.5, 94.8, 97.4, 100.0, 103.5,
               107.2, 110.9, 114.8, 118.8, 123.0, 127.3, 131.8, 136.5, 141.3, 146.2, 151.4, 156.7,
               159.8, 162.2, 165.5, 167.9, 171.3, 173.8, 177.3, 179.9, 183.5, 186.2, 189.9, 192.8,
               196.6, 199.5, 203.5, 206.5, 210.7, 218.1, 225.7, 229.1, 233.6, 241.8, 250.3, 254.1]


class CtcssDetector:
    """Finds the sub-audible tone on NFM audio. Decimates to 1 kHz and runs a zero-padded
    FFT over the last 1.5 s, then snaps to the nearest standard tone."""

    def __init__(self, rate=AUDIO_RATE):
        self.dec = FIRDecimator(signal.firwin(301, 300, fs=rate).astype(np.float32), rate // 1000)
        self.rate = 1000
        self.buf = np.zeros(0, np.float32)
        self.span = 1500
        self.nfft = 16384
        self.win = np.hanning(self.span).astype(np.float32)
        self.freqs = np.fft.rfftfreq(self.nfft, 1 / self.rate)
        self.band = (self.freqs > 60) & (self.freqs < 260)
        self.tone = None
        self._cand = None
        self._count = 0
        self._since = 0

    def reset(self):
        self.buf = np.zeros(0, np.float32)
        self.tone = None
        self._cand = None
        self._count = 0

    def __call__(self, audio48):
        y = self.dec(audio48.astype(np.float32))
        self.buf = np.concatenate((self.buf, y))[-self.span:]
        self._since += len(y)
        if len(self.buf) < self.span or self._since < 250:
            return self.tone
        self._since = 0
        S = np.abs(np.fft.rfft(self.buf * self.win, self.nfft))
        sb = S[self.band]
        fb = self.freqs[self.band]
        i = int(np.argmax(sb))
        peak = sb[i]
        ref = np.median(sb) + 1e-12
        cand = None
        # a real CTCSS tone is a steady, very narrow line; voice pitch wanders and smears out
        df = self.freqs[1]
        core = int(round(0.6 / df))
        wide = int(round(6.0 / df))
        lo, hi = max(i - wide, 0), min(i + wide + 1, len(sb))
        e_core = float(np.sum(sb[max(i - core, 0):i + core + 1] ** 2))
        e_wide = float(np.sum(sb[lo:hi] ** 2)) + 1e-20
        if peak > 15 * ref and e_core / e_wide > 0.55:
            f = fb[i]
            near = min(CTCSS_TONES, key=lambda t: abs(t - f))
            if abs(near - f) < 0.5:
                cand = near
        if cand == self._cand:
            self._count += 1
        else:
            self._cand, self._count = cand, 1
        if self._count >= 3 or (cand is None and self._count >= 4):
            self.tone = cand
        return self.tone
