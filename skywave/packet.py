"""AFSK1200 / AX.25 / APRS packet decoder (plus an encoder for the simulator and tests).

  NFM audio 48 kHz -> mark(1200)/space(2200) quadrature correlators -> soft bit stream
  -> bit timing from transition histogram -> NRZI -> HDLC flags / bit-unstuffing
  -> CRC-16/X.25 check -> AX.25 addresses -> APRS (TNC2 text + basic position parsing)
"""
from __future__ import annotations

import re
import time

from .aprs import parse_aprs

import numpy as np
from scipy import signal

BAUD = 1200
MARK, SPACE = 1200.0, 2200.0


def crc_x25(data: bytes) -> int:
    crc = 0xFFFF
    for b in data:
        crc ^= b
        for _ in range(8):
            crc = (crc >> 1) ^ 0x8408 if crc & 1 else crc >> 1
    return crc ^ 0xFFFF


# ---------------------------------------------------------------------------- AX.25 / APRS
def _addr(raw):
    call = "".join(chr(c >> 1) for c in raw[:6]).strip()
    ssid = (raw[6] >> 1) & 0x0F
    return call + (f"-{ssid}" if ssid else ""), bool(raw[6] & 0x80), bool(raw[6] & 0x01)


def parse_ax25(frame: bytes):
    """frame without FCS -> dict or None."""
    if len(frame) < 16:
        return None
    addrs = []
    i = 0
    while i + 7 <= len(frame):
        call, hbit, last = _addr(frame[i:i + 7])
        addrs.append((call, hbit))
        i += 7
        if last:
            break
    else:
        return None
    if len(addrs) < 2 or i + 2 > len(frame):
        return None
    if not all(re.fullmatch(r"[A-Z0-9]{1,6}(-\d{1,2})?", a[0]) for a in addrs):
        return None
    dest, src = addrs[0][0], addrs[1][0]
    path = [a + ("*" if h else "") for a, h in addrs[2:]]
    ctrl, pid = frame[i], frame[i + 1]
    info = frame[i + 2:].decode("latin-1", errors="replace")
    pkt = dict(src=src, dest=dest, path=path, info=info, ctrl=ctrl, pid=pid,
               tnc2=f"{src}>{dest}{''.join(',' + p for p in path)}:{info}")
    pkt.update(parse_aprs(info, dest))
    return pkt


