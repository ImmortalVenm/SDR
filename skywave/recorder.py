"""WAV recorders for demodulated audio and raw IQ."""
from __future__ import annotations

import os
import time
import wave

import numpy as np


def stamp():
    return time.strftime("%Y%m%d_%H%M%S")


class WavRecorder:
    def __init__(self):
        self.wf = None
        self.path = None
        self.frames = 0
        self.rate = 0

    @property
    def active(self):
        return self.wf is not None

    def start(self, path, rate, channels=2):
        self.stop()
        os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
        self.wf = wave.open(path, "wb")
        self.wf.setnchannels(channels)
        self.wf.setsampwidth(2)
        self.wf.setframerate(int(rate))
        self.path = path
        self.rate = int(rate)
        self.frames = 0
        return path

    def write_audio(self, stereo):
        if self.wf is None:
            return
        pcm = (np.clip(stereo, -1, 1) * 32767).astype("<i2")
        self.wf.writeframes(pcm.tobytes())
        self.frames += len(stereo)

    def write_iq(self, iq):
        if self.wf is None:
            return
        pcm = np.empty(len(iq) * 2, "<i2")
        pcm[0::2] = np.clip(iq.real * 32767, -32768, 32767)
        pcm[1::2] = np.clip(iq.imag * 32767, -32768, 32767)
        self.wf.writeframes(pcm.tobytes())
        self.frames += len(iq)

    @property
    def seconds(self):
        return self.frames / self.rate if self.rate else 0.0

    def stop(self):
        """Close the file; returns (path, seconds) or None."""
        if self.wf is None:
            return None
        self.wf.close()
        res = (self.path, self.seconds)
        self.wf = None
        return res


def audio_filename(folder, freq, mode, tag="AUDIO"):
    return os.path.join(folder, f"{tag}_{freq/1e6:.4f}MHz_{mode}_{stamp()}.wav")


def iq_filename(folder, center, fs):
    # center in Hz in the name so IQFileSource can auto-detect it on playback
    return os.path.join(folder, f"IQ_{int(center)}Hz_{int(fs)}sps_{stamp()}.wav")
