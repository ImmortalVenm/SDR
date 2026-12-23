"""D-STAR DV receive: callsigns from the radio header, the 20-character text message and
D-PRS / NMEA GPS from the slow data. Voice is not decoded (it is AMBE, which Skywave
does not include).

  FM discriminator output (48 kHz, before audio filtering) -> 4800 baud GMSK bits
  (zero-crossing timing, both polarities tried) -> frame sync -> 660-bit header:
  descramble (x^7+x^4+1), de-interleave (24 x 28/27), Viterbi (K=3, rate 1/2) -> CRC
  -> voice frames (96 bits: 72 AMBE + 24 slow data, data sync every 21st frame)
  -> slow data descramble (0x70 0x4F 0x93) -> 6-byte blocks: 0x4n text, 0x3n GPS,
  0x5n header (late entry).

Bits go over the air least-significant bit of each byte first. The layout was checked
bit-for-bit against the MMDVM modem firmware's transmit tables (tests/test_dstar.py
checks it again with an independent formula).
"""
from __future__ import annotations

import re
import time

import numpy as np

from .packet import crc_x25

DECODER_NAME = "D-STAR (callsigns, text, GPS)"
BAUD = 4800
HEADER_BITS = 660
FRAME_BITS = 96
SUPERFRAME = 21
SLOW_SCRAMBLE = bytes((0x70, 0x4F, 0x93))
AMBE_SILENCE = bytes((0x9E, 0x8D, 0x32, 0x88, 0x26, 0x1A, 0x3F, 0x61, 0xE8))
DATA_SYNC = bytes((0x55, 0x2D, 0x16))
END_SYNC = bytes((0x55, 0x55, 0x55, 0x55, 0xC8, 0x7A))


def bits_lsb(data: bytes) -> np.ndarray:
    a = np.frombuffer(bytes(data), np.uint8)
    return np.unpackbits(a[:, None], axis=1, bitorder="little").reshape(-1)


def bytes_lsb(bits) -> bytes:
    b = np.asarray(bits, np.uint8)
    b = np.concatenate((b, np.zeros((-len(b)) % 8, np.uint8)))
    return np.packbits(b.reshape(-1, 8), axis=1, bitorder="little").reshape(-1).tobytes()


# preamble tail (0xAA) + frame sync 0xEA 0xA6 + 4 zero bits; the header follows at once
HEADER_SYNC = np.concatenate((bits_lsb(b"\xAA\xEA\xA6"), np.zeros(4, np.uint8)))
DATA_SYNC_BITS = bits_lsb(DATA_SYNC)
END_SYNC_BITS = bits_lsb(END_SYNC)


def _pn(n):
    s = [1] * 7
    out = np.empty(n, np.uint8)
    for i in range(n):
        b = s[3] ^ s[6]
        out[i] = b
        s = [b] + s[:-1]
    return out


SCRAMBLE = _pn(HEADER_BITS)


def _interleave_map():
    """tx position of each convolutional-code bit: code bits are written row by row into
    24 columns and sent column by column (columns 0-11 hold 28 bits, 12-23 hold 27)."""
    lens = [28] * 12 + [27] * 12
    start = np.concatenate(([0], np.cumsum(lens)[:-1]))
    i = np.arange(HEADER_BITS)
    return start[i % 24] + i // 24


INTERLEAVE = _interleave_map()


# ---------------------------------------------------------------------------- header
def _field(s, n):
    return s.upper()[:n].ljust(n).encode("ascii", "replace")


def build_header(my, my2="", ur="CQCQCQ", rpt1="DIRECT", rpt2="DIRECT", flags=(0, 0, 0)) -> bytes:
    h = bytes(flags) + _field(rpt2, 8) + _field(rpt1, 8) + _field(ur, 8) + _field(my, 8) + _field(my2, 4)
    crc = crc_x25(h)
    return h + bytes((crc & 0xFF, crc >> 8))


def parse_header(h: bytes):
    """41 header bytes -> dict, or None if the CRC is wrong."""
    if len(h) != 41 or crc_x25(h[:39]) != (h[39] | h[40] << 8):
        return None
    t = lambda a, b: h[a:b].decode("ascii", "replace").rstrip()
    return dict(flags=h[0], rpt2=t(3, 11), rpt1=t(11, 19), ur=t(19, 27), my=t(27, 35), my2=t(35, 39))