# ---------------------------------------------------------------------------- demodulator
class AfskDecoder:
    def __init__(self, rate=48_000):
        self.rate = rate
        self.spb = rate / BAUD                               # 40 samples per bit
        n = int(round(self.spb))
        t = np.arange(n) / rate
        self.km = np.exp(-2j * np.pi * MARK * t).astype(np.complex64)
        self.ks = np.exp(-2j * np.pi * SPACE * t).astype(np.complex64)
        self.bp = signal.firwin(101, [900, 2500], pass_zero=False, fs=rate).astype(np.float32)
        self.lp = signal.firwin(31, 1100, fs=rate).astype(np.float32)
        self.nbins = 20
        self.reset()

    def reset(self):
        self.hist_in = np.zeros(len(self.bp) - 1 + len(self.km) - 1, np.float32)
        self.lp_hist = np.zeros(len(self.lp) - 1, np.float32)
        self.n = 0
        self.thist = np.zeros(self.nbins)
        self.last_idx = None
        self.prev_level = 0
        self.ones = 0
        self.bits = []
        self.in_frame = False
        self.shift = 0
        self.packets = 0
        self.crc_errors = 0

    def process(self, audio):
        """audio: mono float32 @ 48 kHz. Returns a list of decoded packets (dicts)."""
        if len(audio) == 0:
            return []
        buf = np.concatenate((self.hist_in, audio.astype(np.float32)))
        keep = len(self.bp) - 1 + len(self.km) - 1
        self.hist_in = buf[-keep:]
        x = signal.oaconvolve(buf, self.bp, mode="valid")
        cm = np.abs(signal.oaconvolve(x, self.km, mode="valid"))
        cs = np.abs(signal.oaconvolve(x, self.ks, mode="valid"))
        d = (cm - cs).astype(np.float32)                    # >0 mark, <0 space
        dd = np.concatenate((self.lp_hist, d))
        self.lp_hist = dd[-(len(self.lp) - 1):]
        d = signal.oaconvolve(dd, self.lp, mode="valid").astype(np.float32)
        n_abs = self.n + np.arange(len(d))
        self.n += len(d)
        # bit timing: transitions cluster at bit boundaries; sample half a bit later
        sgn = d > 0
        trans = np.nonzero(sgn[1:] != sgn[:-1])[0] + 1
        if len(trans):
            ph = ((n_abs[trans] / self.spb) % 1.0 * self.nbins).astype(int) % self.nbins
            self.thist = 0.995 * self.thist + np.bincount(ph, minlength=self.nbins)
        boundary = (np.argmax(self.thist) + 0.5) / self.nbins
        pos = n_abs / self.spb - boundary - 0.5
        idx = np.floor(pos).astype(np.int64)
        if self.last_idx is None:
            self.last_idx = idx[0]
        prev = np.concatenate(([self.last_idx], idx[:-1]))
        take = np.nonzero(idx != prev)[0]
        self.last_idx = idx[-1]
        out = []
        for lvl in sgn[take]:
            lvl = int(lvl)
            bit = 1 if lvl == self.prev_level else 0        # NRZI: no change = 1
            self.prev_level = lvl
            pkt = self._hdlc(bit)
            if pkt:
                out.append(pkt)
        return out

    def _hdlc(self, bit):
        self.shift = ((self.shift << 1) | bit) & 0xFF
        if self.shift == 0x7E:                              # flag 01111110 (seen MSB-first in shift)
            res = None
            if self.in_frame and len(self.bits) >= 7 * 8 + 16:
                res = self._finish()
            self.in_frame = True
            self.bits = []
            self.ones = 0
            return res
        if not self.in_frame:
            return None
        if bit == 1:
            self.ones += 1
            if self.ones > 6:                               # abort
                self.in_frame = False
                return None
            self.bits.append(1)
        else:
            if self.ones == 5:                              # stuffed zero
                self.ones = 0
                return None
            self.ones = 0
            self.bits.append(0)
        if len(self.bits) > 8 * 400:
            self.in_frame = False
        return None

    def _finish(self):
        bits = self.bits[:-7]                               # drop the 7 bits of the closing flag seen so far
        nbytes = len(bits) // 8
        if nbytes < 18:
            return None
        data = bytes(sum(bits[i * 8 + k] << k for k in range(8)) for i in range(nbytes))
        body, fcs = data[:-2], data[-2] | (data[-1] << 8)
        if crc_x25(body) != fcs:
            self.crc_errors += 1
            return None
        pkt = parse_ax25(body)
        if pkt:
            self.packets += 1
            pkt["time"] = time.time()
        return pkt


# ---------------------------------------------------------------------------- encoder
def _enc_addr(call, last=False, hbit=False):
    c, _, ssid = call.partition("-")
    raw = [ord(ch) << 1 for ch in c.upper().ljust(6)[:6]]
    raw.append(0x60 | ((int(ssid or 0) & 0x0F) << 1) | (0x80 if hbit else 0) | (1 if last else 0))
    return bytes(raw)


def ax25_frame(src, dest, path, info):
    addrs = [dest, src] + list(path)
    body = b"".join(_enc_addr(a, i == len(addrs) - 1) for i, a in enumerate(addrs))
    body += b"\x03\xf0" + info.encode("latin-1")
    fcs = crc_x25(body)
    return body + bytes([fcs & 0xFF, fcs >> 8])


def frame_bits(frame, preamble_flags=40, tail_flags=4):
    flag = [0, 1, 1, 1, 1, 1, 1, 0]
    bits = flag * preamble_flags
    ones = 0
    for byte in frame:
        for k in range(8):
            b = (byte >> k) & 1
            bits.append(b)
            if b:
                ones += 1
                if ones == 5:
                    bits.append(0)
                    ones = 0
            else:
                ones = 0
    bits += flag * tail_flags
    # NRZI: 0 = toggle, 1 = keep
    level, out = 1, []
    for b in bits:
        if b == 0:
            level ^= 1
        out.append(level)
    return np.array(out, np.int8)


def afsk_tones(levels):
    """Per-bit tone frequency (Hz) for NRZI levels (1 = mark)."""
    return np.where(levels == 1, MARK, SPACE)
