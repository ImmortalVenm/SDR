"""NOAA Weather Radio / EAS alert decoder (SAME: Specific Area Message Encoding).

SAME headers are AFSK at 520.83 bit/s: mark (1) 2083.3 Hz, space (0) 1562.5 Hz, 1.92 ms per bit
(47 CFR 11.31). Each header is a preamble of sixteen 0xAB bytes followed by ASCII, sent least
significant bit first with no start/stop bits:

    ZCZC-ORG-EEE-PSSCCC-PSSCCC+TTTT-JJJHHMM-LLLLLLLL-

and is sent three times, a second apart. The end of the message is the preamble + "NNNN".

This decoder works on the demodulated NFM audio (48 kHz). It keeps a few seconds of audio,
looks for the preamble at several bit-clock phases, reads the text after it, and reports each
header once (the three copies are merged; if they differ, the majority wins character by character).
"""
from __future__ import annotations

import datetime as _dt
import re

import numpy as np

BAUD = 520.0 + 5.0 / 6.0
F_MARK = 2083.0 + 1.0 / 3.0
F_SPACE = 1562.5
PREAMBLE = 0xAB

ORIGINATORS = {
    "WXR": "National Weather Service", "EAS": "Broadcast station", "CIV": "Civil authorities",
    "PEP": "Primary Entry Point", "EAN": "Emergency Action Notification network",
}

# NWR-SAME / EAS event codes (47 CFR 11.31(e) and NWS). Unknown codes are shown as-is.
EVENTS = {
    "ADR": "Administrative Message", "AVA": "Avalanche Watch", "AVW": "Avalanche Warning",
    "BLU": "Blue Alert", "BZW": "Blizzard Warning", "CAE": "Child Abduction Emergency",
    "CDW": "Civil Danger Warning", "CEM": "Civil Emergency Message", "CFA": "Coastal Flood Watch",
    "CFW": "Coastal Flood Warning", "DMO": "Practice/Demo Warning", "DSW": "Dust Storm Warning",
    "EAN": "Emergency Action Notification", "EQW": "Earthquake Warning", "EVI": "Evacuation Immediate",
    "EWW": "Extreme Wind Warning", "FFA": "Flash Flood Watch", "FFS": "Flash Flood Statement",
    "FFW": "Flash Flood Warning", "FLA": "Flood Watch", "FLS": "Flood Statement",
    "FLW": "Flood Warning", "FRW": "Fire Warning", "HLS": "Hurricane Statement",
    "HMW": "Hazardous Materials Warning", "HUA": "Hurricane Watch", "HUW": "Hurricane Warning",
    "HWA": "High Wind Watch", "HWW": "High Wind Warning", "LAE": "Local Area Emergency",
    "LEW": "Law Enforcement Warning", "NIC": "National Information Center",
    "NMN": "Network Message Notification", "NPT": "National Periodic Test",
    "NUW": "Nuclear Power Plant Warning", "RHW": "Radiological Hazard Warning",
    "RMT": "Required Monthly Test", "RWT": "Required Weekly Test", "SMW": "Special Marine Warning",
    "SPS": "Special Weather Statement", "SPW": "Shelter in Place Warning",
    "SSA": "Storm Surge Watch", "SSW": "Storm Surge Warning", "SVA": "Severe Thunderstorm Watch",
    "SVR": "Severe Thunderstorm Warning", "SVS": "Severe Weather Statement",
    "TOA": "Tornado Watch", "TOE": "911 Telephone Outage Emergency", "TOR": "Tornado Warning",
    "TRA": "Tropical Storm Watch", "TRW": "Tropical Storm Warning", "TSA": "Tsunami Watch",
    "TSW": "Tsunami Warning", "VOW": "Volcano Warning", "WSA": "Winter Storm Watch",
    "WSW": "Winter Storm Warning",
}
TEST_EVENTS = {"RWT", "RMT", "NPT", "DMO"}

