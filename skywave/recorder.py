"""WAV recorders for demodulated audio and raw IQ."""
from __future__ import annotations

import os
import time
import wave

import numpy as np


def stamp():
    return time.strftime("%Y%m%d_%H%M%S")


class WavRecorder:
    """Writes a WAV file. Plain WAV can't hold more than 4 GB (its size fields are 32-bit), so a
    long recording carries on in a new file, ..._part2.wav, ..._part3.wav, before it gets there.
    IQ can be written as 16-bit (best) or 8-bit (half the size, the dongle's own resolution)."""

    MAX_BYTES = 4_000_000_000      # stay well under the 4 GiB WAV limit

    def __init__(self):
        self.wf = None
        self.path = None
        self.frames = 0            # all parts
        self.rate = 0
        self.bits = 16
        self.channels = 2
        self.part = 1
        self.part_bytes = 0
        self.total_bytes = 0
        self.finished = []         # [(path, seconds)] parts closed so far (not yet reported)
        self._base = None
        self._part_frames = 0

    @property
    def active(self):
        return self.wf is not None

    def start(self, path, rate, channels=2, bits=16):
        self.stop()
        self.finished = []
        os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
        self.rate = int(rate)
        self.channels = channels
        self.bits = 8 if bits == 8 else 16
        self.frames = 0
        self.total_bytes = 0
        self.part = 1
        self._base = path
        self._open(path)
        return path

    def _open(self, path):
        self.wf = wave.open(path, "wb")
        self.wf.setnchannels(self.channels)
        self.wf.setsampwidth(self.bits // 8)
        self.wf.setframerate(self.rate)
        self.path = path
        self.part_bytes = 0
        self._part_frames = 0

    def _part_path(self, n):
        root, ext = os.path.splitext(self._base)
        return f"{root}_part{n}{ext or '.wav'}"

    def _write(self, data: bytes, nframes):
        if self.part_bytes + len(data) > self.MAX_BYTES:
            self.wf.close()
            self.finished.append((self.path, self._part_frames / self.rate if self.rate else 0.0))
            self.part += 1
            self._open(self._part_path(self.part))
        self.wf.writeframes(data)
        self.part_bytes += len(data)
        self.total_bytes += len(data)
        self.frames += nframes
        self._part_frames += nframes

    def write_audio(self, stereo):
        if self.wf is None:
            return
        pcm = (np.clip(stereo, -1, 1) * 32767).astype("<i2")
        self._write(pcm.tobytes(), len(stereo))

    def write_iq(self, iq):
        if self.wf is None:
            return
        if self.bits == 8:   # unsigned, centred on 127.5 like the RTL-SDR's own samples
            pcm = np.empty(len(iq) * 2, np.uint8)
            pcm[0::2] = np.clip(np.rint(iq.real * 127.5 + 127.5), 0, 255)
            pcm[1::2] = np.clip(np.rint(iq.imag * 127.5 + 127.5), 0, 255)
        else:
            pcm = np.empty(len(iq) * 2, "<i2")
            pcm[0::2] = np.clip(iq.real * 32767, -32768, 32767)
            pcm[1::2] = np.clip(iq.imag * 32767, -32768, 32767)
        self._write(pcm.tobytes(), len(iq))

    @property
    def seconds(self):
        return self.frames / self.rate if self.rate else 0.0

    def stop(self):
        """Close the file; returns (path, seconds) of the last part, or None.
        Earlier parts of a long recording are in self.finished."""
        if self.wf is None:
            return None
        self.wf.close()
        res = (self.path, self._part_frames / self.rate if self.rate else 0.0)
        self.wf = None
        return res

    def take_parts(self):
        """Parts closed while recording, oldest first (each reported once)."""
        out, self.finished = self.finished, []
        return out


def audio_filename(folder, freq, mode, tag="AUDIO"):
    return os.path.join(folder, f"{tag}_{freq/1e6:.4f}MHz_{mode}_{stamp()}.wav")


def iq_filename(folder, center, fs):
    # center in Hz in the name so IQFileSource can auto-detect it on playback
    return os.path.join(folder, f"IQ_{int(center)}Hz_{int(fs)}sps_{stamp()}.wav")
