"""DSP building blocks for Skywave SDR.

Signal chain (per block of raw IQ):

    raw IQ (fs_in) -> mixer (VFO offset) -> FIR decimate to 240 kHz IF
       WFM : FM discriminator -> MPX -> [stereo decode] -> 15 kHz LPF /5 -> de-emphasis -> 48 kHz
       else: FIR decimate /5 to 48 kHz -> mode channel filter -> demod -> AGC / audio filters

Everything is stateful across blocks so there are no seams between buffers.
"""
from __future__ import annotations

import numpy as np
from scipy import signal

AUDIO_RATE = 48_000
IF_RATE = 240_000

# Supported input sample rates: must be an integer multiple of IF_RATE.
SAMPLE_RATES = [960_000, 1_200_000, 1_440_000, 1_920_000, 2_400_000, 2_880_000]

MODES = ["WFM", "NFM", "AM", "USB", "LSB", "CW"]

# default bandwidth, (min, max) bandwidth, default tuning step
MODE_DEFAULTS = {
    "WFM": dict(bw=180_000, limits=(50_000, 220_000), step=100_000),
    "NFM": dict(bw=12_500, limits=(3_000, 40_000), step=12_500),
    "AM": dict(bw=8_000, limits=(2_000, 20_000), step=25_000),
    "USB": dict(bw=2_800, limits=(1_000, 4_500), step=100),
    "LSB": dict(bw=2_800, limits=(1_000, 4_500), step=100),
    "CW": dict(bw=500, limits=(100, 2_000), step=50),
}

CW_PITCH = 700.0  # Hz, BFO offset for CW


def kaiser_lowpass(fs, cutoff, transition, atten_db=60.0, max_taps=2047):
    """Linear-phase Kaiser-window lowpass. cutoff is the -6 dB point."""
    transition = max(float(transition), 1.0)
    numtaps, beta = signal.kaiserord(atten_db, transition / (0.5 * fs))
    numtaps = int(min(max(numtaps | 1, 15), max_taps | 1))
    return signal.firwin(numtaps, cutoff, window=("kaiser", beta), fs=fs).astype(np.float32)


def complex_bandpass(fs, lo, hi, transition, atten_db=60.0):
    """One-sided complex bandpass (lo..hi may be negative) — used for SSB/CW."""
    half = (hi - lo) / 2.0
    center = (hi + lo) / 2.0
    h = kaiser_lowpass(fs, half, transition, atten_db).astype(np.float64)
    n = np.arange(len(h)) - (len(h) - 1) / 2.0
    return (h * np.exp(2j * np.pi * center * n / fs)).astype(np.complex64)


def _analytic_bp(fs, center, half_width, ntaps):
    h = signal.firwin(ntaps, half_width, fs=fs)
    n = np.arange(ntaps) - (ntaps - 1) / 2.0
    return (h * np.exp(2j * np.pi * center * n / fs)).astype(np.complex64)


class FIRDecimator:
    """Stateful FIR filter + integer decimation using overlap-save convolution."""

    def __init__(self, taps, decim=1):
        self.taps = np.asarray(taps)
        self.decim = int(decim)
        self._hist = None
        self._phase = 0

    def reset(self):
        self._hist = None
        self._phase = 0

    def __call__(self, x):
        nh = len(self.taps) - 1
        if self._hist is None or self._hist.dtype != x.dtype:
            self._hist = np.zeros(nh, dtype=x.dtype)
        buf = np.concatenate((self._hist, x))
        self._hist = buf[len(buf) - nh:]
        y = signal.oaconvolve(buf, self.taps, mode="valid")
        out = y[self._phase::self.decim]
        self._phase = (self._phase - len(y)) % self.decim
        if np.iscomplexobj(out):
            return out.astype(np.complex64, copy=False)
        return out.astype(np.float32, copy=False)


class IIR:
    """Stateful second-order-sections IIR filter (real signals)."""

    def __init__(self, sos):
        self.sos = np.asarray(sos, dtype=np.float64)
        self.zi = np.zeros((self.sos.shape[0], 2))

    def __call__(self, x):
        y, self.zi = signal.sosfilt(self.sos, x, zi=self.zi)
        return y.astype(np.float32, copy=False)