# Counties with names shown in alerts (FIPS state 06 = California). Others show as their code.
COUNTY_NAMES = {
    "06083": "Santa Barbara County, CA", "06079": "San Luis Obispo County, CA",
    "06111": "Ventura County, CA", "06029": "Kern County, CA", "06053": "Monterey County, CA",
}
_PART = {"0": "", "1": "NW ", "2": "N ", "3": "NE ", "4": "W ", "5": "central ", "6": "E ",
         "7": "SW ", "8": "S ", "9": "SE "}

HEADER_RE = re.compile(
    r"^ZCZC-(?P<org>[A-Z]{3})-(?P<event>[A-Z]{3})-(?P<locs>(?:\d{6}-){0,30}\d{6})"
    r"\+(?P<dur>\d{4})-(?P<issued>\d{7})-(?P<station>[^-]{1,8})-")


def parse_header(text, now=None):
    """Parse a SAME header string. Returns a dict, or None if it isn't a valid header."""
    m = HEADER_RE.match(text)
    if not m:
        return None
    locs = m.group("locs").split("-")
    dur = m.group("dur")
    hh, mm = int(dur[:2]), int(dur[2:])
    issued = m.group("issued")
    doy, ih, im = int(issued[:3]), int(issued[3:5]), int(issued[5:7])
    if not (1 <= doy <= 366 and ih < 24 and im < 60 and mm < 60):
        return None
    now = now or _dt.datetime.now(_dt.timezone.utc)
    year = now.year
    t = _dt.datetime(year, 1, 1, ih, im, tzinfo=_dt.timezone.utc) + _dt.timedelta(days=doy - 1)
    if t - now > _dt.timedelta(days=2):          # header from late last year, decoded in January
        t = _dt.datetime(year - 1, 1, 1, ih, im, tzinfo=_dt.timezone.utc) + _dt.timedelta(days=doy - 1)
    event = m.group("event")
    return dict(
        type="same", kind="alert", raw=m.group(0),
        org=m.group("org"), org_name=ORIGINATORS.get(m.group("org"), m.group("org")),
        event=event, event_name=EVENTS.get(event, f"Event {event}"), test=event in TEST_EVENTS,
        locations=locs, areas=[area_name(c) for c in locs],
        issued=t, expires=t + _dt.timedelta(hours=hh, minutes=mm),
        station=m.group("station").strip(),
    )


def area_name(pssccc):
    p, ss, ccc = pssccc[0], pssccc[1:3], pssccc[3:]
    if ccc == "000":
        return f"all of state {ss}"
    name = COUNTY_NAMES.get(ss + ccc, f"county {ss}{ccc}")
    return (_PART.get(p, "") + name).strip()


def matches_counties(alert, wanted):
    """`wanted`: iterable of 5- or 6-digit FIPS codes ("06083" or "006083"). Empty = everything."""
    want = {w.strip()[-5:] for w in wanted if w and w.strip()}
    if not want:
        return True
    for c in alert.get("locations", []):
        ss, ccc = c[1:3], c[3:]
        if ss + ccc in want or (ccc == "000" and any(w.startswith(ss) for w in want)):
            return True
    return False


