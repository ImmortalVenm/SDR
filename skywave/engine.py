"""The radio engine: one worker thread that pulls IQ from a source, runs the spectrum and
any number of VFO demodulators, mixes their audio, feeds the recorders, and publishes
display frames to the GUI."""
from __future__ import annotations

import itertools
import logging
import queue
import socket
import threading
import time
from dataclasses import dataclass, field

import numpy as np
from PyQt6.QtCore import QObject, pyqtSignal

from .audio import AudioSink
from .dsp import AUDIO_RATE, Receiver, Spectrum
from .dstar import DECODER_NAME as DSTAR_DECODER
from .recorder import WavRecorder
from .sources import SourceWarning

# An 8-bit RTL-SDR sample reads 0 or 255 (±0.99) when a signal is too strong for the ADC.
# Overload = more than 1 sample in 1000 at the limit (a few clipped peaks are harmless).
CLIP_LEVEL = 0.98
OVERLOAD_SHARE = 1e-3

log = logging.getLogger("skywave.engine")


class TimeShift:
    """Rolling buffer of the last N seconds of mixed audio (int16 stereo), so a transmission
    that has already happened can still be saved."""

    def __init__(self, seconds=120):
        self.resize(seconds)

    def resize(self, seconds):
        self.seconds = int(seconds)
        self.buf = np.zeros((max(self.seconds, 1) * AUDIO_RATE, 2), np.int16)
        self.w = 0
        self.filled = 0

    def write(self, audio):
        if self.seconds <= 0 or len(audio) == 0:
            return
        pcm = (np.clip(audio, -1, 1) * 32767).astype(np.int16)
        cap = len(self.buf)
        if len(pcm) >= cap:
            pcm = pcm[-cap:]
        n = len(pcm)
        end = self.w + n
        if end <= cap:
            self.buf[self.w:end] = pcm
        else:
            k = cap - self.w
            self.buf[self.w:] = pcm[:k]
            self.buf[:n - k] = pcm[k:]
        self.w = end % cap
        self.filled = min(self.filled + n, cap)

    def last(self, seconds):
        n = min(int(seconds * AUDIO_RATE), self.filled)
        cap = len(self.buf)
        idx = (self.w - n + np.arange(n)) % cap
        return self.buf[idx]


@dataclass
class Vfo:
    id: int
    freq: float
    rx: Receiver
    volume: float = 1.0
    muted: bool = False
    pan: float = 0.0            # -1 left .. +1 right
    squelch_snr: float = 0.0    # dB above noise, 0 = off
    buf: np.ndarray = field(default_factory=lambda: np.zeros((0, 2), np.float32))
    inband: bool = True
    snr: float = 0.0
    decoder: object = None      # e.g. packet.AfskDecoder


