"""IQ sample sources: local RTL-SDR, rtl_tcp network server, IQ WAV file, and a built-in simulator.

All sources deliver complex64 blocks scaled to roughly +/-1.0 from read().
"""
from __future__ import annotations

import os
import queue
import re
import socket
import logging
import struct
import sys
import threading
import time

import numpy as np

# Standard R820T/R820T2/R828D gain table (dB) — used for rtl_tcp and as a fallback.
R820T_GAINS = [0.0, 0.9, 1.4, 2.7, 3.7, 7.7, 8.7, 12.5, 14.4, 15.7, 16.6, 19.7, 20.7, 22.9,
               25.4, 28.0, 29.7, 32.8, 33.8, 36.4, 37.2, 38.6, 40.2, 42.1, 43.4, 43.9, 44.5,
               48.0, 49.6]

_LUT = ((np.arange(256, dtype=np.float32) - 127.4) / 128.0)


def u8_to_iq(buf: bytes) -> np.ndarray:
    a = _LUT[np.frombuffer(buf, dtype=np.uint8)]
    return (a[0::2] + 1j * a[1::2]).astype(np.complex64)



log = logging.getLogger(__name__)
HF_LIMIT = 24e6           # below this the RTL tuner can't go: use direct sampling (HF)

class SourceWarning(Exception):
    """Something the user should know about, but the radio keeps running (e.g. reconnecting)."""


class SourceError(Exception):
    pass


def explain_rtlsdr_error(e, index=0):
    """Turn a librtlsdr/libusb error into advice the user can act on."""
    raw = str(e)
    low = raw.lower()
    win = sys.platform == "win32"
    if "no devices" in low or "device count" in low or ("index" in low and "not found" in low):
        lead = "No RTL-SDR dongle was found."
        tips = ["Check the dongle is plugged in (try another USB port or a different cable/extension)."]
        if win:
            tips.append("If it is plugged in, Windows may not have the WinUSB driver for it yet: run Zadig "
                        "(Start menu > Skywave SDR > RTL-SDR USB driver setup).")
    else:
        lead = f"The RTL-SDR dongle (device #{index}) was found but could not be opened."
        if win:
            tips = ["Most likely the WinUSB driver is not installed for this USB port. Run Zadig "
                    "(Start menu > Skywave SDR > RTL-SDR USB driver setup): Options > List All Devices > "
                    "'Bulk-In, Interface (Interface 0)' > WinUSB > Replace Driver. Each USB port needs this once.",
                    "Close any other program using the dongle (SDR#, SDR++, HDSDR, rtl_tcp, dump1090, "
                    "or a second copy of Skywave).",
                    "Unplug the dongle, wait 5 seconds, plug it back in and try again."]
        else:
            tips = ["Close any other program using the dongle (dump1090, rtl_tcp, gqrx, SDR++, another Skywave).",
                    "The DVB-T TV driver may have claimed it: sudo modprobe -r dvb_usb_rtl28xxu "
                    "(see the manual, section 3).",
                    "Permission denied? Install the Skywave .deb or the rtl-sdr package, then replug the dongle."]
    return lead + "\n\n" + "\n".join(f"• {t}" for t in tips) + \
        "\n\nYou can keep using Skywave with Radio > Source > Simulator meanwhile." + f"\n\nDetails: {raw}"


