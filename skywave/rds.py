"""RDS / RBDS decoder (and a tiny encoder used by the simulator and tests).

Input: the FM multiplex at 240 kHz plus the analytic 19 kHz pilot from the stereo decoder.
The 57 kHz RDS carrier is locked to the 3rd pilot harmonic, so cubing the unit pilot phasor
gives a coherent carrier for free — no separate PLL needed.

  MPX * conj(pilot^3) -> LPF 2.4 kHz /10 -> 24 kHz complex -> phase de-rotate -> biphase
  matched filter -> bit timing (phase histogram) -> differential decode -> block sync
  (CRC-10 + offset words) -> groups 0A/0B (station name), 2A/2B (RadioText), PTY, PI.
"""
from __future__ import annotations

import numpy as np
from scipy import signal

BIT_RATE = 1187.5
POLY = 0x5B9  # x^10 + x^8 + x^7 + x^5 + x^4 + x^3 + 1
OFFSETS = {"A": 0x0FC, "B": 0x198, "C": 0x168, "Cp": 0x350, "D": 0x1B4}
ORDER = ["A", "B", "C", "D"]

# RBDS (North America) programme types
PTY_RBDS = ["None", "News", "Information", "Sports", "Talk", "Rock", "Classic Rock", "Adult Hits",
            "Soft Rock", "Top 40", "Country", "Oldies", "Soft", "Nostalgia", "Jazz", "Classical",
            "Rhythm & Blues", "Soft R&B", "Language", "Religious Music", "Religious Talk", "Personality",
            "Public", "College", "", "", "", "", "", "Weather", "Emergency Test", "Emergency"]


def crc10(data16):
    reg = data16 << 10
    for i in range(25, 9, -1):
        if reg & (1 << i):
            reg ^= POLY << (i - 10)
    return reg & 0x3FF


