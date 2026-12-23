"""APRS information-field parsing (positions in every common format) and small encoders.

Formats handled:
  * uncompressed   !DDMM.hhN/DDDMM.hhW>  (with or without timestamp, objects, items, ambiguity)
  * compressed     !/YYYYXXXX>csT        (base-91, used by many trackers and APRSdroid)
  * Mic-E          `...  / '...           (Kenwood/Yaesu radios: latitude hidden in the destination)
plus course/speed, altitude (/A=), weather and the station's symbol.
"""
from __future__ import annotations

import math
import re

KNOT_MPH = 1.150779
KMH_MPH = 0.621371

DTI_TYPES = {"!": "Position", "=": "Position", "/": "Position", "@": "Position", ">": "Status",
             ":": "Message", "_": "Weather", ";": "Object", ")": "Item", "`": "Mic-E", "'": "Mic-E",
             "\x1c": "Mic-E", "\x1d": "Mic-E", "T": "Telemetry", "<": "Capabilities", "$": "NMEA",
             "}": "Third-party", "{": "User-defined"}

# primary-table symbol names (subset that matters on a map)
SYMBOLS = {
    ">": "Car", "k": "Truck", "u": "Truck", "v": "Van", "j": "Jeep", "R": "RV", "<": "Motorcycle",
    "b": "Bicycle", "[": "Person", "U": "Bus", "a": "Ambulance", "f": "Fire truck", "P": "Police",
    "-": "House", "y": "House (yagi)", "_": "Weather", "#": "Digipeater", "&": "Gateway", "r": "Repeater",
    "O": "Balloon", "^": "Aircraft", "'": "Small aircraft", "X": "Helicopter", "g": "Glider",
    "Y": "Sailboat", "s": "Ship", "C": "Canoe", "h": "Hospital", "K": "School", "n": "Node",
    "!": "Police", "o": "EOC", "+": "Red Cross", "=": "Train", ";": "Campground", ".": "Point",
    "$": "Phone", "/": "Dot", "W": "NWS site", "z": "Shelter", "E": "Eyeball",
}
CATEGORY = {
    "vehicle": set(">kuvjR<bUafPe=") , "fixed": set("-yKhnoz;W"), "weather": set("_"),
    "infra": set("#&r"), "air": set("O^'Xg"), "water": set("YsC"), "person": set("[E"),
}


def symbol_name(table, code):
    if table == "\\" or (table and table not in "/\\"):
        # alternate table / overlays: a few common ones
        alt = {"#": "Digipeater (overlay)", "&": "Gateway / I-gate", "-": "House (HF)", "_": "Weather",
               ">": "Car", "k": "SUV", "u": "Truck", "j": "Jeep", "n": "Node", "a": "ARRL/ARES",
               "!": "Emergency", "'": "Crash site", "O": "Balloon", "^": "Aircraft", "s": "Ship"}
        return alt.get(code, f"Symbol {table}{code}")
    return SYMBOLS.get(code, f"Symbol /{code}")


def symbol_category(table, code):
    if table and table not in "/\\" and code in "#&":
        return "infra"
    if code == "!" and table == "\\":
        return "emergency"
    for cat, codes in CATEGORY.items():
        if code in codes:
            return cat
    return "other"


def _b91(s):
    v = 0
    for ch in s:
        v = v * 91 + (ord(ch) - 33)
    return v


def _uncompressed(s):
    """'DDMM.hhN/DDDMM.hhW>' at the start of s -> (lat, lon, table, code, rest) or None."""
    if len(s) < 19:
        return None
    lat_s, ns, table, lon_s, ew, code = s[0:7], s[7], s[8], s[9:17], s[17], s[18]
    if ns not in "NSns" or ew not in "EWew":
        return None
    lat_s = lat_s.replace(" ", "0")
    lon_s = lon_s.replace(" ", "0")
    if not re.fullmatch(r"\d{4}\.\d{2}", lat_s) or not re.fullmatch(r"\d{5}\.\d{2}", lon_s):
        return None
    lat = int(lat_s[:2]) + float(lat_s[2:]) / 60
    lon = int(lon_s[:3]) + float(lon_s[3:]) / 60
    if ns in "Ss":
        lat = -lat
    if ew in "Ww":
        lon = -lon
    if abs(lat) > 90 or abs(lon) > 180:
        return None
    return lat, lon, table, code, s[19:]


