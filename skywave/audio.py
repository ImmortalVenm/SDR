"""Audio output: a lock-protected ring buffer drained by a sounddevice (PortAudio) callback.

Robustness features (headsets come and go, Bluetooth switches profiles, USB audio resets):
  * choose any output device, or follow the system default
  * if the device can't do 48 kHz, open it at its own rate and resample
  * if the stream dies (device unplugged/changed), check() reopens it automatically
  * after an underrun the buffer target grows a little, so a busy PC stops crackling
"""
from __future__ import annotations

import logging
import threading
import time

import numpy as np

from .dsp import AUDIO_RATE

log = logging.getLogger("skywave.audio")


def list_output_devices():
    """[(label, device_index)] for every output device, best host API first."""
    try:
        import sounddevice as sd
        apis = sd.query_hostapis()
        out = []
        for i, d in enumerate(sd.query_devices()):
            if d.get("max_output_channels", 0) < 1:
                continue
            api = apis[d["hostapi"]]["name"]
            out.append((f"{d['name']}  ({api})", i, api))
        # prefer the host APIs that behave best with shared devices
        rank = {"Windows WASAPI": 0, "Windows DirectSound": 1, "MME": 2, "PulseAudio": 0, "ALSA": 1,
                "Core Audio": 0}
        out.sort(key=lambda t: (rank.get(t[2], 5), t[0].lower()))
        return [(lbl, idx) for lbl, idx, _ in out]
    except Exception as e:
        log.warning("cannot list audio devices: %s", e)
        return []