def pi_to_callsign(pi):
    """US RBDS: decode a PI code into K/W call letters where the standard mapping applies."""
    if 4096 <= pi <= 21671:
        n, first = pi - 4096, "K"
    elif 21672 <= pi <= 39247:
        n, first = pi - 21672, "W"
    else:
        return None
    return first + chr(65 + n // 676) + chr(65 + (n % 676) // 26) + chr(65 + n % 26)


def callsign_to_pi(call):
    call = call.upper()
    base = 4096 if call[0] == "K" else 21672
    a, b, c = (ord(ch) - 65 for ch in call[1:4])
    return base + a * 676 + b * 26 + c


def _clean(ch):
    return chr(ch) if 32 <= ch < 127 else " "


class RdsDecoder:
    def __init__(self, fs=240_000):
        self.fs = fs
        self.dec = 10
        self.rate = fs / self.dec                # 24 kHz
        self.spb = self.rate / BIT_RATE           # ~20.21 samples per bit
        self.lpf = signal.firwin(161, 2_400, fs=fs).astype(np.float32)
        half = int(round(self.spb / 2))
        self.mf = np.concatenate((np.ones(half), -np.ones(half))).astype(np.float32)
        self.nbins = 24
        self.reset()

    def reset(self):
        self._zi_hist = np.zeros(len(self.lpf) - 1, np.complex64)
        self._phase = 0
        self._mf_hist = np.zeros(len(self.mf) - 1, np.float32)
        self._n = 0                               # absolute sample counter at 24 kHz
        self._hist = np.zeros(self.nbins)
        self._rot = 0j
        self._last_bitidx = None
        self._prev_sym = 0
        self._reg = 0
        self._nbits = 0
        self.synced = False
        self._expect = 0
        self._bits_in_block = 0
        self._bad = 0
        self._group = [None] * 4
        self._last_valid_bit = None
        self._last_valid_type = None
        self.pi = None
        self.pty = None
        self.tp = False
        self.ps = [" "] * 8
        self._ps_seen = 0
        self.rt = [" "] * 64
        self._rt_ab = None
        self.groups = 0
        self.block_errors = 0

    # ------------------------------------------------------------------ info
    def info(self):
        ps = "".join(self.ps).strip() if self._ps_seen else ""
        rt = "".join(self.rt).rstrip("\r ").split("\r")[0].strip()
        return dict(synced=self.synced, pi=self.pi, call=pi_to_callsign(self.pi) if self.pi else None,
                    ps=ps, rt=rt, pty=PTY_RBDS[self.pty] if self.pty is not None else "",
                    tp=self.tp, groups=self.groups)

    # ------------------------------------------------------------------ DSP
    def process(self, mpx, pilot_unit):
        """mpx: float32 @240k, pilot_unit: complex unit phasor of the 19 kHz pilot (same alignment)."""
        z = mpx * np.conj(pilot_unit ** 3)
        buf = np.concatenate((self._zi_hist, z.astype(np.complex64)))
        self._zi_hist = buf[len(buf) - (len(self.lpf) - 1):]
        y = signal.oaconvolve(buf, self.lpf, mode="valid")
        y = y[self._phase::self.dec]
        self._phase = (self._phase - len(z)) % self.dec
        if len(y) == 0:
            return
        # constant carrier phase offset: estimate from the squared BPSK signal
        self._rot = 0.9 * self._rot + 0.1 * np.mean(y * y)
        theta = np.angle(self._rot) / 2
        s = (y * np.exp(-1j * theta)).real.astype(np.float32)
        buf = np.concatenate((self._mf_hist, s))
        self._mf_hist = buf[len(buf) - (len(self.mf) - 1):]
        m = signal.oaconvolve(buf, self.mf, mode="valid").astype(np.float32)
        n_abs = self._n + np.arange(len(m))
        self._n += len(m)
        pos = n_abs / self.spb
        frac = pos - np.floor(pos)
        bins = np.minimum((frac * self.nbins).astype(int), self.nbins - 1)
        self._hist = 0.97 * self._hist + np.bincount(bins, weights=np.abs(m), minlength=self.nbins)
        best = (np.argmax(self._hist) + 0.5) / self.nbins
        bitidx = np.floor(pos - best).astype(np.int64)
        # sample where the bit index increments
        if self._last_bitidx is None:
            self._last_bitidx = bitidx[0]
        prev = np.concatenate(([self._last_bitidx], bitidx[:-1]))
        take = np.nonzero(bitidx != prev)[0]
        self._last_bitidx = bitidx[-1]
        syms = (m[take] > 0).astype(np.int8)
        for sym in syms:
            bit = int(sym) ^ self._prev_sym
            self._prev_sym = int(sym)
            self._push_bit(bit)

    # ------------------------------------------------------------------ framing
    def _block_type(self, word):
        data = word >> 10
        chk = word & 0x3FF
        off = crc10(data) ^ chk
        for name, v in OFFSETS.items():
            if off == v:
                return name, data
        return None, data

    def _push_bit(self, bit):
        self._reg = ((self._reg << 1) | bit) & 0x3FFFFFF
        self._nbits += 1
        if self._nbits < 26:
            return
        if not self.synced:
            t, data = self._block_type(self._reg)
            if t is None:
                return
            idx = 2 if t == "Cp" else ORDER.index(t)
            if (self._last_valid_bit is not None and self._nbits - self._last_valid_bit == 26
                    and (self._last_valid_type + 1) % 4 == idx):
                self.synced = True
                self._bad = 0
                self._expect = (idx + 1) % 4
                self._bits_in_block = 0
                self._group = [None] * 4
                self._group[idx] = data
            self._last_valid_bit = self._nbits
            self._last_valid_type = idx
            return
        self._bits_in_block += 1
        if self._bits_in_block < 26:
            return
        self._bits_in_block = 0
        t, data = self._block_type(self._reg)
        exp = self._expect
        ok = t is not None and (ORDER[exp] == t or (exp == 2 and t == "Cp"))
        if ok:
            self._group[exp] = data
            self._bad = max(0, self._bad - 1)
        else:
            self._group[exp] = None
            self._bad += 1
            self.block_errors += 1
            if self._bad > 12:
                self.synced = False
                self._last_valid_bit = None
        if exp == 3:
            self._decode_group(self._group)
            self._group = [None] * 4
        self._expect = (exp + 1) % 4

    def _decode_group(self, g):
        a, b, c, d = g
        if a is not None:
            self.pi = a
        if b is None:
            return
        self.groups += 1
        gtype = (b >> 12) & 0xF
        ver_b = (b >> 11) & 1
        self.tp = bool((b >> 10) & 1)
        self.pty = (b >> 5) & 0x1F
        if ver_b and c is not None:
            self.pi = c
        if gtype == 0 and d is not None:
            seg = b & 0x3
            self.ps[seg * 2] = _clean(d >> 8)
            self.ps[seg * 2 + 1] = _clean(d & 0xFF)
            self._ps_seen |= 1 << seg
        elif gtype == 2:
            ab = (b >> 4) & 1
            if self._rt_ab is not None and ab != self._rt_ab:
                self.rt = [" "] * 64
            self._rt_ab = ab
            seg = b & 0xF
            if not ver_b and c is not None and d is not None:
                for i, ch in enumerate((c >> 8, c & 0xFF, d >> 8, d & 0xFF)):
                    self.rt[seg * 4 + i] = _clean(ch) if ch != 0x0D else "\r"
            elif ver_b and d is not None:
                for i, ch in enumerate((d >> 8, d & 0xFF)):
                    if seg * 2 + i < 32:
                        self.rt[seg * 2 + i] = _clean(ch) if ch != 0x0D else "\r"


# ---------------------------------------------------------------------- encoder
def encode_groups(pi, ps, rt, pty=10):
    """Return the raw (pre-differential) bitstream for a repeating RDS group sequence."""
    ps = (ps + " " * 8)[:8]
    rt = (rt + "\r" + " " * 64)[:64]
    blocks = []
    nseg_rt = (len(rt.rstrip()) + 3) // 4
    for i in range(16):
        seg = i % 4
        b = (0 << 12) | (pty << 5) | seg
        blocks.append([pi, b, pi, (ord(ps[seg * 2]) << 8) | ord(ps[seg * 2 + 1])])
        rseg = i % max(nseg_rt, 1)
        b2 = (2 << 12) | (pty << 5) | rseg
        ch = [ord(x) for x in rt[rseg * 4: rseg * 4 + 4]]
        blocks.append([pi, b2, (ch[0] << 8) | ch[1], (ch[2] << 8) | ch[3]])
    bits = []
    for grp in blocks:
        for name, data in zip(ORDER, grp):
            word = (data << 10) | (crc10(data) ^ OFFSETS[name])
            bits.extend((word >> (25 - k)) & 1 for k in range(26))
    return np.array(bits, np.int8)


def biphase_symbols(bits):
    """Differentially encode (twice through, so the stream wraps seamlessly)."""
    b = np.concatenate((bits, bits))
    d = np.bitwise_xor.accumulate(b)
    if d[-1] != 0:  # make wrap consistent: 4 passes always has even parity
        b = np.concatenate((b, b))
        d = np.bitwise_xor.accumulate(b)
    return (2 * d.astype(np.float32) - 1)