class Engine(QObject):
    frame = pyqtSignal(object)
    failed = pyqtSignal(str)      # fatal: the source died, radio stops
    warning = pyqtSignal(str)     # non-fatal: shown in the status bar and logged
    packet = pyqtSignal(int, object)   # vfo id, decoded packet dict

    def __init__(self):
        super().__init__()
        self.audio = AudioSink()
        self.spectrum = Spectrum()
        self.source = None
        self.fs = 2_400_000
        self.center = 99_000_000
        self.seq = 0
        self.fps = 30
        self.load = 0.0
        self._clip = 0.0                  # share of clipped samples since the last frame
        self._peak = 0.0                  # largest |I| or |Q| since the last frame (0..1)
        self.audio_rec = WavRecorder()
        self.iq_rec = WavRecorder()
        self.rec_gate = True
        self.timeshift = TimeShift(120)
        self.udp = None              # (host, port, stereo)
        self._udp_sock = None
        self._afft_buf = np.zeros(0, np.float32)
        self.tap_kind = None           # zoom view: None (audio) / "if" / "mpx"
        self._tap_buf = np.zeros(0, np.complex64)
        self._tap_rate = 0
        self._tap_mode = None
        self._afft_win = np.hanning(2048).astype(np.float32)
        self._ids = itertools.count(1)
        first = Vfo(next(self._ids), 99_100_000, Receiver(self.fs))
        self.vfos = {first.id: first}
        self.active = first.id
        self._global_opts = {}
        self._cmds = []
        self._lock = threading.Lock()
        self._thread = None
        self._running = False
        self._discard = 0

    # ---------------------------------------------------------------- helpers
    @property
    def running(self):
        return self._running

    @property
    def receiver(self):
        return self.vfos[self.active].rx

    @property
    def vfo(self):
        return self.vfos[self.active].freq

    @vfo.setter
    def vfo(self, f):
        self.vfos[self.active].freq = float(f)

    @property
    def squelch_snr(self):
        return self.vfos[self.active].squelch_snr

    @squelch_snr.setter
    def squelch_snr(self, v):
        self.vfos[self.active].squelch_snr = float(v)

    def _do(self, fn):
        if self._running:
            with self._lock:
                self._cmds.append(fn)
        else:
            fn()

    # ---------------------------------------------------------------- lifecycle
    def start(self, source):
        self.stop()
        if source.tunable:
            source.set_sample_rate(self.fs)
            source.set_center_freq(self.center)
        source.open()  # may raise SourceError
        self.source = source
        self.fs = int(source.sample_rate)
        if not source.tunable:
            self.center = int(source.center_freq)
            for i, v in enumerate(self.vfos.values()):
                if abs(v.freq - self.center) > self.fs / 2:
                    v.freq = self.center + self.fs / 8 * (1 + i % 3)
        for v in self.vfos.values():
            v.rx.configure(fs_in=self.fs)
            v.rx.reset()
            v.buf = np.zeros((0, 2), np.float32)
        self.spectrum.reset()
        self.seq += 1
        self._discard = 0
        self._running = True
        self.audio.radio_running = True
        self._thread = threading.Thread(target=self._run, daemon=True, name="engine")
        self._thread.start()

    def stop(self):
        self._running = False
        self.audio.radio_running = False
        if self._thread is not None:
            self._thread.join(timeout=3)
            self._thread = None
        if self.source is not None:
            try:
                self.source.close()
            except Exception:
                pass
            self.source = None
        self.audio_rec.stop()
        self.iq_rec.stop()

    def shutdown(self):
        self.stop()
        self.audio.close()

    # ---------------------------------------------------------------- VFOs
    def add_vfo(self, freq, mode, bw):
        vid = next(self._ids)

        def fn():
            rx = Receiver(self.fs)
            rx.configure(mode=mode, bw=bw, **self._global_opts)
            self.vfos[vid] = Vfo(vid, float(freq), rx)
        self._do(fn)
        return vid

    def remove_vfo(self, vid):
        def fn():
            if vid in self.vfos and len(self.vfos) > 1:
                del self.vfos[vid]
                if self.active == vid:
                    self.active = next(iter(self.vfos))
        self._do(fn)

    def set_active(self, vid):
        self._do(lambda: setattr(self, "active", vid) if vid in self.vfos else None)

    def set_vfo_audio(self, vid, volume=None, muted=None, pan=None, squelch=None):
        def fn():
            v = self.vfos.get(vid)
            if v is None:
                return
            if volume is not None:
                v.volume = float(volume)
            if muted is not None:
                v.muted = bool(muted)
            if pan is not None:
                v.pan = float(pan)
            if squelch is not None:
                v.squelch_snr = float(squelch)
        self._do(fn)

    def set_decoder(self, vid, kind):
        def fn():
            v = self.vfos.get(vid)
            if v is None:
                return
            if kind == "APRS / AX.25 (1200 baud)":
                from .packet import AfskDecoder
                v.decoder = AfskDecoder()
            elif kind == "Weather alerts (SAME)":
                from .same import SameDecoder
                v.decoder = SameDecoder()
            elif kind == DSTAR_DECODER:
                from .dstar import DStarDecoder
                v.decoder = DStarDecoder()
            else:
                v.decoder = None
        self._do(fn)

    def set_udp(self, host=None, port=7355, stereo=False):
        """Stream the audio mix as 48 kHz signed 16-bit PCM over UDP (Gqrx-compatible)."""
        def fn():
            if self._udp_sock is not None:
                self._udp_sock.close()
                self._udp_sock = None
            self.udp = None
            if host:
                self._udp_sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
                self.udp = (host, int(port), bool(stereo))
        self._do(fn)

    def _send_udp(self, mix):
        host, port, stereo = self.udp
        pcm = (np.clip(mix if stereo else mix.mean(axis=1), -1, 1) * 32767).astype("<i2")
        data = pcm.tobytes()
        for i in range(0, len(data), 1024):     # small datagrams, netcat/multimon-ng friendly
            try:
                self._udp_sock.sendto(data[i:i + 1024], (host, port))
            except OSError as e:
                log.warning("UDP send failed: %s", e)
                self.udp = None
                return

    def save_timeshift(self, path, seconds):
        """Write the last `seconds` of audio to a WAV (runs in the caller's thread)."""
        import wave
        pcm = self.timeshift.last(seconds)
        with wave.open(path, "wb") as wf:
            wf.setnchannels(2)
            wf.setsampwidth(2)
            wf.setframerate(AUDIO_RATE)
            wf.writeframes(pcm.astype("<i2").tobytes())
        return path, len(pcm) / AUDIO_RATE

    # ---------------------------------------------------------------- tuning
    def _retune(self, center):
        center = int(round(center))
        if self.source is None or not self.source.tunable:
            return
        # below 24 MHz the dongle uses direct sampling (HF); keep the whole captured band
        # above 0 Hz so nothing folds over
        center = max(center, int(self.fs / 2) + 10_000)
        if center == self.center:
            return
        self.center = center
        self.source.set_center_freq(center)
        self.source.flush()
        self.spectrum.reset()
        # blocks still in flight from the old frequency / PLL settling (more over a network)
        bps = self.fs / max(1, self.source.block_size())
        self._discard = max(3, int(np.ceil(getattr(self.source, "retune_settle_s", 0.1) * bps)))
        self.seq += 1

    def tune(self, freq, center=None, vid=None):
        """Move a VFO (default: the active one). The hardware re-centres when the active
        VFO leaves the usable bandwidth; other VFOs just go quiet while out of band."""
        def fn():
            v = self.vfos.get(vid if vid is not None else self.active)
            if v is None:
                return
            v.freq = float(freq)
            if center is not None:
                if self._running:
                    self._retune(center)
                else:
                    self.center = int(center)
                return
            if v.id != self.active:
                return
            src = self.source
            tunable = src is None or src.tunable
            margin = self.fs * 0.45 - v.rx.bw / 2
            if abs(v.freq - self.center) > margin:
                if tunable:
                    new_c = v.freq - self.fs / 4
                    if self._running:
                        self._retune(new_c)
                    else:
                        self.center = int(new_c)
                else:
                    lim = self.fs / 2 - v.rx.bw / 2
                    v.freq = float(np.clip(v.freq, self.center - lim, self.center + lim))
        self._do(fn)

    def set_center(self, center):
        self._do(lambda: self._retune(center) if self._running else setattr(self, "center", int(center)))

    def set_demod(self, mode=None, bw=None, vid=None, **kw):
        """mode/bw apply to one VFO; other keyword options (stereo, deemph_us, tone_filter,
        nb_level, rds) apply to every VFO."""
        def fn():
            if kw:
                self._global_opts.update({k: v for k, v in kw.items() if v is not None})
                for v in self.vfos.values():
                    v.rx.configure(**kw)
            if mode is not None or bw is not None:
                v = self.vfos.get(vid if vid is not None else self.active)
                if v:
                    v.rx.configure(mode=mode, bw=bw)
        self._do(fn)

    def set_rx_opts(self, vid=None, **kw):
        """Per-VFO receiver options: agc, nr, anf, tone_sql."""
        def fn():
            v = self.vfos.get(vid if vid is not None else self.active)
            if v:
                v.rx.configure(**kw)
        self._do(fn)

    def set_sample_rate(self, fs):
        self.fs = int(fs)  # takes effect on next start()

    def set_gain(self, gain):
        if self.source is not None:
            self._do(lambda: self.source and self.source.set_gain(gain))

    def set_ppm(self, ppm):
        if self.source is not None:
            self._do(lambda: self.source and self.source.set_ppm(ppm))

    def set_fft(self, size=None, avg=None):
        def fn():
            if size and size != self.spectrum.n:
                self.spectrum.set_size(size)
            if avg is not None:
                self.spectrum.avg = avg
        self._do(fn)

    # ---------------------------------------------------------------- recording
    def start_audio_rec(self, path):
        self._do(lambda: self.audio_rec.start(path, AUDIO_RATE))

    def stop_audio_rec(self, callback=None):
        self._do(lambda: self._stop_rec(self.audio_rec, callback))

    def start_iq_rec(self, path, bits=16):
        self._do(lambda: self.iq_rec.start(path, self.fs, bits=bits))

    def stop_iq_rec(self, callback=None):
        self._do(lambda: self._stop_rec(self.iq_rec, callback))

    @staticmethod
    def _stop_rec(rec, callback):
        """Close a recorder and report every file it wrote (long ones are split into parts)."""
        res = rec.stop()
        if callback:
            for part in rec.take_parts():
                callback(part)
            if res:
                callback(res)

    # ---------------------------------------------------------------- worker
    def _run(self):
        from .realtime import boost_current_thread
        boost_current_thread()
        last_emit = 0.0
        busy = 0.0
        span = 0.0
        while self._running:
            if self._cmds:
                with self._lock:
                    cmds, self._cmds = self._cmds, []
                for fn in cmds:
                    try:
                        fn()
                    except Exception as e:
                        log.exception("command failed")
                        self.warning.emit(f"Command failed: {e}")
            src = self.source
            if src is None:
                break
            try:
                iq = src.read(timeout=0.5)
            except queue.Empty:
                continue
            except SourceWarning as e:           # e.g. rtl_tcp reconnecting: keep going
                log.warning("%s", e)
                self.warning.emit(str(e))
                self.spectrum.reset()
                continue
            except Exception as e:
                self._running = False
                log.error("source failed: %s", e)
                self.failed.emit(str(e))
                break
            if self._discard > 0:
                self._discard -= 1
                if self._discard == 0:
                    self.spectrum.reset()
                continue
            t0 = time.thread_time()  # CPU time of this thread, not GIL waits
            # overload check before the DC is taken out: share of samples at the ADC's limits
            # (every 4th sample is plenty and keeps the cost down)
            sub = iq[::4]
            if len(sub):
                pk = np.maximum(np.abs(sub.real), np.abs(sub.imag))
                self._clip = max(self._clip, float(np.count_nonzero(pk > CLIP_LEVEL)) / len(sub))
                self._peak = max(self._peak, float(pk.max()))
            iq = iq - iq.mean()  # DC offset removal (kills the RTL centre spike's DC part)
            if self.iq_rec.active:
                self.iq_rec.write_iq(iq)
            lin = self.spectrum(iq)
            nb = self.spectrum.noise_bin()
            binw = self.fs / self.spectrum.n
            enbw = self.spectrum.enbw

            for v in list(self.vfos.values()):
                rx = v.rx
                off = v.freq - self.center
                v.inband = abs(off) < self.fs / 2 - rx.bw / 2
                noise_band_db = 10 * np.log10(nb * max(rx.bw / binw, 1.0) / enbw + 1e-20)
                v.noise_db = noise_band_db
                if not v.inband:
                    v.buf = np.zeros((0, 2), np.float32)
                    rx.level_db = -150.0
                    rx.squelch_open = False
                    v.snr = 0.0
                    continue
                rx.squelch_db = noise_band_db + v.squelch_snr if v.squelch_snr > 0 else None
                rx.offset = off
                rx.tap = self.tap_kind if v.id == self.active else None
                try:
                    audio, level = rx.process(iq)
                except Exception as e:
                    log.exception("DSP error")
                    self.warning.emit(f"DSP error on one VFO (reset): {e}")
                    rx.reset()
                    continue
                v.snr = level - noise_band_db
                if v.decoder is not None and len(rx.last_raw) and rx.mode == "NFM":
                    try:
                        data = rx.last_disc if getattr(v.decoder, "raw_disc", False) else rx.last_raw
                        for pkt in v.decoder.process(data):
                            pkt["freq"] = v.freq
                            self.packet.emit(v.id, pkt)
                    except Exception as e:
                        log.exception("decoder error")
                        self.warning.emit(f"Decoder error (decoder turned off): {e}")
                        v.decoder = None
                if v.id == self.active:
                    self._afft_buf = np.concatenate((self._afft_buf, audio[:, 0]))[-4096:]
                    tb = rx.tap_buf
                    if rx.tap and tb is not None:
                        rx.tap_buf = None
                        if rx.tap_rate != self._tap_rate or (rx.mode, rx.tap) != self._tap_mode:
                            self._tap_buf = np.zeros(0, np.complex64)
                            self._tap_rate, self._tap_mode = rx.tap_rate, (rx.mode, rx.tap)
                        self._tap_buf = np.concatenate((self._tap_buf, tb.astype(np.complex64)))[-8192:]
                if not v.muted and v.volume > 0:
                    gl = min(1.0, 1.0 - v.pan) * v.volume
                    gr = min(1.0, 1.0 + v.pan) * v.volume
                    audio = audio * np.array([gl, gr], np.float32)
                else:
                    audio = np.zeros_like(audio)
                v.buf = np.concatenate((v.buf, audio))[-AUDIO_RATE:]

            live = [v for v in self.vfos.values() if v.inband]
            if live:
                n = min(len(v.buf) for v in live)
                mix = np.zeros((n, 2), np.float32)
                for v in live:
                    mix += v.buf[:n]
                    v.buf = v.buf[n:]
                if len(live) > 1:
                    np.clip(mix, -1.0, 1.0, out=mix)
                self.audio.write(mix)
                self.timeshift.write(mix)
                if self.udp is not None and self._udp_sock is not None:
                    self._send_udp(mix)
                gate_open = any(v.rx.squelch_open for v in live) if self.rec_gate else True
                if self.audio_rec.active and gate_open:
                    self.audio_rec.write_audio(mix)

            busy += time.thread_time() - t0
            span += len(iq) / self.fs
            if span >= 0.5:
                self.load = 0.5 * self.load + 0.5 * (busy / span)
                busy = span = 0.0
            now = time.monotonic()
            if now - last_emit >= 1.0 / self.fps:
                last_emit = now
                self._emit(lin, nb, src)

    def set_tap(self, kind):
        """Zoom view source: None (audio spectrum), "if" (the tuned channel) or "mpx" (WFM baseband)."""
        def fn():
            self.tap_kind = kind
            self._tap_buf = np.zeros(0, np.complex64)
            self._tap_mode = None
        self._do(fn)

    def _tap_fft(self):
        """Spectrum of the zoom tap: dict(kind, rate, khz, db, real) or None."""
        b, rate = self._tap_buf, self._tap_rate
        n = 4096 if rate > 100_000 else 2048
        if self.tap_kind is None or len(b) < n or not rate:
            return None
        x = b[-n:]
        if not hasattr(self, "_tap_win") or len(self._tap_win) != n:
            self._tap_win = np.blackman(n).astype(np.float32)
        real = self.tap_kind == "mpx"
        if real:
            F = np.fft.rfft(x.real * self._tap_win)
            khz = np.fft.rfftfreq(n, 1 / rate) / 1e3
        else:
            F = np.fft.fftshift(np.fft.fft(x * self._tap_win))
            khz = np.fft.fftshift(np.fft.fftfreq(n, 1 / rate)) / 1e3
        g = np.sum(self._tap_win) / 2
        db = (10 * np.log10(F.real ** 2 + F.imag ** 2 + 1e-20) - 20 * np.log10(g)).astype(np.float32)
        return dict(kind=self.tap_kind, rate=rate, khz=khz.astype(np.float32), db=db, real=real)

    def _audio_fft(self):
        b = self._afft_buf
        if len(b) < 2048:
            return None
        F = np.fft.rfft(b[-2048:] * self._afft_win)
        return (10 * np.log10(F.real ** 2 + F.imag ** 2 + 1e-12) - 2 * 10 * np.log10(1024)).astype(np.float32)

    def _emit(self, lin, nb, src):
        vfos = []
        for v in self.vfos.values():
            rx = v.rx
            vfos.append(dict(id=v.id, freq=v.freq, mode=rx.mode, bw=rx.bw, level=rx.level_db,
                             snr=v.snr, sq_open=rx.squelch_open, inband=v.inband,
                             stereo=rx.stereo and rx.mode == "WFM", rds=rx.rds_info(),
                             ctcss=rx.ctcss_tone if rx.mode == "NFM" else None))
        act = self.vfos[self.active]
        a = next(d for d in vfos if d["id"] == act.id)
        self.frame.emit(dict(
            lin=lin, enbw=self.spectrum.enbw, noise_bin=nb, center=self.center, fs=self.fs,
            vfo=a["freq"], level=a["level"], noise_db=getattr(act, "noise_db", -150.0), snr=a["snr"],
            sq_open=a["sq_open"], stereo=a["stereo"], mode=a["mode"], bw=a["bw"], rds=a["rds"],
            ctcss=a["ctcss"], afft=self._audio_fft(), tapfft=self._tap_fft(),
            active=act.id, vfos=vfos, seq=self.seq, latency=self.audio.latency_ms,
            dropped=src.dropped, load=self.load, src_status=src.status(),
            rec_audio=self.audio_rec.seconds if self.audio_rec.active else None,
            rec_iq=self.iq_rec.seconds if self.iq_rec.active else None,
            rec_iq_mb=self.iq_rec.total_bytes / 1e6 if self.iq_rec.active else 0.0,
            rec_iq_part=self.iq_rec.part if self.iq_rec.active else 0,
            clip=self._clip, overload=self._clip > OVERLOAD_SHARE, peak=self._peak,
        ))
        self._clip = 0.0
        self._peak = 0.0