def _compressed(s):
    """'/YYYYXXXX$csT' at the start of s -> dict or None."""
    if len(s) < 13:
        return None
    table, y, x, code, cs, t = s[0], s[1:5], s[5:9], s[9], s[10:12], s[12]
    if not (table in "/\\" or table.isalpha()) or table.isdigit():
        return None
    if any(not (33 <= ord(ch) <= 123) for ch in y + x):
        return None
    lat = 90 - _b91(y) / 380926.0
    lon = -180 + _b91(x) / 190463.0
    if not (-90 <= lat <= 90 and -180 <= lon <= 180):
        return None
    out = dict(lat=lat, lon=lon, table=table, code=code, rest=s[13:])
    c, sp = ord(cs[0]) - 33, ord(cs[1]) - 33
    if cs[0] != " ":
        ctype = (ord(t) - 33) >> 3 & 0x3
        if ctype == 2:
            out["alt_m"] = (1.002 ** (c * 91 + sp)) * 0.3048
        elif 0 <= c <= 89:
            out["course"] = c * 4
            out["speed_mph"] = (1.08 ** sp - 1) * KNOT_MPH
    return out


def _mic_e(dest, info):
    d = dest.split("-")[0]
    if len(d) != 6 or len(info) < 9:
        return None
    digits = []
    for ch in d:
        if ch.isdigit():
            digits.append(ch)
        elif "A" <= ch <= "J":
            digits.append(str(ord(ch) - 65))
        elif "P" <= ch <= "Y":
            digits.append(str(ord(ch) - 80))
        elif ch in "KLZ":
            digits.append("0")
        else:
            return None
    north = "P" <= d[3] <= "Z"
    lon_off = 100 if "P" <= d[4] <= "Z" else 0
    west = "P" <= d[5] <= "Z"
    lat = int("".join(digits[0:2])) + float("".join(digits[2:4]) + "." + "".join(digits[4:6])) / 60
    if not north:
        lat = -lat
    b = [ord(c) for c in info[1:9]]
    deg = b[0] - 28 + lon_off
    if 180 <= deg <= 189:
        deg -= 80
    elif 190 <= deg <= 199:
        deg -= 190
    mins = b[1] - 28
    if mins >= 60:
        mins -= 60
    hund = b[2] - 28
    lon = deg + (mins + hund / 100) / 60
    if west:
        lon = -lon
    sp, dc, se = b[3] - 28, b[4] - 28, b[5] - 28
    speed = sp * 10 + dc // 10
    if speed >= 800:
        speed -= 800
    course = (dc % 10) * 100 + se
    if course >= 400:
        course -= 400
    code, table = info[7], info[8]
    rest = info[9:]
    out = dict(lat=lat, lon=lon, table=table, code=code, speed_mph=speed * KNOT_MPH, course=course, rest=rest)
    m = re.match(r"^[`'\]>]?(.{3})\}", rest)
    if m and all(33 <= ord(c) <= 123 for c in m.group(1)):
        out["alt_m"] = _b91(m.group(1)) - 10000
        out["rest"] = rest[m.end():]
    # Kenwood radio-type markers around the comment: ']' TM-D700, '>' TH-D7, ...'=' D710, '^' D74
    r = out["rest"]
    dev = None
    if r and r[0] in "]>":
        dev = {"]": "Kenwood TM-D700", ">": "Kenwood TH-D7"}[r[0]]
        r = r[1:]
        if r.endswith("="):
            dev, r = "Kenwood TM-D710", r[:-1]
        elif r.endswith("^"):
            dev, r = "Kenwood TH-D74", r[:-1]
    out["rest"] = r
    out["device"] = dev
    if not (-90 <= lat <= 90 and -180 <= lon <= 180):
        return None
    return out