def conv_encode(bits):
    d1 = d2 = 0
    out = np.empty(2 * len(bits), np.uint8)
    for i, d in enumerate(bits):
        out[2 * i] = d ^ d1 ^ d2
        out[2 * i + 1] = d ^ d2
        d2, d1 = d1, int(d)
    return out


def encode_header(h: bytes) -> np.ndarray:
    """41 header bytes -> the 660 bits sent on air."""
    bits = np.concatenate((bits_lsb(h), np.zeros(2, np.uint8)))         # 328 + 2 tail bits
    code = conv_encode(bits)
    tx = np.empty(HEADER_BITS, np.uint8)
    tx[INTERLEAVE] = code
    return tx ^ SCRAMBLE


def viterbi(code) -> np.ndarray:
    """Hard-decision Viterbi for the K=3 rate-1/2 code above. code: 660 bits -> 330 bits."""
    n = len(code) // 2
    INF = 1 << 30
    metric = [0, INF, INF, INF]                       # state = (d1, d2) as d1 | d2 << 1
    hist = np.zeros((n, 4), np.uint8)                 # previous state for each state
    for k in range(n):
        g1, g0 = int(code[2 * k]), int(code[2 * k + 1])
        new = [INF] * 4
        for s in range(4):
            m = metric[s]
            if m >= INF:
                continue
            d1, d2 = s & 1, s >> 1
            for d in (0, 1):
                e = ((d ^ d1 ^ d2) != g1) + ((d ^ d2) != g0)
                ns = d | (d1 << 1)
                if m + e < new[ns]:
                    new[ns] = m + e
                    hist[k, ns] = s
        metric = new
    s = 0 if metric[0] < INF else int(np.argmin(metric))   # the tail bits end in state 0
    out = np.empty(n, np.uint8)
    for k in range(n - 1, -1, -1):
        out[k] = s & 1
        s = hist[k, s]
    return out


def decode_header_bits(tx) -> bytes:
    code = (np.asarray(tx, np.uint8) ^ SCRAMBLE)[INTERLEAVE]
    return bytes_lsb(viterbi(code)[:328])


# ---------------------------------------------------------------------------- slow data
def slow_data_blocks(text="", gps=""):
    """6-byte slow-data blocks (unscrambled) carrying a text message and a GPS string."""
    blocks = []
    if text:
        t = text[:20].ljust(20).encode("ascii", "replace")
        blocks += [bytes((0x40 + i,)) + t[5 * i:5 * i + 5] for i in range(4)]
    g = gps.encode("ascii", "replace")
    for i in range(0, len(g), 5):
        part = g[i:i + 5]
        blocks.append(bytes((0x30 + len(part),)) + part.ljust(5, b"f"))
    return blocks