def deemphasis(fs, tau_us):
    a = np.exp(-1.0 / (fs * tau_us * 1e-6))
    return IIR(signal.tf2sos([1 - a], [1, -a]))


class DelayLine:
    def __init__(self, n, dtype=np.float32):
        self.buf = np.zeros(int(n), dtype=dtype)

    def __call__(self, x):
        y = np.concatenate((self.buf, x))
        self.buf = y[len(x):]
        return y[:len(x)]


class Mixer:
    """Phase-continuous complex frequency shifter with a cached oscillator table."""

    def __init__(self):
        self.phase = 0.0
        self._key = None
        self._osc = None

    def __call__(self, x, freq, fs):
        if freq == 0:
            return x
        w = -2.0 * np.pi * freq / fs
        key = (w, len(x))
        if key != self._key:
            self._osc = np.exp(1j * w * np.arange(len(x))).astype(np.complex64)
            self._key = key
        y = x * (self._osc * np.complex64(np.exp(1j * self.phase)))
        self.phase = (self.phase + w * len(x)) % (2 * np.pi)
        return y


class FMDiscriminator:
    def __init__(self):
        self.prev = np.complex64(1)

    def __call__(self, x):
        if len(x) == 0:
            return np.zeros(0, np.float32)
        xx = np.concatenate(([self.prev], x))
        self.prev = x[-1]
        return np.angle(xx[1:] * np.conj(xx[:-1])).astype(np.float32)


AGC_SPEEDS = {"Fast": 0.25, "Medium": 0.05, "Slow": 0.012, "Off": 0.0}


class AGC:
    """Fast-attack / slow-release block AGC with a gain ramp to avoid zipper noise.
    Speed 'Off' freezes the current gain (manual gain, like a receiver with AGC off)."""

    def __init__(self, target=0.35, max_gain=3000.0, release=0.05):
        self.target = target
        self.max_gain = max_gain
        self.release = release
        self.g = 1.0

    def set_speed(self, name):
        self.release = AGC_SPEEDS.get(name, 0.05)

    def __call__(self, x):
        if len(x) == 0:
            return x
        if self.release == 0.0:
            return x * np.float32(self.g)
        peak = float(np.max(np.abs(x)))
        want = min(self.target / (peak + 1e-12), self.max_gain)
        new = want if want < self.g else self.g + (want - self.g) * self.release
        ramp = np.linspace(self.g, new, len(x), dtype=np.float32)
        self.g = new
        return x * ramp


def power_db(x):
    if len(x) == 0:
        return -150.0
    return float(10 * np.log10(np.mean(np.abs(x) ** 2) + 1e-15))