class AudioSink:
    def __init__(self, rate=AUDIO_RATE, target_ms=150, max_ms=500, device=None):
        self.rate = rate                 # rate the engine writes at (48 kHz)
        self.volume = 0.6
        self.muted = False
        self.base_target = int(rate * target_ms / 1000)
        self.target = self.base_target
        self.max = int(rate * max_ms / 1000)
        self.buf = np.zeros((rate * 2, 2), np.float32)
        self.r = self.w = self.fill = 0
        self.lock = threading.Lock()
        self.underruns = 0
        self.stream = None
        self.available = False
        self.error = ""
        self.device = device             # None = system default, else device index or name
        self.device_name = ""
        self.dev_rate = rate
        self._primed = False
        self._rs_pos = 0.0               # resampler phase
        self._rs_last = np.zeros(2, np.float32)
        self._last_reopen = -1e9
        self._callbacks = 0
        self._last_underrun = -1e9
        self._last_shrink = -1e9
        self._tone = None
        self.open(device)

    # ------------------------------------------------------------------ device
    def open(self, device=None):
        """(Re)open the output stream. Returns True on success."""
        self.close()
        self.device = device
        self.available = False
        self.error = ""
        try:
            import sounddevice as sd
        except Exception as e:      # no PortAudio installed
            self.error = f"sounddevice/PortAudio not available: {e}"
            log.warning(self.error)
            return False
        dev = device if device not in ("", None) else None
        rates = [AUDIO_RATE]
        try:
            info = sd.query_devices(dev, "output")
            self.device_name = info["name"]
            dflt = int(info.get("default_samplerate") or 0)
            if dflt and dflt != AUDIO_RATE:
                rates.append(dflt)
        except Exception as e:
            self.error = f"audio device not found: {e}"
            log.warning(self.error)
            return False
        for rate in rates:
            try:
                self.stream = sd.OutputStream(samplerate=rate, channels=2, dtype="float32",
                                              blocksize=2048, latency="high", device=dev,
                                              callback=self._cb, finished_callback=self._finished)
                self.stream.start()
                self.dev_rate = rate
                self.available = True
                self._primed = False
                with self.lock:
                    self.r = self.w = self.fill = 0
                log.info("audio: %s @ %d Hz", self.device_name, rate)
                return True
            except Exception as e:
                self.error = str(e)
                self.stream = None
        log.warning("audio open failed on %s: %s", self.device_name, self.error)
        return False

    def _finished(self):
        log.info("audio stream finished (device removed or changed?)")

    def check(self):
        """Call every couple of seconds: reopens the stream if the device went away."""
        s = self.stream
        dead = s is None or not s.active
        if dead and time.monotonic() - self._last_reopen > 5:
            self._last_reopen = time.monotonic()
            log.info("audio stream not running — reopening")
            return self.open(self.device)
        return self.available and not dead

    def status_text(self):
        if not self.available:
            return "No audio output" + (f": {self.error}" if self.error else "")
        extra = "" if self.dev_rate == AUDIO_RATE else f" (resampled to {self.dev_rate/1000:g} kHz)"
        return f"Playing on {self.device_name}{extra} · buffer {self.latency_ms:.0f} ms · underruns {self.underruns}"

    def test_tone(self, seconds=1.0, hz=660.0):
        """Queue a short beep (mixed on top of any radio audio)."""
        n = int(self.rate * seconds)
        t = np.arange(n) / self.rate
        env = np.minimum(1, np.minimum(t, seconds - t) / 0.02)
        tone = (0.4 * env * np.sin(2 * np.pi * hz * t)).astype(np.float32)
        tone = np.column_stack((tone, tone))
        if self.radio_running:
            self._tone = tone            # mixed into the next blocks of radio audio
        else:
            self.write(tone)

    radio_running = False

    # ------------------------------------------------------------------ data
    def _resample(self, audio):
        """Linear-interpolation resampler 48 kHz -> device rate, phase-continuous across blocks."""
        if self.dev_rate == self.rate or len(audio) == 0:
            return audio
        step = self.rate / self.dev_rate
        x = np.vstack((self._rs_last[None, :], audio))
        pos = np.arange(self._rs_pos, len(x) - 1, step)
        i = pos.astype(int)
        frac = (pos - i)[:, None].astype(np.float32)
        out = x[i] * (1 - frac) + x[i + 1] * frac
        self._rs_pos = (pos[-1] + step) - (len(x) - 1) if len(pos) else self._rs_pos - (len(x) - 1)
        self._rs_last = audio[-1]
        return out.astype(np.float32)

    def write(self, audio):
        if self._tone is not None:
            tone, self._tone = self._tone, None
            if len(audio) == 0:
                audio = tone
            else:
                self._tone = tone[len(audio):] if len(tone) > len(audio) else None
                k = min(len(tone), len(audio))
                audio = audio.copy()
                audio[:k] += tone[:k]
        audio = self._resample(audio)
        n = len(audio)
        if n == 0:
            return
        cap = len(self.buf)
        with self.lock:
            if self.fill + n > self.max:  # too much latency: drop oldest
                drop = min(self.fill + n - self.target, self.fill)
                self.r = (self.r + drop) % cap
                self.fill -= drop
            idx = (self.w + np.arange(n)) % cap
            self.buf[idx] = audio
            self.w = (self.w + n) % cap
            self.fill += n

    def _cb(self, out, frames, time_info, status):
        self._callbacks += 1
        cap = len(self.buf)
        with self.lock:
            if not self._primed:
                if self.fill < self.target:
                    out.fill(0)
                    return
                self._primed = True
            n = min(frames, self.fill)
            idx = (self.r + np.arange(n)) % cap
            data = self.buf[idx]
            self.r = (self.r + n) % cap
            self.fill -= n
            if n < frames:
                self.underruns += 1
                self._primed = False
                # grow the cushion a little after each underrun (max 300 ms)…
                self.target = min(self.target + int(0.025 * self.rate), int(0.3 * self.rate))
                self._last_underrun = time.monotonic()
            elif self.target > self.base_target:
                # …and give it back once things have been smooth for a while, so a bad
                # minute doesn't leave you with extra delay for the rest of the session
                now = time.monotonic()
                if now - self._last_underrun > 30 and now - self._last_shrink > 10:
                    self.target = max(self.base_target, self.target - int(0.025 * self.rate))
                    self._last_shrink = now
        g = 0.0 if self.muted else self.volume
        out[:n] = data * g
        out[n:] = 0

    @property
    def latency_ms(self):
        return 1000.0 * self.fill / (self.dev_rate or self.rate)

    def close(self):
        if self.stream is not None:
            try:
                self.stream.stop()
                self.stream.close()
            except Exception:
                pass
        self.stream = None
        self.available = False