def build_stream(header: bytes, text="", gps="", superframes=3, preamble=64, rng=None) -> np.ndarray:
    """A whole D-STAR transmission as bits (for tests and the simulator)."""
    bits = [np.tile(np.array([0, 1], np.uint8), preamble // 2), HEADER_SYNC[8:], encode_header(header)]
    blocks = slow_data_blocks(text, gps) or [b"\x66" * 6]
    slots = []
    while len(slots) < 10 * superframes:
        slots += blocks
    k = 0
    for sf in range(superframes):
        for fi in range(SUPERFRAME):
            if fi == 0:
                sd = DATA_SYNC
            else:
                blk = slots[k // 2] if k // 2 < len(slots) else b"\x66" * 6
                half = blk[:3] if k % 2 == 0 else blk[3:]
                sd = bytes(a ^ b for a, b in zip(half, SLOW_SCRAMBLE))
                k += 1
            bits.append(bits_lsb(AMBE_SILENCE + sd))
    bits.append(bits_lsb(END_SYNC))
    return np.concatenate(bits)


def gmsk_baseband(bits, rate=48_000, bt=0.5, invert=False) -> np.ndarray:
    """Frequency (as a fraction of the peak deviation) for a bit stream: what an FM
    discriminator shows for D-STAR. Bit 1 is the negative side, as in MMDVM's modulator."""
    sps = rate // BAUD
    nrz = np.repeat(np.where(np.asarray(bits) > 0, -1.0, 1.0), sps)
    if invert:
        nrz = -nrz
    t = np.arange(-2 * sps, 2 * sps + 1) / sps
    s = np.sqrt(np.log(2)) / (2 * np.pi * bt)
    g = np.exp(-t ** 2 / (2 * s ** 2))
    return np.convolve(nrz, g / g.sum(), "same").astype(np.float32)


# ---------------------------------------------------------------------------- decoder
def _hamming(a, b):
    return int(np.count_nonzero(a != b))


def dprs_line(src, dest, path, info) -> str:
    """Build a D-PRS line with its CRC (CRC-CCITT as in the header, over "CALL>...\r")."""
    body = f"{src}>{dest}{''.join(',' + p for p in path)}:{info}\r"
    return f"$$CRC{crc_x25(body.encode('ascii', 'replace')):04X},{body}"


def nmea_ok(line) -> bool:
    """NMEA sentence with a correct *HH XOR checksum."""
    m = re.match(r"\$([^*$]+)\*([0-9A-Fa-f]{2})\s*$", line)
    if not m:
        return False
    x = 0
    for c in m.group(1).encode("ascii", "replace"):
        x ^= c
    return x == int(m.group(2), 16)


def _dprs(line):
    """'$$CRCxxxx,CALL>DEST,PATH:info' (D-PRS) -> APRS-style parts, or None if the CRC is wrong."""
    m0 = re.match(r"\$\$CRC([0-9A-Fa-f]{4}),(.*)$", line.rstrip("\r\n"))
    if not m0 or crc_x25((m0.group(2) + "\r").encode("ascii", "replace")) != int(m0.group(1), 16):
        return None
    m = re.match(r"\$\$CRC[0-9A-Fa-f]{4},([^>]+)>([^,:]+)((?:,[^,:]+)*):(.*)", line.strip())
    if not m:
        return None
    return m.group(1), m.group(2), [p for p in m.group(3).split(",") if p], m.group(4)


def _nmea_pos(line):
    """$GPRMC / $GPGGA (and other talkers) -> (lat, lon) or None."""
    f = line.strip().split(",")
    if len(f) < 7 or not re.match(r"\$G[A-Z]RMC|\$G[A-Z]GGA", f[0]):
        return None
    try:
        if f[0].endswith("RMC"):
            if f[2] != "A":
                return None
            la, ns, lo, ew = f[3], f[4], f[5], f[6]
        else:
            if f[6] in ("", "0"):
                return None
            la, ns, lo, ew = f[2], f[3], f[4], f[5]
        lat = int(la[:2]) + float(la[2:]) / 60
        lon = int(lo[:3]) + float(lo[3:]) / 60
    except (ValueError, IndexError):
        return None
    return (-lat if ns == "S" else lat), (-lon if ew == "W" else lon)


class DStarDecoder:
    """Feed FM discriminator samples (48 kHz, not de-emphasised); yields event dicts:

      dict(type="dstar", event="header"|"text"|"gps"|"end", my, my2, ur, rpt1, rpt2, text, ...)
      plus APRS-style packets (type from parse_aprs, via="D-PRS") for D-PRS positions, so
      they show on the map like any APRS station.
    """
    raw_disc = True                    # the engine passes the discriminator output, not audio

    def __init__(self, rate=48_000):
        self.rate = rate
        self.sps = rate / BAUD
        self._buf = np.zeros(0, np.float32)
        self._pos = 0.0                 # next symbol centre (absolute sample index)
        self._base = 0                  # absolute index of _buf[0]
        self._dc = 0.0
        self._ph = None                 # smoothed timing phase as a unit vector
        self.bits = np.zeros(0, np.uint8)
        self.state = "hunt"
        self.inverted = False
        self._reset_call()

    def _reset_call(self):
        self.call = None                # header fields of the current transmission
        self.frame_i = 0                # index within the superframe (0 = sync frame)
        self.frames_since_sync = 0
        self.text_parts = {}
        self.text = ""
        self._text_votes = {}
        self._last_gps = None
        self.gps_buf = b""
        self.hdr_buf = b""
        self._half = None
        self.t_start = time.time()

    # -------------------------------------------------------------- symbols
    def _symbols(self, x):
        x = np.asarray(x, np.float32)
        # slow DC removal (an off-frequency carrier shifts the discriminator output)
        if len(x):
            self._dc += 0.05 * (float(np.mean(x)) - self._dc)
        self._buf = np.concatenate((self._buf, x - self._dc))
        b, sps, base = self._buf, self.sps, self._base
        # timing: zero crossings sit half a symbol away from the symbol centres
        s = np.signbit(b)
        z = np.nonzero(s[1:] != s[:-1])[0]
        if len(z):
            frac = base + z + b[z] / (b[z] - b[z + 1] + 1e-12)
            v = complex(np.mean(np.exp(2j * np.pi * frac / sps)))
            self._ph = v if self._ph is None else 0.7 * self._ph + 0.3 * v
        if self._ph is not None and abs(self._ph) > 0.2:
            centre = (np.angle(self._ph) / (2 * np.pi)) * sps + sps / 2
            err = ((centre - self._pos) + sps / 2) % sps - sps / 2
            self._pos += 0.5 * err                 # small steps: smooth tracking
        if self._pos < base:
            self._pos += np.ceil((base - self._pos) / sps) * sps
        out = []
        end = base + len(b) - 1
        while self._pos < end:
            out.append(0 if b[int(round(self._pos)) - base] > 0 else 1)   # bit 1 = negative side
            self._pos += sps
        keep = min(max(int(self._pos) - base - 4, 0), len(b))
        self._buf = b[keep:]
        self._base += keep
        return np.array(out, np.uint8)

    # -------------------------------------------------------------- bits
    def process(self, x):
        nb = self._symbols(x)
        if len(nb):
            self.bits = np.concatenate((self.bits, nb))
        events = []
        while True:
            n = self._step(events)
            if not n:
                break
        if len(self.bits) > 20000:
            self.bits = self.bits[-2000:]
        return events

    def _find(self, pat, max_err, both=True):
        """First index where pat (or its inverse) starts in self.bits, as (index, inverted)."""
        b = self.bits
        n = len(pat)
        if len(b) < n:
            return None
        w = np.lib.stride_tricks.sliding_window_view(b, n)
        d = np.count_nonzero(w != pat, axis=1)
        cand = [(int(i), False) for i in np.nonzero(d <= max_err)[0][:1]]
        if both:
            di = n - d
            cand += [(int(i), True) for i in np.nonzero(di <= max_err)[0][:1]]
        return min(cand) if cand else None

    def _bits(self, a, n):
        x = self.bits[a:a + n]
        return x ^ 1 if self.inverted else x

    def _step(self, events):
        if self.state == "hunt":
            h = self._find(HEADER_SYNC, 2)
            d = self._find(DATA_SYNC_BITS, 0)
            first = min([c for c in (h, d) if c is not None], default=None)
            if first is None:
                if len(self.bits) > 64:
                    self.bits = self.bits[-64:]
                return False
            idx, inv = first
            self.inverted = inv
            if h is not None and first == h:
                start = idx + len(HEADER_SYNC)
                if len(self.bits) < start + HEADER_BITS:
                    self.bits = self.bits[idx:]       # wait for the rest of the header
                    return False
                hdr = parse_header(decode_header_bits(self._bits(start, HEADER_BITS)))
                if hdr is None:                       # false sync: look again after it
                    self.bits = self.bits[idx + 1:]
                    return True
                self._reset_call()
                self.call = hdr
                events.append(self._event("header"))
                self.bits = self.bits[start + HEADER_BITS:]
                self.state = "voice"
                self.frame_i = -1                     # the first voice frame is a sync frame
                return True
            # late entry on a data sync: the next frame is frame 1 of a superframe
            self._reset_call()
            self.bits = self.bits[idx + len(DATA_SYNC_BITS):]
            self.state = "voice"
            self.frame_i = 0                          # that frame was the sync frame
            return True

        # ---- voice frames
        if len(self.bits) < FRAME_BITS:
            return False
        fr = self._bits(0, FRAME_BITS)
        if _hamming(fr[:48], END_SYNC_BITS) <= 4:
            events.append(self._event("end"))
            self.bits = self.bits[48:]
            self.state = "hunt"
            self._reset_call()
            return True
        sd = fr[72:]
        if _hamming(sd, DATA_SYNC_BITS) <= 3:
            self.frame_i = 0
            self.frames_since_sync = 0
            self._half = None
        else:
            self.frame_i += 1
            self.frames_since_sync += 1
            if 1 <= self.frame_i < SUPERFRAME:
                self._slow(bytes_lsb(sd), events)
        self.bits = self.bits[FRAME_BITS:]
        if self.frames_since_sync > 2 * SUPERFRAME + 2:     # signal gone
            if self.call or self.text:
                events.append(self._event("end"))
            self.state = "hunt"
            self._reset_call()
        return True

    def _slow(self, raw3, events):
        half = bytes(a ^ b for a, b in zip(raw3, SLOW_SCRAMBLE))
        if self.frame_i % 2 == 1:
            self._half = half
            return
        if self._half is None:
            return
        blk, self._half = self._half + half, None
        kind, n = blk[0] & 0xF0, blk[0] & 0x0F
        if kind == 0x40 and n < 4:
            self.text_parts[n] = blk[1:6]
            if len(self.text_parts) == 4:
                raw = b"".join(self.text_parts[i] for i in range(4))
                self.text_parts = {}
                t = raw.decode("ascii", "replace").rstrip()
                if t and all(32 <= c < 127 for c in raw):
                    # no checksum on the text: show it once it has been heard the same way twice
                    self._text_votes[t] = self._text_votes.get(t, 0) + 1
                    if self._text_votes[t] >= 2 and t != self.text:
                        self.text = t
                        events.append(self._event("text"))
        elif kind == 0x30 and 0 < n <= 5:
            self.gps_buf += blk[1:1 + n]
            while b"\r" in self.gps_buf or b"\n" in self.gps_buf:
                line, _, rest = re.split(rb"([\r\n])", self.gps_buf, maxsplit=1)
                self.gps_buf = rest.lstrip(b"\r\n")
                self._gps_line(line.decode("ascii", "replace"), events)
            self.gps_buf = self.gps_buf[-300:]
        elif kind == 0x50 and 0 < n <= 5 and self.call is None:
            self.hdr_buf += blk[1:1 + n]
            if len(self.hdr_buf) >= 41:
                hdr = parse_header(self.hdr_buf[:41])
                self.hdr_buf = b""
                if hdr:
                    self.call = hdr
                    events.append(self._event("header", late=True))

    def _gps_line(self, line, events):
        line = line.strip()
        if not line:
            return
        if line == self._last_gps:
            return                                    # radios repeat the same line; show it once
        ev = self._event("gps", gps=line)
        d = _dprs(line)
        if d:
            self._last_gps = line
            if not ev["my"]:
                ev["my"] = d[0]
            from .aprs import parse_aprs
            src, dest, path, info = d
            pkt = dict(src=src, dest=dest, path=path, info=info, ctrl=3, pid=0xF0, via="D-PRS",
                       tnc2=f"{src}>{dest}{''.join(',' + p for p in path)}:{info}", time=time.time())
            pkt.update(parse_aprs(info, dest))
            ev.update(lat=pkt.get("lat"), lon=pkt.get("lon"))
            events.append(ev)
            events.append(pkt)
            return
        if not line.startswith("$") or ("*" in line and not nmea_ok(line)) or "*" not in line:
            return                                    # damaged or unknown: drop it
        self._last_gps = line
        p = _nmea_pos(line)
        if p:
            ev.update(lat=p[0], lon=p[1])
        events.append(ev)

    def _event(self, event, **kw):
        if event == "end" and not self.text and self._text_votes:
            self.text = max(self._text_votes, key=self._text_votes.get)
        c = self.call or {}
        d = dict(type="dstar", event=event, time=time.time(), my=c.get("my", ""), my2=c.get("my2", ""),
                 ur=c.get("ur", ""), rpt1=c.get("rpt1", ""), rpt2=c.get("rpt2", ""), text=self.text,
                 started=self.t_start)
        d.update(kw)
        return d