def parse_aprs(info: str, dest: str = ""):
    out = {"type": "", "lat": None, "lon": None, "comment": "", "symbol": "", "symbol_name": "",
           "category": "", "name": None, "course": None, "speed_mph": None, "alt_ft": None, "weather": None}
    if not info:
        return out
    dti = info[0]
    out["type"] = DTI_TYPES.get(dti, "Other")
    pos = None
    if dti in "`'\x1c\x1d":
        pos = _mic_e(dest, info)
    elif dti in "!=/@;)_":
        if dti in "!=":
            body = info[1:]
        elif dti in "/@":
            body = info[8:]
        elif dti == ";":
            out["name"] = info[1:10].strip()
            out["killed"] = info[10:11] == "_"
            body = info[18:]
        elif dti == ")":
            m = re.match(r"\)([^!_]{3,9})[!_]", info)
            if m:
                out["name"] = m.group(1).strip()
                body = info[m.end():]
            else:
                body = ""
        else:  # '_' positionless weather
            body = ""
            out["comment"] = info[1:]
        if body:
            p = _uncompressed(body)
            if p:
                pos = dict(lat=p[0], lon=p[1], table=p[2], code=p[3], rest=p[4])
            else:
                pos = _compressed(body)
    if pos is None and out["type"] in ("Position", "Other", "Status"):
        # last resort: look for an uncompressed position anywhere near the start
        m = re.search(r"\d{4}\.\d{2}[NS].\d{5}\.\d{2}[EW].", info[:60])
        if m:
            p = _uncompressed(m.group(0))
            if p:
                pos = dict(lat=p[0], lon=p[1], table=p[2], code=p[3], rest=info[m.end():])
    if pos:
        out["lat"] = round(pos["lat"], 6)
        out["lon"] = round(pos["lon"], 6)
        out["symbol"] = pos["table"] + pos["code"]
        out["symbol_name"] = symbol_name(pos["table"], pos["code"])
        out["category"] = symbol_category(pos["table"], pos["code"])
        rest = pos.get("rest", "")
        if pos.get("device"):
            out["device"] = pos["device"]
        if "course" in pos:
            out["course"] = pos["course"]
        if "speed_mph" in pos:
            out["speed_mph"] = round(pos["speed_mph"], 1)
        if "alt_m" in pos:
            out["alt_ft"] = round(pos["alt_m"] / 0.3048)
        m = re.match(r"^(\d{3})/(\d{3})", rest)
        if m and pos["code"] != "_":
            c, s = int(m.group(1)), int(m.group(2))
            if 0 < c <= 360:
                out["course"] = c % 360
            out["speed_mph"] = round(s * KNOT_MPH, 1)
            rest = rest[7:]
        a = re.search(r"/A=(-?\d{6})", rest)
        if a:
            out["alt_ft"] = int(a.group(1))
            rest = rest[:a.start()] + rest[a.end():]
        if pos["code"] == "_":
            out["weather"] = parse_weather(rest)
            rest = re.sub(r"^[\dc./gtrpPhbs.\-]+", "", rest)
        out["comment"] = rest.strip()
    elif out["type"] == "Message":
        out["comment"] = info[11:] if len(info) > 11 else info
    elif not out["comment"]:
        out["comment"] = info[1:]
    return out


def parse_weather(s):
    w = {}
    m = re.match(r"^(\d{3}|\.{3})/(\d{3}|\.{3})", s)
    if m:
        if m.group(1).isdigit():
            w["wind_dir"] = int(m.group(1))
        if m.group(2).isdigit():
            w["wind_mph"] = int(m.group(2))
    for name, pat, scale in (("gust_mph", r"g(\d{3})", 1), ("temp_f", r"t(-?\d{2,3})", 1),
                             ("rain_1h_in", r"r(\d{3})", 0.01), ("humidity", r"h(\d{2})", 1),
                             ("pressure_mb", r"b(\d{5})", 0.1)):
        mm = re.search(pat, s)
        if mm:
            v = int(mm.group(1)) * scale
            if name == "humidity" and v == 0:
                v = 100
            w[name] = round(v, 2)
    return w or None