class SameDecoder:
    """Feed 48 kHz audio with process(); yields alert / end-of-message dicts."""

    def __init__(self, rate=48_000, keep_s=8.0, scan_every_s=0.5):
        self.rate = rate
        self.spb = rate / BAUD                    # samples per bit (92.16 at 48 kHz)
        self.keep = int(keep_s * rate)
        self.every = int(scan_every_s * rate)
        n = int(round(self.spb))
        t = np.arange(n) / rate
        self._km = np.exp(-2j * np.pi * F_MARK * t)
        self._ks = np.exp(-2j * np.pi * F_SPACE * t)
        self.reset()

    def reset(self):
        self.buf = np.zeros(0, np.float32)
        self.d = np.zeros(0, np.float32)          # discriminator, one value per buffered sample
        self._tail = np.zeros(len(self._km) - 1, np.float64)
        self.consumed = 0                         # samples dropped off the front so far
        self._since = 0
        self._seen = {}                           # absolute preamble position -> text
        self._recent = []                         # (abs position, text) of recent headers
        self._reported = {}                       # merged header text -> abs position reported

    # -------------------------------------------------------------- signal → bits
    def _discriminator(self, x):
        """Mark-vs-space energy over one bit for each new sample (only the new audio is
        processed; the previous bit's worth of samples is carried over)."""
        y = np.concatenate((self._tail, x.astype(np.float64)))
        self._tail = y[-(len(self._km) - 1):]
        m = np.abs(np.convolve(y, self._km, "valid"))
        s = np.abs(np.convolve(y, self._ks, "valid"))
        return ((m - s) / (m + s + 1e-12)).astype(np.float32)

    def _bits_at(self, d, phase):
        idx = np.arange(phase, len(d), self.spb).astype(int)
        idx = idx[idx < len(d)]
        return (d[idx] > 0).astype(np.uint8), idx

    @staticmethod
    def _bytes_from(bits, start):
        out = []
        for k in range(start, len(bits) - 7, 8):
            v = 0
            for j in range(8):
                v |= int(bits[k + j]) << j        # least significant bit first
            out.append(v)
        return out

    def _find_frames(self, d):
        """All (abs sample position, text) frames found in the buffer, best phase per frame."""
        pre_bits = np.array([(PREAMBLE >> j) & 1 for j in range(8)] * 4, np.uint8)   # 4 x 0xAB
        found = {}
        for ph in np.linspace(0, self.spb, 8, endpoint=False):
            bits, idx = self._bits_at(d, ph)
            if len(bits) < 64:
                continue
            # where does the 4-byte preamble pattern match?
            win = np.lib.stride_tricks.sliding_window_view(bits, len(pre_bits))
            hits = np.flatnonzero((win == pre_bits).all(axis=1))
            k = 0
            while k < len(hits):
                h = hits[k]
                # skip over the rest of this preamble (more 0xAB bytes, possibly)
                p = h
                while p + 8 <= len(bits) and all(bits[p + j] == ((PREAMBLE >> j) & 1) for j in range(8)):
                    p += 8
                start = float(idx[min(p, len(idx) - 1)]) if p < len(idx) else float(len(d))
                text = self._read_text(d, start)
                pos = self.consumed + int(idx[h])
                if text.startswith(("ZCZC", "NNNN")):
                    key = round(pos / (self.spb * 64))           # same frame seen at other phases
                    if key not in found or self._score(text) > self._score(found[key][1]):
                        found[key] = (pos, text)
                # jump past this frame
                k = np.searchsorted(hits, p + 8 * max(1, len(text)))
        return sorted(found.values())

    def _read_text(self, d, t):
        """Read ASCII bytes from sample position t, re-centring the bit clock on every byte
        (the transmitter's and the sound card's clocks never agree exactly)."""
        spb = self.spb
        offs = np.linspace(-0.3, 0.3, 7) * spb
        n = len(d)
        text = ""
        for _ in range(300):
            best, best_conf, best_v = 0.0, -1.0, None
            for o in offs:
                pts = (t + o + np.arange(8) * spb).astype(int)
                if pts[-1] >= n or pts[0] < 0:
                    continue
                vals = d[pts]
                conf = float(np.abs(vals).sum())
                if conf > best_conf:
                    best, best_conf, best_v = o, conf, vals
            if best_v is None:
                break
            v = int(sum(1 << j for j in range(8) if best_v[j] > 0))
            if not 32 <= v < 127:
                break
            text += chr(v)
            t += 8 * spb + 0.5 * best          # move half-way towards the better timing
        return text

    @staticmethod
    def _score(text):
        if text.startswith("NNNN"):
            return 100
        return 1000 if HEADER_RE.match(text) else len(text)

    # -------------------------------------------------------------- stream
    def process(self, audio):
        x = np.asarray(audio, np.float32)
        if x.ndim > 1:
            x = x[:, 0]
        self.buf = np.concatenate((self.buf, x))
        self.d = np.concatenate((self.d, self._discriminator(x)))
        self._since += len(x)
        if len(self.buf) > self.keep:
            drop = len(self.buf) - self.keep
            self.buf = self.buf[drop:]
            self.d = self.d[drop:]
            self.consumed += drop
        if self._since < self.every:
            return []
        self._since = 0
        d = self.d
        out = []
        for pos, text in self._find_frames(d):
            if pos in self._seen or any(abs(pos - p) < self.spb * 32 for p in self._seen):
                continue
            # only accept frames that have fully arrived (not cut off at the buffer end)
            end = pos - self.consumed + int((16 + len(text) + 1) * 8 * self.spb)
            if end >= len(self.buf):
                continue
            self._seen[pos] = text
            out.extend(self._handle(pos, text))
        # forget old positions
        cutoff = self.consumed - self.rate * 30
        self._seen = {p: t for p, t in self._seen.items() if p > cutoff}
        return out

    def _handle(self, pos, text):
        if text.startswith("NNNN"):
            last = self._reported.get("NNNN")
            if last is not None and pos - last < self.rate * 5:
                return []
            self._reported["NNNN"] = pos
            return [dict(type="same", kind="end")]
        self._recent = [(p, t) for p, t in self._recent if pos - p < self.rate * 8] + [(pos, text)]
        merged = self._vote([t for _, t in self._recent])
        alert = parse_header(merged)
        if alert is None:
            return []
        last = self._reported.get(alert["raw"])
        if last is not None and pos - last < self.rate * 60:
            return []                              # the 2nd / 3rd copy of a header already reported
        self._reported[alert["raw"]] = pos
        return [alert]

    @staticmethod
    def _vote(texts):
        """Character-by-character majority over the copies of a header (fixes single-bit errors)."""
        texts = [t for t in texts if t.startswith("ZCZC")]
        if not texts:
            return ""
        valid = [t for t in texts if HEADER_RE.match(t)]
        if len(texts) < 3:
            return valid[-1] if valid else texts[-1]
        n = max(len(t) for t in texts)
        out = []
        for i in range(n):
            chars = [t[i] for t in texts if i < len(t)]
            out.append(max(set(chars), key=chars.count))
        merged = "".join(out)
        return merged if HEADER_RE.match(merged) else (valid[-1] if valid else merged)