class Source:
    name = "source"
    tunable = True
    realtime = True
    retune_settle_s = 0.1      # data still arriving from the old frequency after a retune

    def status(self):
        """Extra text for the status bar (e.g. network health), or None."""
        return None

    def __init__(self):
        self.sample_rate = 2_400_000
        self.center_freq = 100_000_000
        self.gain = None  # None = auto
        self.ppm = 0
        self.bias_tee = False
        self.direct_sampling = 0
        self.q = queue.Queue(maxsize=96)
        self.dropped = 0

    def block_size(self):
        # ~30 blocks per second, multiple of 16384 bytes for librtlsdr
        n = int(self.sample_rate / 30)
        return max(16384, (n // 8192) * 8192)

    # lifecycle
    def open(self):
        pass

    def close(self):
        pass

    # control
    def set_sample_rate(self, fs):
        self.sample_rate = int(fs)

    def set_center_freq(self, f):
        self.center_freq = int(f)

    def set_gain(self, gain_db):
        self.gain = gain_db

    def set_ppm(self, ppm):
        self.ppm = int(ppm)

    def set_bias_tee(self, on):
        """Power for an LNA / active antenna on the antenna socket (where the hardware has it)."""
        self.bias_tee = bool(on)

    def gains(self):
        return R820T_GAINS

    def _put(self, item):
        try:
            self.q.put_nowait(item)
        except queue.Full:
            self.dropped += 1
            try:
                self.q.get_nowait()
            except queue.Empty:
                pass
            self.q.put_nowait(item)

    def flush(self):
        try:
            while True:
                self.q.get_nowait()
        except queue.Empty:
            pass

    def read(self, timeout=0.5):
        item = self.q.get(timeout=timeout)
        if isinstance(item, Exception):
            raise item
        if isinstance(item, (bytes, bytearray)):
            return u8_to_iq(item)
        return item


# ---------------------------------------------------------------------------
class RtlSdrSource(Source):
    """Local USB RTL-SDR dongle via pyrtlsdr (librtlsdr), read asynchronously."""
    name = "RTL-SDR (USB)"

    def __init__(self, device_index=0, bias_tee=False):
        super().__init__()
        self.device_index = device_index
        self.bias_tee = bias_tee
        self.sdr = None
        self._thread = None
        self._lock = threading.Lock()
        self.direct_sampling = 0       # 0 = normal tuner, 2 = Q-branch direct sampling (HF)

    def _set_direct_sampling_for(self, f):
        """Below 24 MHz the R820T/R860 tuner can't go; dongles with an HF input on the Q branch
        (RTL-SDR Blog V3) are switched to direct sampling there, and back above 24 MHz."""
        want = 2 if f < HF_LIMIT else 0
        if want == self.direct_sampling:
            return
        try:
            self.sdr.set_direct_sampling(want)
            self.direct_sampling = want
            if want == 0:
                self._apply_gain()          # the tuner was idle while direct sampling
        except Exception as e:
            log.warning("direct sampling %s failed: %s", want, e)

    def open(self):
        try:
            from rtlsdr import RtlSdr
        except Exception as e:  # pragma: no cover - depends on system lib
            raise SourceError(
                "The RTL-SDR driver library (librtlsdr) could not be loaded.\n\n"
                + ("Reinstall Skywave, or if running from source: pip install \"pyrtlsdr[lib]\""
                   if sys.platform == "win32" else
                   "Install it with:  sudo apt install librtlsdr0\n(or reinstall the Skywave .deb)")
                + f"\n\nDetails: {e}")
        try:
            self.sdr = RtlSdr(device_index=self.device_index)
            self.sdr.sample_rate = self.sample_rate
            self._set_direct_sampling_for(self.center_freq)
            self.sdr.center_freq = self.center_freq
            self._apply_gain()
            if self.ppm:
                try:
                    self.sdr.freq_correction = self.ppm
                except Exception:
                    pass
            if self.bias_tee:
                try:
                    self.sdr.set_bias_tee(True)
                except Exception as e:
                    log.warning("bias tee on failed: %s", e)
        except Exception as e:
            if self.sdr is not None:
                try:
                    self.sdr.close()
                except Exception:
                    pass
                self.sdr = None
            raise SourceError(explain_rtlsdr_error(e, self.device_index))
        self._thread = threading.Thread(target=self._reader, daemon=True, name="rtlsdr-reader")
        self._thread.start()

    def _reader(self):
        try:
            self.sdr.read_bytes_async(lambda buf, ctx: self._put(bytes(buf)), self.block_size() * 2)
        except Exception as e:
            self._put(SourceError(f"RTL-SDR read failed: {e}"))

    def close(self):
        if self.sdr is not None:
            try:
                self.sdr.cancel_read_async()
            except Exception:
                pass
            if self._thread:
                self._thread.join(timeout=2)
            try:
                self.sdr.close()
            except Exception:
                pass
        self.sdr = None

    def set_center_freq(self, f):
        super().set_center_freq(f)
        if self.sdr is not None:
            with self._lock:
                self._set_direct_sampling_for(f)
                self.sdr.center_freq = int(f)

    def set_sample_rate(self, fs):
        super().set_sample_rate(fs)
        if self.sdr is not None:
            with self._lock:
                self.sdr.sample_rate = int(fs)

    def set_bias_tee(self, on):
        super().set_bias_tee(on)
        if self.sdr is not None:
            with self._lock:
                try:
                    self.sdr.set_bias_tee(bool(on))
                except Exception as e:
                    log.warning("bias tee %s failed: %s", on, e)

    def _apply_gain(self):
        if self.sdr is None:
            return
        if self.gain is None:
            self.sdr.gain = "auto"
        else:
            self.sdr.gain = float(self.gain)

    def set_gain(self, gain_db):
        super().set_gain(gain_db)
        with self._lock:
            self._apply_gain()

    def set_ppm(self, ppm):
        super().set_ppm(ppm)
        if self.sdr is not None and ppm:
            with self._lock:
                try:
                    self.sdr.freq_correction = int(ppm)
                except Exception:
                    pass

    def gains(self):
        if self.sdr is not None:
            try:
                g = [x / 10 if x > 100 else x for x in self.sdr.valid_gains_db]
                if g:
                    return sorted(g)
            except Exception:
                pass
        return R820T_GAINS


# ---------------------------------------------------------------------------
class RtlTcpSource(Source):
    """Network client for rtl_tcp (run `rtl_tcp -a <LAN IP>` on the machine with the dongle).

    Over Wi-Fi the stream (2 bytes per sample: 4.8 MB/s at 2.4 Msps) often arrives in bursts.
    This client keeps at most about half a second of backlog (dropping the oldest data rather
    than falling further and further behind), measures how much of the stream is actually
    arriving, and reconnects by itself if the link drops.
    """
    name = "rtl_tcp (network)"
    retune_settle_s = 0.25     # socket + server buffers still hold old-frequency samples

    CMD_FREQ, CMD_RATE, CMD_GAIN_MODE, CMD_GAIN, CMD_PPM, CMD_AGC = 1, 2, 3, 4, 5, 8
    CMD_DIRECT_SAMPLING, CMD_BIAS_TEE = 9, 14
    MAX_BACKLOG_S = 0.5
    RECV_TIMEOUT_S = 4.0
    RECONNECT_FOR_S = 60.0

    def __init__(self, host="127.0.0.1", port=1234):
        super().__init__()
        self.host = host
        self.port = int(port)
        self.sock = None
        self._thread = None
        self._run = False
        self._lock = threading.Lock()
        self.tuner = None
        self.q = queue.Queue(maxsize=max(4, int(self.MAX_BACKLOG_S * 30)))
        self.reconnects = 0
        self._rx_bytes = 0
        self._rx_t0 = time.monotonic()
        self.rx_ratio = 1.0          # share of the expected data rate actually arriving (5 s average)
        self._slow_since = None
        self._warned_slow = -1e9         # monotonic() counts from boot: 0 would mean "warned at boot"

    # ---------------------------------------------------------------- connection
    def _connect(self, timeout=5):
        try:
            sock = socket.create_connection((self.host, self.port), timeout=timeout)
        except OSError as e:
            raise SourceError(f"Could not connect to rtl_tcp at {self.host}:{self.port}: {e}\n\n"
                              "Start it on the remote machine with:  rtl_tcp -a <that machine's LAN IP>\n"
                              "(rtl_tcp has no password — use it only on your home network.)")
        sock.settimeout(self.RECV_TIMEOUT_S)
        try:
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 1024 * 1024)
        except OSError:
            pass
        with self._lock:
            self.sock = sock
        hdr = self._recv_exact(12)
        if hdr[:4] != b"RTL0":
            raise SourceError("Server did not answer with an rtl_tcp header")
        self.tuner, _ngains = struct.unpack(">II", hdr[4:12])
        self._cmd(self.CMD_RATE, self.sample_rate)
        self.direct_sampling = 2 if self.center_freq < HF_LIMIT else 0
        self._cmd(self.CMD_DIRECT_SAMPLING, self.direct_sampling)
        if self.bias_tee:
            self._cmd(self.CMD_BIAS_TEE, 1)
        self._cmd(self.CMD_FREQ, self.center_freq)
        self._send_gain()
        if self.ppm:
            self._cmd(self.CMD_PPM, self.ppm)

    def open(self):
        self._connect()
        self._run = True
        self._rx_t0 = time.monotonic()
        self._thread = threading.Thread(target=self._reader, daemon=True, name="rtltcp-reader")
        self._thread.start()

    def _recv_exact(self, n):
        buf = bytearray()
        while len(buf) < n:
            chunk = self.sock.recv(n - len(buf))
            if not chunk:
                raise SourceError("rtl_tcp connection closed")
            buf += chunk
        return bytes(buf)

    def _reader(self):
        while self._run:
            try:
                while self._run:
                    data = self._recv_exact(self.block_size() * 2)
                    self._count(len(data))
                    self._put(data)
            except Exception as e:
                if not self._run:
                    return
                self._put(SourceWarning(f"rtl_tcp: connection lost ({e}) — reconnecting…"))
                if not self._reconnect():
                    self._put(SourceError(f"rtl_tcp: lost the connection to {self.host}:{self.port} and "
                                          f"could not reconnect for {self.RECONNECT_FOR_S:.0f} s ({e}).\n\n"
                                          "Check that rtl_tcp is still running on the other machine."))
                    return
                self.reconnects += 1
                self._put(SourceWarning("rtl_tcp: reconnected"))

    def _reconnect(self):
        t_end = time.monotonic() + self.RECONNECT_FOR_S
        while self._run and time.monotonic() < t_end:
            self._close_sock()
            try:
                self._connect(timeout=3)
                self.flush()
                return True
            except Exception:
                time.sleep(2)
        return False

    def _close_sock(self):
        with self._lock:
            sock, self.sock = self.sock, None
        if sock is not None:
            try:
                sock.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
            sock.close()

    # ---------------------------------------------------------------- network health
    def _count(self, n):
        self._rx_bytes += n
        now = time.monotonic()
        dt = now - self._rx_t0
        if dt >= 1.0:
            ratio = self._rx_bytes / (2.0 * self.sample_rate * dt)
            self.rx_ratio = 0.8 * self.rx_ratio + 0.2 * min(ratio, 1.5)
            self._rx_bytes = 0
            self._rx_t0 = now
            if self.rx_ratio < 0.92:
                self._slow_since = self._slow_since or now
                if now - self._slow_since > 5 and now - self._warned_slow > 120:
                    self._warned_slow = now
                    self._put(SourceWarning(
                        f"rtl_tcp can't keep up at {self.sample_rate/1e6:.3g} Msps — only "
                        f"{self.rx_ratio*100:.0f}% of the data is arriving. Over Wi-Fi choose "
                        "1.024 Msps in the Radio tab."))
            else:
                self._slow_since = None

    def status(self):
        backlog = self.q.qsize() / 30.0
        txt = f"network {min(self.rx_ratio, 1.0)*100:.0f}% · backlog {backlog:.1f} s"
        if self.reconnects:
            txt += f" · reconnected {self.reconnects}×"
        return txt

    # ---------------------------------------------------------------- control
    def _cmd(self, cmd, value):
        with self._lock:
            if self.sock is None:
                return
            try:
                self.sock.sendall(struct.pack(">Bi", cmd, int(value)))
            except OSError:
                pass            # the reader notices the broken link and reconnects

    def _send_gain(self):
        if self.gain is None:
            self._cmd(self.CMD_GAIN_MODE, 0)
        else:
            self._cmd(self.CMD_GAIN_MODE, 1)
            self._cmd(self.CMD_GAIN, int(round(self.gain * 10)))

    def close(self):
        self._run = False
        self._close_sock()
        if self._thread:
            self._thread.join(timeout=2)

    def set_center_freq(self, f):
        super().set_center_freq(f)
        want = 2 if f < HF_LIMIT else 0          # HF via direct sampling on the remote dongle
        if want != getattr(self, "direct_sampling", 0):
            self.direct_sampling = want
            self._cmd(self.CMD_DIRECT_SAMPLING, want)
        self._cmd(self.CMD_FREQ, f)

    def set_bias_tee(self, on):
        super().set_bias_tee(on)
        self._cmd(self.CMD_BIAS_TEE, 1 if on else 0)

    def set_sample_rate(self, fs):
        super().set_sample_rate(fs)
        self._cmd(self.CMD_RATE, fs)

    def set_gain(self, gain_db):
        super().set_gain(gain_db)
        self._send_gain()

    def set_ppm(self, ppm):
        super().set_ppm(ppm)
        self._cmd(self.CMD_PPM, ppm)


# ---------------------------------------------------------------------------
class _Paced(Source):
    """Base for sources that synthesise/replay data and must pace themselves in real time."""

    def __init__(self):
        super().__init__()
        self._thread = None
        self._run = False

    def open(self):
        self._run = True
        self._thread = threading.Thread(target=self._loop, daemon=True, name=f"{self.name}-pacer")
        self._thread.start()

    def close(self):
        self._run = False
        if self._thread:
            self._thread.join(timeout=2)

    def _loop(self):
        t0 = time.monotonic()
        sent = 0
        while self._run:
            fs = self.sample_rate
            n = self.block_size()
            due = t0 + sent / fs
            delay = due - time.monotonic()
            if delay > 0:
                time.sleep(delay)
            elif delay < -0.5:  # fell behind: resync instead of bursting
                t0 = time.monotonic()
                sent = 0
            try:
                blk = self._generate(n)
            except Exception as e:
                self._put(SourceError(str(e)))
                return
            if blk is None:
                return
            self._put(blk)
            sent += n
            if fs != self.sample_rate:
                t0, sent = time.monotonic(), 0

    def _generate(self, n):
        raise NotImplementedError


class IQFileSource(_Paced):
    """Replays a 2-channel IQ WAV (uint8, int16 or float32). Center frequency is taken
    from the filename when it contains e.g. '_162550000Hz' or '162.55MHz'."""
    name = "IQ file"
    tunable = False

    def __init__(self, path, center_hint=None, loop=True):
        super().__init__()
        self.path = path
        self.loop = loop
        if is_audio_recording(path):
            raise SourceError("This is an audio recording, not an IQ recording, so it can't be tuned.\n"
                              "Play it from the Record tab (▶ Play) or in your media player.")
        from scipy.io import wavfile
        fs, data = wavfile.read(path, mmap=True)
        if data.ndim != 2 or data.shape[1] != 2:
            raise SourceError("IQ file must be a 2-channel (I/Q) WAV")
        self.file_rate = int(fs)
        self.data = data
        self.pos = 0
        self.sample_rate = self.file_rate
        if data.dtype == np.uint8:
            self._scale, self._off = 1 / 128.0, 127.5
        elif data.dtype == np.int16:
            self._scale, self._off = 1 / 32768.0, 0.0
        elif data.dtype == np.int32:
            self._scale, self._off = 1 / 2147483648.0, 0.0
        else:
            self._scale, self._off = 1.0, 0.0
        self.center_freq = center_hint or guess_center_from_name(path) or 100_000_000

    def set_sample_rate(self, fs):
        pass  # fixed by file

    def set_center_freq(self, f):
        pass  # fixed by file

    def _generate(self, n):
        if self.pos + n > len(self.data):
            if not self.loop:
                return None
            self.pos = 0
        d = np.asarray(self.data[self.pos:self.pos + n], dtype=np.float32)
        self.pos += n
        d = (d - self._off) * self._scale
        return (d[:, 0] + 1j * d[:, 1]).astype(np.complex64)


_AUDIO_NAME = re.compile(r"^(AUDIO|SCAN|REPLAY)_\d+(\.\d+)?MHz_(WFM|NFM|AM|USB|LSB|CW)_", re.I)


def is_audio_recording(path):
    """True for Skywave's own audio recordings (AUDIO_/SCAN_/REPLAY_…MHz_<mode>_…wav).
    They are 2-channel WAVs too, but stereo sound, not I/Q."""
    return bool(_AUDIO_NAME.match(os.path.basename(path)))


def wav_info(path):
    """(sample rate, channels) of a WAV file, or None if it can't be read."""
    try:
        from scipy.io import wavfile
        fs, data = wavfile.read(path, mmap=True)
        return int(fs), (1 if data.ndim == 1 else data.shape[1])
    except Exception:
        return None


def guess_center_from_name(path):
    name = os.path.basename(path)
    m = re.search(r"(\d+(?:\.\d+)?)\s*([kKmMgG]?)Hz", name)
    if not m:
        return None
    v = float(m.group(1))
    mult = {"": 1, "k": 1e3, "K": 1e3, "m": 1e6, "M": 1e6, "g": 1e9, "G": 1e9}[m.group(2)]
    return int(v * mult)


# ---------------------------------------------------------------------------
class SimulatorSource(_Paced):
    """Synthetic band with a handful of stations, for trying the app without hardware."""
    name = "Simulator"

    def __init__(self):
        super().__init__()
        self.rng = np.random.default_rng(1)
        self.t = 0.0
        self.noise = 10 ** (-58 / 20)  # per-sample noise amplitude
        self.phases = {}
        # (freq, kind, amplitude, params)
        from .rds import encode_groups, biphase_symbols, callsign_to_pi
        self.rds_syms = biphase_symbols(encode_groups(callsign_to_pi("KSKY"), "SKYWAVE",
                                                      "Skywave SDR - simulated RadioText test", pty=10))
        self.aprs_cycle = -1
        self.aprs_tones = self._aprs_frame(0, 0.0)
        self.aprs_phase = 0.0
        self.stations = [
            (99_100_000, "wfm_stereo", 0.12, {}),
            (101_300_000, "wfm_mono", 0.05, {}),
            (97_500_000, "wfm_mono", 0.01, {}),
            (119_250_000, "am_voice", 0.03, {"period": 9, "duty": 0.45}),
            (121_500_000, "am_tone", 0.01, {}),
            (144_200_000, "usb_tone", 0.01, {}),
            (144_280_000, "cw", 0.02, {}),
            (144_390_000, "nfm_aprs", 0.03, {}),
            (146_520_000, "nfm_voice", 0.04, {"period": 14, "duty": 0.35, "ctcss": 100.0}),
            (156_800_000, "nfm_voice", 0.03, {"period": 11, "duty": 0.3}),
            (162_400_000, "nfm_voice", 0.02, {"period": 1, "duty": 1.0}),
            (162_550_000, "nfm_voice", 0.05, {"period": 1, "duty": 1.0}),
            (462_562_500, "nfm_voice", 0.05, {"period": 8, "duty": 0.4, "ctcss": 141.3}),
            (462_675_000, "nfm_voice", 0.02, {"period": 13, "duty": 0.25}),
        ]

    def _aprs_frame(self, k, t):
        """Rotating set of simulated APRS stations (all position formats, a few of them moving)."""
        import math
        from .aprs import enc_compressed, enc_mic_e, enc_uncompressed
        from .packet import afsk_tones, ax25_frame, frame_bits
        kind = k % 7
        mins = t / 60.0
        if kind == 0:   # car heading east along a road, uncompressed + course/speed
            lat, lon = 34.020 + 0.002 * math.sin(mins), -118.300 + 0.010 * mins
            fr = ax25_frame("KD6SIM-9", "APRS", ["WIDE1-1", "WIDE2-1"],
                            "!" + enc_uncompressed(lat, lon, "/", ">") + "090/035/A=000310 Skywave sim car")
        elif kind == 1:  # Mic-E handheld/mobile heading north-west
            lat, lon = 34.000 + 0.006 * mins, -118.200 - 0.006 * mins
            dest, info = enc_mic_e(lat, lon, 30, 315, "/", "k")
            fr = ax25_frame("KD6MIC-7", dest, ["WIDE1-1"], info + "]Mic-E truck=")
        elif kind == 2:  # compressed tracker circling
            a = mins * 0.8
            lat, lon = 34.080 + 0.015 * math.sin(a), -118.250 + 0.018 * math.cos(a)
            fr = ax25_frame("KD6TRK-12", "APDR16", ["WIDE1-1"],
                            "=" + enc_compressed(lat, lon, "/", "b", (math.degrees(a) + 180) % 360, 9) + "Bike tracker")
        elif kind == 3:
            fr = ax25_frame("KD6HOM", "APRS", ["WIDE2-1"], "=" + enc_uncompressed(34.050, -118.330, "/", "-") + "Home station")
        elif kind == 4:
            fr = ax25_frame("MTSIM", "APN383", ["WIDE2-1"],
                            "!" + enc_uncompressed(34.226, -118.066, "/", "#") + "PHG7530 Mountaintop digipeater")
        elif kind == 5:
            fr = ax25_frame("KD6WX", "APRS", [], "@111530z" + enc_uncompressed(34.110, -118.150, "/", "_")
                            + "270/006g012t064r000h52b10142 Simulated weather")
        else:
            fr = ax25_frame("KD6HOM", "APRS", ["WIDE2-1"],
                            ";FIELDDAY *111530z" + enc_uncompressed(34.140, -118.390, "/", ";") + "Field Day site")
        return afsk_tones(frame_bits(fr))

    def _voice(self, t, seed):
        # buzzy 'voice': harmonics of a wandering pitch, chopped into syllables
        pitch = 140 + 40 * np.sin(2 * np.pi * 0.7 * t + seed)
        ph = 2 * np.pi * np.cumsum(pitch) / self.sample_rate + seed * 10 + self.t * 0
        v = np.zeros_like(t)
        for k, a in ((1, 1.0), (2, 0.6), (3, 0.4), (5, 0.25), (7, 0.15)):
            v += a * np.sin(k * ph)
        syll = 0.5 + 0.5 * np.sin(2 * np.pi * 3.1 * t + seed) ** 2
        return 0.35 * v * syll

    def _generate(self, n):
        fs = self.sample_rate
        t = self.t + np.arange(n) / fs
        x = (self.rng.standard_normal(n) + 1j * self.rng.standard_normal(n)).astype(np.complex64)
        x *= np.float32(self.noise / np.sqrt(2))
        for i, (f, kind, amp, p) in enumerate(self.stations):
            off = f - self.center_freq
            if abs(off) > fs / 2 * 0.95:
                continue
            if kind == "nfm_aprs":
                cyc = int(self.t // 6.0)
                if cyc != self.aprs_cycle:
                    self.aprs_cycle = cyc
                    self.aprs_tones = self._aprs_frame(cyc, self.t)
                if (self.t % 6.0) > len(self.aprs_tones) / 1200 + 0.05:
                    continue
            if "period" in p:
                cyc = (self.t / p["period"] + i * 0.37) % 1.0
                if cyc > p["duty"]:
                    continue
            if kind.startswith("wfm"):
                if kind == "wfm_stereo":
                    left = 0.5 * np.sin(2 * np.pi * 440 * t)
                    right = 0.5 * np.sin(2 * np.pi * 1000 * t)
                    pil = 2 * np.pi * 19_000 * t
                    mpx = 0.45 * (left + right) + 0.1 * np.sin(pil) + 0.45 * (left - right) * np.sin(2 * pil)
                    bp = t * 1187.5
                    k = np.floor(bp).astype(np.int64)
                    half = np.where(bp - k < 0.5, 1.0, -1.0)
                    sym = self.rds_syms[k % len(self.rds_syms)]
                    mpx = mpx + 0.04 * sym * half * np.sin(3 * pil + 0.7)
                else:
                    mpx = 0.8 * self._voice(t, i) + 0.2 * np.sin(2 * np.pi * 600 * t)
                dev = 75_000 * mpx
                inst = off + dev
            elif kind == "nfm_aprs":
                tp = (t - np.floor(t / 6.0) * 6.0)          # seconds into the 6 s cycle
                bit = np.minimum((tp * 1200).astype(np.int64), len(self.aprs_tones) - 1)
                f_a = self.aprs_tones[bit]
                aph = self.aprs_phase + 2 * np.pi * np.cumsum(f_a) / fs
                self.aprs_phase = float(aph[-1] % (2 * np.pi))
                inst = off + 3_000 * np.sin(aph)
            elif kind.startswith("nfm"):
                m = self._voice(t, i)
                if "ctcss" in p:
                    m = m + 0.15 * np.sin(2 * np.pi * p["ctcss"] * t)
                inst = off + 3_000 * m
            else:
                inst = None
            if inst is not None:
                ph0 = self.phases.get(i, 0.0)
                ph = ph0 + 2 * np.pi * np.cumsum(inst) / fs
                self.phases[i] = float(ph[-1] % (2 * np.pi))
                x += (amp * np.exp(1j * ph)).astype(np.complex64)
                continue
            carrier = np.exp(2j * np.pi * off * t)
            if kind == "am_voice":
                env = 1 + 0.8 * self._voice(t, i) / 0.6
            elif kind == "am_tone":
                env = 1 + 0.7 * np.sin(2 * np.pi * 800 * t)
            elif kind == "usb_tone":
                carrier = np.exp(2j * np.pi * (off + 1_000) * t)
                env = 1.0
            elif kind == "cw":
                key = (np.floor(t * 8) % 4) < 2  # simple dit-dah rhythm
                env = key.astype(np.float32)
            else:
                env = 1.0
            x += (amp * env * carrier).astype(np.complex64)
        self.t += n / fs
        return x