# ---------------------------------------------------------------------- geo helpers
def distance_bearing(lat1, lon1, lat2, lon2):
    """Great-circle distance (miles) and initial bearing (degrees) from point 1 to point 2."""
    r = 3958.8
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = p2 - p1, math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    dist = 2 * r * math.asin(min(1.0, math.sqrt(a)))
    y = math.sin(dl) * math.cos(p2)
    x = math.cos(p1) * math.sin(p2) - math.sin(p1) * math.cos(p2) * math.cos(dl)
    return dist, (math.degrees(math.atan2(y, x)) + 360) % 360


def compass(deg):
    return ["N", "NE", "E", "SE", "S", "SW", "W", "NW"][int((deg + 22.5) // 45) % 8]


# ---------------------------------------------------------------------- encoders (simulator/tests)
def enc_uncompressed(lat, lon, table="/", code=">"):
    ns, ew = ("N" if lat >= 0 else "S"), ("E" if lon >= 0 else "W")
    lat, lon = abs(lat), abs(lon)
    la = f"{int(lat):02d}{(lat - int(lat)) * 60:05.2f}"
    lo = f"{int(lon):03d}{(lon - int(lon)) * 60:05.2f}"
    return f"{la}{ns}{table}{lo}{ew}{code}"


def _to_b91(v, n):
    out = []
    for _ in range(n):
        out.append(chr(v % 91 + 33))
        v //= 91
    return "".join(reversed(out))


def enc_compressed(lat, lon, table="/", code=">", course=None, speed_knots=None):
    y = _to_b91(int(round(380926 * (90 - lat))), 4)
    x = _to_b91(int(round(190463 * (180 + lon))), 4)
    if course is not None and speed_knots is not None:
        cs = chr(int(course // 4) % 90 + 33) + chr(int(round(math.log(speed_knots + 1) / math.log(1.08))) + 33)
        t = "["
    else:
        cs, t = "  ", "["
    return f"{table}{y}{x}{code}{cs}{t}"


def enc_mic_e(lat, lon, speed_knots=0, course=0, table="/", code=">"):
    """-> (destination, info).  Message bits = 'Off Duty' (111)."""
    north, west = lat >= 0, lon < 0
    lat, lon = abs(lat), abs(lon)
    deg, mins = int(lat), (lat - int(lat)) * 60
    digits = f"{deg:02d}{int(mins):02d}{int(round((mins - int(mins)) * 100)) % 100:02d}"
    ldeg = int(lon)
    lmin = (lon - ldeg) * 60
    off = ldeg < 10 or ldeg >= 100
    dest = ""
    for i, dch in enumerate(digits):
        dv = int(dch)
        if i < 3:
            dest += chr(80 + dv)                     # P-Y: message bit 1
        elif i == 3:
            dest += chr(80 + dv) if north else dch
        elif i == 4:
            dest += chr(80 + dv) if off else dch
        else:
            dest += chr(80 + dv) if west else dch
    if ldeg < 10:
        b1 = ldeg + 90 + 28
    elif ldeg < 100:
        b1 = ldeg + 28
    elif ldeg < 110:
        b1 = ldeg + 8
    else:
        b1 = ldeg - 100 + 28
    m = int(lmin)
    h = int(round((lmin - m) * 100)) % 100
    sp, rem = divmod(int(speed_knots), 10)
    dc = rem * 10 + int(course) // 100
    se = int(course) % 100
    info = "`" + "".join(chr(v) for v in (b1, m + 28, h + 28, sp + 28, dc + 28, se + 28)) + code + table
    return dest, info


def base_call(call: str) -> str:
    """'KN6GWB-9', 'KN6GWB B' (D-STAR module), 'kn6gwb/p' -> 'KN6GWB'."""
    return re.split(r"[-\s/]", (call or "").strip().upper(), maxsplit=1)[0]


def parse_callsigns(text: str) -> set:
    """'KN6GWB, wsln761' -> {'KN6GWB', 'WSLN761'} (base calls; SSIDs and modules ignored)."""
    return {base_call(c) for c in re.split(r"[,;\s]+", text or "") if base_call(c)}


def is_mine(call: str, mine: set) -> bool:
    return bool(mine) and base_call(call) in mine
