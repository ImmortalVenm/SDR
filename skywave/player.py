"""Plays a recorded WAV (Skywave's audio recordings) through the chosen sound device.

It opens its own output stream, so it works whether the radio is running or not
(the computer mixes the two). The file is read in small pieces straight from disk,
so long recordings don't fill the memory.
"""
from __future__ import annotations

import logging
import threading

import numpy as np

log = logging.getLogger("skywave.player")


class WavPlayer:
    def __init__(self):
        self.stream = None
        self.data = None
        self.rate = 0
        self.pos = 0.0            # position in file frames (float: resampling)
        self.step = 1.0           # file frames per output frame
        self.volume = 1.0
        self.path = None
        self.error = ""
        self._lock = threading.Lock()
        self._scale = 1.0
        self._off = 0.0

    @property
    def playing(self):
        return self.stream is not None and self.data is not None and self.pos < len(self.data)

    @property
    def duration(self):
        return len(self.data) / self.rate if self.data is not None and self.rate else 0.0

    @property
    def position(self):
        return self.pos / self.rate if self.rate else 0.0

    def play(self, path, device=None):
        """Start playing path. Returns True, or False with self.error set."""
        self.stop()
        self.error = ""
        try:
            from scipy.io import wavfile
            fs, data = wavfile.read(path, mmap=True)
        except Exception as e:
            self.error = f"can't read the file: {e}"
            return False
        if data.ndim == 1:
            data = data[:, None]
        if data.dtype == np.uint8:
            self._scale, self._off = 1 / 128.0, 128.0
        elif data.dtype == np.int16:
            self._scale, self._off = 1 / 32768.0, 0.0
        elif data.dtype == np.int32:
            self._scale, self._off = 1 / 2147483648.0, 0.0
        else:
            self._scale, self._off = 1.0, 0.0
        try:
            import sounddevice as sd
        except Exception as e:
            self.error = f"no sound support: {e}"
            return False
        dev = device if device not in ("", None) else None
        rates = [int(fs)]
        try:
            d = int(sd.query_devices(dev, "output").get("default_samplerate") or 0)
            if d and d != fs:
                rates.append(d)
        except Exception:
            pass
        self.data, self.rate, self.pos, self.path = data, int(fs), 0.0, path
        for r in rates:
            try:
                self.step = fs / r
                self.stream = sd.OutputStream(samplerate=r, channels=2, dtype="float32", blocksize=2048,
                                              latency="high", device=dev, callback=self._cb)
                self.stream.start()
                log.info("playing %s @ %d Hz", path, r)
                return True
            except Exception as e:
                self.error = str(e)
                self.stream = None
        self.data = None
        return False

    def _cb(self, out, frames, t, status):
        with self._lock:
            d = self.data
            if d is None or self.pos >= len(d):
                out.fill(0)
                return
            if self.step == 1.0:
                i = int(self.pos)
                chunk = np.asarray(d[i:i + frames], np.float32)
                self.pos = i + len(chunk)
            else:   # linear-interpolation resampler
                idx = self.pos + np.arange(frames) * self.step
                idx = idx[idx < len(d) - 1]
                i0 = idx.astype(np.int64)
                lo = int(i0[0]) if len(i0) else 0
                hi = int(i0[-1]) + 2 if len(i0) else 0
                seg = np.asarray(d[lo:hi], np.float32)
                fr = (idx - i0)[:, None].astype(np.float32)
                j = i0 - lo
                chunk = seg[j] * (1 - fr) + seg[np.minimum(j + 1, len(seg) - 1)] * fr if len(j) else seg[:0]
                self.pos = self.pos + frames * self.step if len(idx) == frames else float(len(d))
            chunk = (chunk - self._off) * self._scale * self.volume
            if chunk.shape[1] == 1:
                chunk = np.repeat(chunk, 2, axis=1)
            n = len(chunk)
            out[:n] = chunk[:, :2]
            out[n:] = 0

    def stop(self):
        s, self.stream = self.stream, None
        if s is not None:
            try:
                s.stop()
                s.close()
            except Exception:
                pass
        with self._lock:
            self.data = None
            self.pos = 0.0