# ------------------------------------------------------------------ test signal
def same_audio(text, rate=48_000, amp=0.5, rate_error=1.0):
    """Synthesize one SAME burst (preamble + text) as audio, continuous phase."""
    data = bytes([PREAMBLE] * 16) + text.encode("ascii")
    bits = [(b >> j) & 1 for b in data for j in range(8)]
    spb = rate / (BAUD * rate_error)
    n = int(len(bits) * spb)
    k = (np.arange(n) / spb).astype(int).clip(0, len(bits) - 1)
    f = np.where(np.array(bits)[k] == 1, F_MARK, F_SPACE)
    ph = 2 * np.pi * np.cumsum(f) / rate
    return (amp * np.sin(ph)).astype(np.float32)


def same_message(header, rate=48_000, attention_s=8.0, voice_s=2.0, noise=0.0, rate_error=1.0, seed=1):
    """A whole alert as broadcast: header x3, attention tone (1050 Hz), voice, end-of-message x3."""
    rng = np.random.default_rng(seed)
    gap = np.zeros(rate, np.float32)
    parts = []
    for _ in range(3):
        parts += [same_audio(header, rate, rate_error=rate_error), gap]
    t = np.arange(int(attention_s * rate)) / rate
    parts += [(0.5 * np.sin(2 * np.pi * 1050 * t)).astype(np.float32), gap]
    parts += [(0.3 * rng.standard_normal(int(voice_s * rate))).astype(np.float32), gap]
    for _ in range(3):
        parts += [same_audio("NNNN", rate, rate_error=rate_error), gap]
    x = np.concatenate(parts)
    if noise:
        x = x + noise * rng.standard_normal(len(x)).astype(np.float32)
    return x