class Receiver:
    """A single demodulator. Feed it raw IQ, get 48 kHz stereo float32 audio."""

    def __init__(self, fs_in=2_400_000):
        self.fs_in = int(fs_in)
        self.offset = 0.0
        self.mode = "WFM"
        self.bw = MODE_DEFAULTS["WFM"]["bw"]
        self.stereo_enabled = True
        self.deemph_us = 75.0          # 75 us in the Americas, 50 us elsewhere
        self.tone_filter = True        # NFM: high-pass to remove CTCSS/DCS sub-audible tones
        self.squelch_db = None         # absolute channel-power threshold, None = open
        self.nb_level = 0.0            # noise blanker threshold (x average magnitude), 0 = off
        self.rds_enabled = True
        self.agc_speed = "Medium"
        self.nr = "Off"
        self.anf = False
        self.tone_sql = None           # CTCSS tone squelch (Hz) or None
        self.ctcss_tone = None         # detected tone
        self.tap = None                # "if" / "mpx": keep the latest IF or FM-MPX block for the zoom view
        self.tap_buf = None
        self.tap_rate = 0
        self.last_raw = np.zeros(0, np.float32)  # demodulated mono audio before NR/squelch (for decoders)
        self.last_disc = np.zeros(0, np.float32) # NFM discriminator output before any audio filter
        from .audioproc import AudioProcessor, CtcssDetector
        self.aproc = AudioProcessor()
        self.ctcss = CtcssDetector()
        self.rds = None
        self._rds_off = None
        self.squelch_hang = 0.25       # seconds
        self.level_db = -150.0
        self.stereo = False
        self.squelch_open = True
        self._sq_gain = 1.0
        self._sq_last_above = 0.0
        self._t = 0.0
        self._dirty = True

    # -- configuration -----------------------------------------------------
    def configure(self, fs_in=None, mode=None, bw=None, stereo=None, deemph_us=None, tone_filter=None,
                  nb_level=None, rds=None, agc=None, nr=None, anf=None, tone_sql=False):
        if agc is not None:
            self.agc_speed = agc
            if hasattr(self, "agc"):
                self.agc.set_speed(agc)
        if nr is not None or anf is not None:
            self.nr = nr if nr is not None else self.nr
            self.anf = anf if anf is not None else self.anf
            self.aproc.configure(nr=self.nr, anf=self.anf)
        if tone_sql is not False:
            self.tone_sql = tone_sql
        if nb_level is not None:
            self.nb_level = float(nb_level)
        if rds is not None:
            self.rds_enabled = bool(rds)
        if fs_in is not None and int(fs_in) != self.fs_in:
            self.fs_in = int(fs_in)
            self._dirty = True
        if mode is not None and mode != self.mode:
            self.mode = mode
            self._dirty = True
        if bw is not None and float(bw) != self.bw:
            self.bw = float(bw)
            self._dirty = True
        if stereo is not None:
            self.stereo_enabled = bool(stereo)
        if deemph_us is not None and deemph_us != self.deemph_us:
            self.deemph_us = float(deemph_us)
            self._dirty = True
        if tone_filter is not None and tone_filter != self.tone_filter:
            self.tone_filter = bool(tone_filter)
            self._dirty = True

    def _build(self):
        fs = self.fs_in
        d1 = fs // IF_RATE
        if d1 * IF_RATE != fs:
            raise ValueError(f"sample rate {fs} must be a multiple of {IF_RATE}")
        lo, hi = MODE_DEFAULTS[self.mode]["limits"]
        self.bw = float(min(max(self.bw, lo), hi))
        wide = self.mode == "WFM"
        self.mixer = Mixer()
        c1 = self.bw / 2 if wide else 20_000.0
        trans1 = max(IF_RATE - 2 * c1, 20_000.0)
        self.dec1 = FIRDecimator(kaiser_lowpass(fs, c1, trans1), d1)
        self.disc = FMDiscriminator()
        if wide:
            self.mpx_scale = IF_RATE / (2 * np.pi * 75_000)
            lp = kaiser_lowpass(IF_RATE, 15_000, 3_500, atten_db=70)
            self.mono_dec = FIRDecimator(lp, IF_RATE // AUDIO_RATE)
            self.diff_dec = FIRDecimator(lp, IF_RATE // AUDIO_RATE)
            nt = 401
            # analytic (one-sided) 19 kHz pilot filter -> gives pilot phase directly
            self.pilot_bp = FIRDecimator(_analytic_bp(IF_RATE, 19_000, 600, nt))
            self.ref_bp = FIRDecimator(signal.firwin(nt, [20_500, 21_500], pass_zero=False, fs=IF_RATE).astype(np.float32))
            self.mpx_delay = DelayLine((nt - 1) // 2)
            self.de_l = deemphasis(AUDIO_RATE, self.deemph_us)
            self.de_r = deemphasis(AUDIO_RATE, self.deemph_us)
            self._pilot_ratio = 0.0
            from .rds import RdsDecoder
            self.rds = RdsDecoder(IF_RATE)
        else:
            self.rds = None
            self.dec2 = FIRDecimator(kaiser_lowpass(IF_RATE, 16_000, 14_000), IF_RATE // AUDIO_RATE)
            fsa = AUDIO_RATE
            bw = self.bw
            if self.mode in ("NFM", "AM"):
                taps = kaiser_lowpass(fsa, bw / 2, max(600.0, bw * 0.15))
            elif self.mode == "USB":
                taps = complex_bandpass(fsa, 200, bw, 250)
            elif self.mode == "LSB":
                taps = complex_bandpass(fsa, -bw, -200, 250)
            else:  # CW
                taps = kaiser_lowpass(fsa, bw / 2, max(100.0, bw * 0.3))
            self.chan = FIRDecimator(taps, 1)
            self.agc = AGC()
            self.agc.set_speed(self.agc_speed)
            self.aproc.reset()
            self.ctcss.reset()
            self.ctcss_tone = None
            self.post = []
            if self.mode == "NFM":
                self.nfm_scale = fsa / (2 * np.pi * min(5_000, bw / 2.5))
                self.post.append(IIR(signal.butter(6, min(4_000, bw / 2 * 0.9), "low", fs=fsa, output="sos")))
                if self.tone_filter:
                    self.post.append(IIR(signal.butter(4, 300, "high", fs=fsa, output="sos")))
            elif self.mode == "AM":
                self.post.append(IIR(signal.butter(2, 60, "high", fs=fsa, output="sos")))
            self.bfo = Mixer()
            self._nb_avg = 0.0
        self._dirty = False

    def reset(self):
        self._dirty = True

    # -- processing --------------------------------------------------------
    def process(self, iq):
        """Returns (audio[n,2] float32 @ 48 kHz, channel level dBFS)."""
        if self._dirty:
            self._build()
        if self.nb_level > 0 and self.mode in ("AM", "USB", "LSB", "CW"):
            iq = self._blank(iq)  # at the full sample rate, where impulses are still sharp
        x = self.mixer(iq, self.offset, self.fs_in)
        x = self.dec1(x)
        if self.mode == "WFM":
            if self.rds is not None and (self._rds_off is None or abs(self.offset - self._rds_off) > 2_000):
                self.rds.reset()
                self._rds_off = self.offset
            self.level_db = power_db(x)
            mpx = self.disc(x) * np.float32(self.mpx_scale)
            if self.tap == "if":
                self.tap_buf, self.tap_rate = x, IF_RATE
            elif self.tap == "mpx":
                self.tap_buf, self.tap_rate = mpx, IF_RATE
            audio = self._wfm(mpx)
        else:
            x = self.dec2(x)
            if self.tap == "if":            # before the channel filter, so the filter edges show
                self.tap_buf, self.tap_rate = x, AUDIO_RATE
            x = self.chan(x)
            self.level_db = power_db(x)
            m = self.mode
            if m == "NFM":
                a = self.disc(x) * np.float32(self.nfm_scale) * 0.5
                self.last_disc = a                 # unfiltered, for data decoders (D-STAR)
                self.ctcss_tone = self.ctcss(a)
            elif m == "AM":
                a = np.abs(x).astype(np.float32)
            elif m in ("USB", "LSB"):
                a = x.real.astype(np.float32)
            else:  # CW: shift the carrier up to the CW pitch
                a = self.bfo(x, -CW_PITCH, AUDIO_RATE).real.astype(np.float32)
            for f in self.post:
                a = f(a)
            self.last_raw = a
            if self.aproc.active:
                a = self.aproc(a)
            if m != "NFM":
                a = self.agc(a)
            audio = np.column_stack((a, a))
        audio = self._squelch(audio)
        np.clip(audio, -1.0, 1.0, out=audio)
        return audio, self.level_db

    def _wfm(self, mpx):
        md = self.mpx_delay(mpx)
        pilot = self.pilot_bp(mpx)
        ref = self.ref_bp(mpx)
        pp = 0.5 * float(np.mean(pilot.real ** 2 + pilot.imag ** 2)) + 1e-12
        rp = float(np.mean(ref ** 2)) + 1e-12
        ratio = pp / rp
        self._pilot_ratio = 0.7 * self._pilot_ratio + 0.3 * ratio
        # hysteresis: lock above 15 dB, drop below 8 dB
        if self.stereo:
            self.stereo = self._pilot_ratio > 6.3
        else:
            self.stereo = self._pilot_ratio > 31.6
        m48 = self.mono_dec(md)
        u = None
        if self.stereo:
            u = (pilot / (np.abs(pilot) + 1e-9)).astype(np.complex64)
            if self.rds is not None and self.rds_enabled:
                self.rds.process(md, u)
        if self.stereo and self.stereo_enabled:
            # pilot = sin(t) -> analytic u = e^{j(t-pi/2)};  38 kHz subcarrier sin(2t) = -Im(u^2)
            c38 = -(u * u).imag.astype(np.float32)
            d48 = self.diff_dec(md * c38 * 2)
            n = min(len(m48), len(d48))
            left = self.de_l(m48[:n] + d48[:n])
            right = self.de_r(m48[:n] - d48[:n])
        else:
            if self.stereo_enabled:
                self.diff_dec(np.zeros_like(md))  # keep filter state warm
            left = self.de_l(m48)
            right = self.de_r(m48)
        return (0.5 * np.column_stack((left, right))).astype(np.float32)

    def _blank(self, x):
        """Impulse noise blanker: zero samples far above the running average magnitude."""
        mag = np.abs(x)
        avg = float(np.median(mag)) + 1e-12
        self._nb_avg = avg if self._nb_avg == 0 else 0.8 * self._nb_avg + 0.2 * avg
        hit = mag > self.nb_level * self._nb_avg
        if hit.any():
            hit = np.convolve(hit.astype(np.float32), np.ones(7, np.float32), mode="same") > 0
            x = x.copy()
            x[hit] = 0
        return x

    def rds_info(self):
        if self.mode == "WFM" and self.rds is not None and self.rds_enabled:
            return self.rds.info()
        return None

    def _squelch(self, audio):
        n = len(audio)
        dt = n / AUDIO_RATE
        self._t += dt
        thr = self.squelch_db
        tone_block = (self.tone_sql is not None and self.mode == "NFM"
                      and (self.ctcss_tone is None or abs(self.ctcss_tone - self.tone_sql) > 0.5))
        if tone_block:
            want_open = False
        elif thr is None:
            want_open = True
        else:
            if self.level_db >= thr:
                self._sq_last_above = self._t
                want_open = True
            elif self.squelch_open and self.level_db >= thr - 2.0:
                self._sq_last_above = self._t
                want_open = True
            else:
                want_open = (self._t - self._sq_last_above) < self.squelch_hang
        self.squelch_open = want_open
        target = 1.0 if want_open else 0.0
        if target == self._sq_gain:
            return audio if target else np.zeros_like(audio)
        ramp = np.linspace(self._sq_gain, target, n, dtype=np.float32)[:, None]
        self._sq_gain = target
        return audio * ramp


class Spectrum:
    """Averaged power spectrum. Bin powers are scaled so that summing bins / ENBW
    gives the time-domain mean power in that band (consistent with Receiver.level_db)."""

    def __init__(self, size=4096, avg=0.6):
        self.avg = avg
        self.set_size(size)

    def set_size(self, n):
        self.n = int(n)
        self.win = signal.windows.blackmanharris(self.n).astype(np.float32)
        s1 = float(np.sum(self.win))
        self.norm = 1.0 / s1 ** 2
        self.enbw = self.n * float(np.sum(self.win ** 2)) / s1 ** 2  # in bins
        self.lin = None

    def reset(self):
        self.lin = None

    def __call__(self, iq):
        n = self.n
        m = min(len(iq) // n, 16)
        if m == 0:
            seg = np.zeros(n, np.complex64)
            seg[:len(iq)] = iq
            segs = seg[None, :]
        else:
            segs = iq[len(iq) - m * n:].reshape(m, n)
        f = np.fft.fft(segs * self.win, axis=1)
        p = np.fft.fftshift(np.mean(f.real ** 2 + f.imag ** 2, axis=0)) * self.norm
        if self.lin is None or len(self.lin) != n:
            self.lin = p
        else:
            self.lin = self.avg * self.lin + (1 - self.avg) * p
        return self.lin

    def noise_bin(self):
        if self.lin is None:
            return 1e-12
        return float(np.median(self.lin)) + 1e-20


def band_snr_db(lin, enbw, noise_bin, center, fs, freq, bw):
    """SNR of the band [freq-bw/2, freq+bw/2] relative to the noise floor."""
    n = len(lin)
    binw = fs / n
    base = center - fs / 2
    i0 = int(np.floor((freq - bw / 2 - base) / binw))
    i1 = int(np.ceil((freq + bw / 2 - base) / binw)) + 1
    i0 = max(i0, 0)
    i1 = min(i1, n)
    if i1 <= i0:
        return -99.0
    p = float(np.sum(lin[i0:i1]))
    noise = noise_bin * (i1 - i0)
    return 10 * np.log10(p / noise + 1e-20)
