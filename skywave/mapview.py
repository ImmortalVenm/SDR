"""Lightweight slippy map (OpenStreetMap tiles) for APRS stations — no web engine needed.

Tiles are fetched with QNetworkAccessManager, kept in a memory LRU and cached on disk, so the
map keeps working offline for areas you've already looked at. Without tiles it falls back to
a lat/lon grid so stations still show.
"""
from __future__ import annotations

import math
import os
import time
from collections import OrderedDict

from PyQt6.QtCore import QPointF, QRectF, Qt, QTimer, QUrl, pyqtSignal
from PyQt6.QtGui import QColor, QFont, QFontMetrics, QPainter, QPainterPath, QPen, QPixmap, QPolygonF
from PyQt6.QtNetwork import QNetworkAccessManager, QNetworkReply, QNetworkRequest
from PyQt6.QtWidgets import QApplication, QMenu, QWidget

from .aprs import compass
from .version import __version__

DEFAULT_TILES = "https://tile.openstreetmap.org/{z}/{x}/{y}.png"
USER_AGENT = f"SkywaveSDR/{__version__} (desktop SDR receiver; APRS map)".encode()
TILE = 256
MAX_LAT = 85.05112878

CAT_COLORS = {"vehicle": "#4fa3ff", "fixed": "#7ddc6f", "weather": "#38d6c7", "infra": "#c792ea",
              "air": "#ffb347", "water": "#26c6da", "person": "#ffe68a", "emergency": "#ff4d4d",
              "other": "#b0bec5"}


def ll2px(lat, lon, z):
    w = TILE * (1 << z)
    lat = max(-MAX_LAT, min(MAX_LAT, lat))
    s = math.sin(math.radians(lat))
    return (lon + 180.0) / 360.0 * w, (0.5 - math.log((1 + s) / (1 - s)) / (4 * math.pi)) * w


def px2ll(x, y, z):
    w = TILE * (1 << z)
    lon = x / w * 360.0 - 180.0
    n = math.pi - 2.0 * math.pi * y / w
    return math.degrees(math.atan(math.sinh(n))), lon


def ago(sec):
    sec = max(0, int(sec))
    if sec < 60:
        return f"{sec}s ago"
    if sec < 3600:
        return f"{sec // 60}m ago"
    if sec < 86400:
        return f"{sec // 3600}h {sec % 3600 // 60}m ago"
    return f"{sec // 86400}d ago"


class TileMap(QWidget):
    stationClicked = pyqtSignal(str)
    homeRequested = pyqtSignal(float, float)
    viewChanged = pyqtSignal()

    def __init__(self, cache_dir, url=DEFAULT_TILES, parent=None):
        super().__init__(parent)
        self.cache_dir = cache_dir
        self.url = url
        self.zoom = 4
        self.lat, self.lon = 39.0, -98.0
        self.tiles = OrderedDict()
        self.pending = {}
        self.failed = {}
        self.tile_errors = 0
        self.tiles_ok = 0
        self.last_error = ""
        self.nam = QNetworkAccessManager(self)
        self.stations = []
        self.max_age = None
        self.selected = None
        self.home = None
        self.dist_brg = None          # callable(station) -> (mi, deg) | (None, None)
        self.show_tracks = True
        self.show_labels = True
        self.show_rings = True
        self.mine = set()             # your own callsigns (base calls): drawn with a gold ring
        self.dim = 80                 # 0..200 darkening over the tiles (dark UI)
        self.online = True
        self._drag = None
        self._moved = False
        self._mouse = None
        self.setMouseTracking(True)
        self.setMinimumSize(300, 200)
        self.setFocusPolicy(Qt.FocusPolicy.ClickFocus)
        self._idle = QTimer(self, singleShot=True, interval=300, timeout=self.viewChanged.emit)

    # ------------------------------------------------------------------ view
    def origin(self):
        cx, cy = ll2px(self.lat, self.lon, self.zoom)
        return cx - self.width() / 2, cy - self.height() / 2

    def to_screen(self, lat, lon):
        ox, oy = self.origin()
        x, y = ll2px(lat, lon, self.zoom)
        w = TILE * (1 << self.zoom)
        x -= ox
        # pick the world copy closest to the view (date-line)
        if x < -w / 2:
            x += w
        elif x > self.width() + w / 2:
            x -= w
        return x, y - oy

    def to_ll(self, sx, sy):
        ox, oy = self.origin()
        return px2ll(ox + sx, oy + sy, self.zoom)

    def set_view(self, lat, lon, zoom=None):
        self.lat = max(-MAX_LAT, min(MAX_LAT, lat))
        self.lon = ((lon + 180) % 360) - 180
        if zoom is not None:
            self.zoom = int(max(2, min(18, zoom)))
        self.update()
        self._idle.start()

    def zoom_at(self, sx, sy, dz):
        nz = int(max(2, min(18, self.zoom + dz)))
        if nz == self.zoom:
            return
        lat, lon = self.to_ll(sx, sy)
        self.zoom = nz
        # keep the point under the cursor fixed
        px, py = ll2px(lat, lon, nz)
        cx, cy = px - (sx - self.width() / 2), py - (sy - self.height() / 2)
        self.lat, self.lon = px2ll(cx, cy, nz)
        self.update()
        self._idle.start()

    def fit(self, points, max_zoom=14):
        pts = [(la, lo) for la, lo in points if la is not None]
        if not pts:
            return
        if len(pts) == 1:
            self.set_view(pts[0][0], pts[0][1], min(max_zoom, 12))
            return
        lats = [p[0] for p in pts]
        lons = [p[1] for p in pts]
        for z in range(max_zoom, 1, -1):
            x0, y0 = ll2px(max(lats), min(lons), z)
            x1, y1 = ll2px(min(lats), max(lons), z)
            if (x1 - x0) < self.width() * 0.85 and (y1 - y0) < self.height() * 0.8:
                break
        cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
        lat, lon = px2ll(cx, cy, z)
        self.set_view(lat, lon, z)

    def set_stations(self, stations, max_age=None):
        self.stations = stations
        self.max_age = max_age
        self.update()

    def select(self, key):
        self.selected = key
        self.update()

    # ------------------------------------------------------------------ tiles
    def _tile_path(self, z, x, y):
        return os.path.join(self.cache_dir, str(z), str(x), f"{y}.png")

    def _get_tile(self, z, x, y, request=True):
        key = (z, x, y)
        pm = self.tiles.get(key)
        if pm is not None:
            self.tiles.move_to_end(key)
            return pm
        path = self._tile_path(z, x, y)
        if os.path.exists(path) and time.time() - os.path.getmtime(path) < 30 * 86400:
            pm = QPixmap(path)
            if not pm.isNull():
                self._store(key, pm)
                return pm
        if request and self.online and key not in self.pending and len(self.pending) < 8 \
                and time.time() - self.failed.get(key, 0) > 60:
            req = QNetworkRequest(QUrl(self.url.format(z=z, x=x, y=y)))
            req.setRawHeader(b"User-Agent", USER_AGENT)
            req.setTransferTimeout(15000)
            reply = self.nam.get(req)
            self.pending[key] = reply
            reply.finished.connect(lambda r=reply, k=key: self._tile_done(k, r))
        return None

    def _store(self, key, pm):
        self.tiles[key] = pm
        while len(self.tiles) > 600:
            self.tiles.popitem(last=False)

    def _tile_done(self, key, reply):
        self.pending.pop(key, None)
        if reply.error() != QNetworkReply.NetworkError.NoError:
            self.failed[key] = time.time()
            self.tile_errors += 1
            self.last_error = reply.errorString()
            reply.deleteLater()
            self.update()
            return
        data = bytes(reply.readAll())
        reply.deleteLater()
        pm = QPixmap()
        if not pm.loadFromData(data):
            self.failed[key] = time.time()
            self.tile_errors += 1
            self.last_error = "the map server sent something that isn't a picture"
            self.update()
            return
        self.tiles_ok += 1
        self._store(key, pm)
        path = self._tile_path(*key)
        try:
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, "wb") as fh:
                fh.write(data)
        except OSError:
            pass
        self.update()

    def clear_cache(self):
        import shutil
        self.tiles.clear()
        shutil.rmtree(self.cache_dir, ignore_errors=True)
        self.update()

    def _fallback(self, z, x, y):
        """Use a scaled-up piece of a parent tile while the real one loads."""
        for up in range(1, 5):
            pz = z - up
            if pz < 0:
                break
            k = 1 << up
            pm = self._get_tile(pz, x // k, y // k, request=False)
            if pm is not None:
                sub = TILE // k
                return pm, QRectF((x % k) * sub, (y % k) * sub, sub, sub)
        return None, None

    # ------------------------------------------------------------------ painting
    def paintEvent(self, ev):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        p.fillRect(self.rect(), QColor("#0d1b24"))
        ox, oy = self.origin()
        z = self.zoom
        n = 1 << z
        tx0, ty0 = int(math.floor(ox / TILE)), int(math.floor(oy / TILE))
        tx1, ty1 = int(math.floor((ox + self.width()) / TILE)), int(math.floor((oy + self.height()) / TILE))
        missing = 0
        for ty in range(ty0, ty1 + 1):
            if ty < 0 or ty >= n:
                continue
            for tx in range(tx0, tx1 + 1):
                x = tx % n
                dst = QRectF(tx * TILE - ox, ty * TILE - oy, TILE, TILE)
                pm = self._get_tile(z, x, ty)
                if pm is not None:
                    p.drawPixmap(dst, pm, QRectF(0, 0, TILE, TILE))
                else:
                    missing += 1
                    fpm, src = self._fallback(z, x, ty)
                    if fpm is not None:
                        p.drawPixmap(dst, fpm, src)
        if self.dim:
            p.fillRect(self.rect(), QColor(5, 12, 18, min(self.dim, 220)))
        if missing and not self.tiles:
            self._graticule(p)
        if self.show_rings and self.home:
            self._rings(p)
        now = time.time()
        if self.show_tracks:
            for st in self.stations:
                if len(st.track) > 1:
                    self._track(p, st, now)
        for st in sorted(self.stations, key=lambda s: (s.key == self.selected, s.last)):
            self._station(p, st, now)
        if self.home:
            self._home(p)
        sel = next((s for s in self.stations if s.key == self.selected), None)
        if sel:
            self._bubble(p, sel, now)
        self._overlays(p, missing)

    def _graticule(self, p):
        lat0, lon0 = self.to_ll(0, self.height())
        lat1, lon1 = self.to_ll(self.width(), 0)
        span = max(lon1 - lon0, 1e-6)
        step = next((s for s in (0.01, 0.02, 0.05, 0.1, 0.2, 0.5, 1, 2, 5, 10, 20, 30) if span / s <= 10), 30)
        p.setPen(QPen(QColor(60, 90, 110, 120), 1))
        p.setFont(QFont(self.font().family(), 8))
        lon = math.floor(lon0 / step) * step
        while lon <= lon1:
            x, _ = self.to_screen(lat0, lon)
            p.drawLine(QPointF(x, 0), QPointF(x, self.height()))
            p.drawText(QPointF(x + 3, self.height() - 22), f"{lon:.2f}°")
            lon += step
        lat = math.floor(lat0 / step) * step
        while lat <= lat1:
            _, y = self.to_screen(lat, lon0)
            p.drawLine(QPointF(0, y), QPointF(self.width(), y))
            p.drawText(QPointF(4, y - 3), f"{lat:.2f}°")
            lat += step

    def _mpp(self):
        return 156543.03392 * math.cos(math.radians(self.lat)) / (1 << self.zoom)

    def _rings(self, p):
        hx, hy = self.to_screen(*self.home)
        mpp = self._mpp()
        p.setFont(QFont(self.font().family(), 8))
        for mi in (1, 2, 5, 10, 25, 50, 100, 250):
            r = mi * 1609.34 / mpp
            if r < 30 or r > max(self.width(), self.height()) * 1.5:
                continue
            p.setPen(QPen(QColor(255, 255, 255, 70), 1, Qt.PenStyle.DashLine))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawEllipse(QPointF(hx, hy), r, r)
            p.setPen(QColor(255, 255, 255, 140))
            p.drawText(QPointF(hx + 4, hy - r - 3), f"{mi} mi")

    def _home(self, p):
        x, y = self.to_screen(*self.home)
        path = QPainterPath()
        path.moveTo(x, y - 10)
        path.lineTo(x + 9, y - 2)
        path.lineTo(x + 6, y - 2)
        path.lineTo(x + 6, y + 7)
        path.lineTo(x - 6, y + 7)
        path.lineTo(x - 6, y - 2)
        path.lineTo(x - 9, y - 2)
        path.closeSubpath()
        p.setPen(QPen(QColor("#0b1015"), 1.5))
        p.setBrush(QColor("#ff5a5a"))
        p.drawPath(path)

    def _alpha(self, st, now):
        if not self.max_age:
            return 255
        age = now - st.last
        return int(255 if age < self.max_age * 0.5 else max(70, 255 - 185 * (age / self.max_age - 0.5) * 2))

    def _track(self, p, st, now):
        col = QColor(CAT_COLORS.get(st.category, "#b0bec5"))
        col.setAlpha(int(self._alpha(st, now) * 0.6))
        path = QPainterPath()
        for i, (_, la, lo) in enumerate(st.track[-300:]):
            x, y = self.to_screen(la, lo)
            path.moveTo(x, y) if i == 0 else path.lineTo(x, y)
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(QPen(col, 2.2 if st.key == self.selected else 1.5))
        p.drawPath(path)
        p.setBrush(col)
        p.setPen(Qt.PenStyle.NoPen)
        for _, la, lo in st.track[-300:-1]:
            x, y = self.to_screen(la, lo)
            p.drawEllipse(QPointF(x, y), 1.8, 1.8)

    def _station(self, p, st, now):
        x, y = self.to_screen(st.lat, st.lon)
        if x < -60 or y < -40 or x > self.width() + 60 or y > self.height() + 40:
            return
        a = self._alpha(st, now)
        col = QColor(CAT_COLORS.get(st.category, "#b0bec5"))
        col.setAlpha(a)
        outline = QColor(8, 12, 16, a)
        sel = st.key == self.selected
        r = 8 if sel else 6.5
        p.setPen(QPen(QColor(255, 255, 255, a) if sel else outline, 2 if sel else 1.3))
        p.setBrush(col)
        cat = st.category
        if cat in ("vehicle", "air", "water", "person") and st.course is not None and (st.speed_mph or 0) > 1:
            ang = math.radians(st.course)
            pts = [(0, -r * 1.6), (r, r), (0, r * 0.4), (-r, r)]
            poly = QPolygonF([QPointF(x + px * math.cos(ang) - py * math.sin(ang),
                                      y + px * math.sin(ang) + py * math.cos(ang)) for px, py in pts])
            p.drawPolygon(poly)
        elif cat == "fixed":
            p.drawRect(QRectF(x - r, y - r, 2 * r, 2 * r))
        elif cat == "weather":
            p.drawPolygon(QPolygonF([QPointF(x, y - r * 1.3), QPointF(x + r * 1.3, y), QPointF(x, y + r * 1.3),
                                     QPointF(x - r * 1.3, y)]))
        elif cat == "infra":
            p.drawPolygon(QPolygonF([QPointF(x, y - r * 1.4), QPointF(x + r * 1.2, y + r),
                                     QPointF(x - r * 1.2, y + r)]))
        else:
            p.drawEllipse(QPointF(x, y), r, r)
        if st.is_object:
            p.setPen(QPen(QColor(255, 255, 255, a), 1))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawEllipse(QPointF(x, y), r + 3, r + 3)
        mine = self._is_mine(st)
        if mine:
            p.setPen(QPen(QColor(255, 196, 0, max(a, 200)), 2.5))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawEllipse(QPointF(x, y), r + 6, r + 6)
        if self.show_labels and (self.zoom >= 8 or sel or mine):
            f = QFont(self.font().family(), 8)
            f.setBold(True)
            p.setFont(f)
            fm = QFontMetrics(f)
            text = st.key
            wtxt = fm.horizontalAdvance(text) + 8
            box = QRectF(x + r + 4, y - 8, wtxt, 16)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(90, 64, 0, max(int(a * 0.9), 180)) if mine else QColor(8, 14, 20, int(a * 0.8)))
            p.drawRoundedRect(box, 3, 3)
            p.setPen(QColor(255, 226, 120, max(a, 200)) if mine else QColor(230, 240, 245, a))
            p.drawText(box, Qt.AlignmentFlag.AlignCenter, text)

    def _is_mine(self, st):
        if not self.mine:
            return False
        from .aprs import base_call
        return base_call(st.key) in self.mine or base_call(getattr(st, "src", "") or "") in self.mine

    def _bubble(self, p, st, now):
        x, y = self.to_screen(st.lat, st.lon)
        lines = [f"<b>{st.key}</b>" + (f"  (object by {st.src})" if st.is_object else ""), st.symbol_name]
        if st.comment:
            lines.append(st.comment[:60])
        info = [ago(now - st.last), f"{st.count} pkt"]
        if st.speed_mph is not None and st.speed_mph > 0.5:
            info.append(f"{st.speed_mph:.0f} mph" + (f" {compass(st.course)}" if st.course is not None else ""))
        if st.alt_ft is not None:
            info.append(f"{st.alt_ft:,.0f} ft")
        lines.append(" · ".join(info))
        if st.weather:
            w = st.weather
            parts = []
            if "temp_f" in w:
                parts.append(f"{w['temp_f']}°F")
            if "wind_mph" in w:
                parts.append(f"wind {w['wind_mph']} mph" + (f" from {compass(w['wind_dir'])}" if "wind_dir" in w else ""))
            if "humidity" in w:
                parts.append(f"{w['humidity']}% RH")
            if "pressure_mb" in w:
                parts.append(f"{w['pressure_mb']:.1f} mb")
            if parts:
                lines.append(", ".join(parts))
        if self.dist_brg:
            d, b = self.dist_brg(st)
            if d is not None:
                lines.append(f"{d:.1f} mi {compass(b)} ({b:.0f}°) from home")
        lines.append(f"{st.lat:.5f}, {st.lon:.5f}")
        if st.path:
            lines.append(f"via {st.path}")
        f = QFont(self.font().family(), 9)
        fb = QFont(f)
        fb.setBold(True)
        fm = QFontMetrics(f)
        plain = [l.replace("<b>", "").replace("</b>", "") for l in lines]
        w = max(fm.horizontalAdvance(l) for l in plain) + 20
        h = fm.height() * len(lines) + 14
        bx = min(max(x + 14, 6), self.width() - w - 6)
        by = min(max(y - h - 12, 6), self.height() - h - 30)
        p.setPen(QPen(QColor("#3b9bd1"), 1))
        p.setBrush(QColor(11, 18, 24, 235))
        p.drawRoundedRect(QRectF(bx, by, w, h), 6, 6)
        ty = by + 7 + fm.ascent()
        for i, l in enumerate(plain):
            p.setFont(fb if i == 0 else f)
            p.setPen(QColor("#ffffff") if i == 0 else QColor("#c9d6df"))
            p.drawText(QPointF(bx + 10, ty), l)
            ty += fm.height()

    def _overlays(self, p, missing):
        f = QFont(self.font().family(), 8)
        p.setFont(f)
        fm = QFontMetrics(f)
        # attribution (required by the OSM tile usage policy)
        attr = "© OpenStreetMap contributors"
        w = fm.horizontalAdvance(attr) + 10
        r = QRectF(self.width() - w, self.height() - 16, w, 16)
        p.fillRect(r, QColor(255, 255, 255, 180))
        p.setPen(QColor("#203040"))
        p.drawText(r, Qt.AlignmentFlag.AlignCenter, attr)
        # scale bar
        mpp = self._mpp()
        target = 110 * mpp / 1609.34
        nice = min((v for v in (0.1, 0.2, 0.5, 1, 2, 5, 10, 20, 50, 100, 200, 500, 1000, 2000) if v >= target * 0.5),
                   key=lambda v: abs(v - target), default=1000)
        px = nice * 1609.34 / mpp
        x0, y0 = 12, self.height() - 14
        p.setPen(QPen(QColor(255, 255, 255, 200), 2))
        p.drawLine(QPointF(x0, y0), QPointF(x0 + px, y0))
        p.drawLine(QPointF(x0, y0 - 4), QPointF(x0, y0))
        p.drawLine(QPointF(x0 + px, y0 - 4), QPointF(x0 + px, y0))
        p.drawText(QPointF(x0 + px + 6, y0 + 3), f"{nice:g} mi")
        # cursor position + status
        status = []
        if self._mouse is not None:
            la, lo = self.to_ll(*self._mouse)
            status.append(f"{la:.5f}, {lo:.5f}")
            if self.home:
                from .aprs import distance_bearing
                d, b = distance_bearing(self.home[0], self.home[1], la, lo)
                status.append(f"{d:.1f} mi {compass(b)}")
        status.append(f"zoom {self.zoom}")
        if missing and self.tile_errors and not self.tiles_ok:
            status.append("map background not loading — grid only")
        elif self.pending:
            status.append(f"loading {len(self.pending)} tiles…")
        txt = "  ·  ".join(status)
        w = fm.horizontalAdvance(txt) + 12
        r = QRectF(8, 8, w, 18)
        p.fillRect(r, QColor(8, 14, 20, 200))
        p.setPen(QColor("#c9d6df"))
        p.drawText(r, Qt.AlignmentFlag.AlignCenter, txt)
        # plain-English help in the middle when the map has nothing to show yet
        lines = []
        if not self.stations:
            lines += ["No APRS stations heard yet.",
                      "Stations appear here as Skywave decodes them: tune 144.390 MHz (US), NFM,",
                      "and set Decoder to “APRS / AX.25 (1200 baud)”. The Decode tab lists them too."]
        if missing and self.tile_errors and not self.tiles_ok:
            why = getattr(self, "last_error", "") or "no reply"
            lines += ["" if lines else None,
                      "The street map can't be downloaded (" + why[:90] + ").",
                      "Check the internet connection or firewall. Stations still show on the grid."]
        lines = [x for x in lines if x is not None]
        if lines:
            f2 = QFont(self.font().family(), 10)
            p.setFont(f2)
            fm2 = QFontMetrics(f2)
            lh = fm2.height() + 2
            bw = max(fm2.horizontalAdvance(x) for x in lines) + 28
            bh = lh * len(lines) + 16
            box = QRectF((self.width() - bw) / 2, (self.height() - bh) / 2, bw, bh)
            p.fillRect(box, QColor(8, 14, 20, 215))
            p.setPen(QPen(QColor("#3b9bd1"), 1))
            p.drawRect(box)
            p.setPen(QColor("#e6eef4"))
            for i, x in enumerate(lines):
                p.drawText(QRectF(box.left(), box.top() + 8 + i * lh, bw, lh), Qt.AlignmentFlag.AlignCenter, x)

    # ------------------------------------------------------------------ input
    def _hit(self, sx, sy):
        best, bd = None, 14
        for st in self.stations:
            x, y = self.to_screen(st.lat, st.lon)
            d = math.hypot(x - sx, y - sy)
            if d < bd:
                best, bd = st, d
        return best

    def mousePressEvent(self, ev):
        if ev.button() == Qt.MouseButton.LeftButton:
            self._drag = (ev.position().x(), ev.position().y(), *ll2px(self.lat, self.lon, self.zoom))
            self._moved = False

    def mouseMoveEvent(self, ev):
        self._mouse = (ev.position().x(), ev.position().y())
        if self._drag:
            sx, sy, cx, cy = self._drag
            dx, dy = ev.position().x() - sx, ev.position().y() - sy
            if abs(dx) + abs(dy) > 3:
                self._moved = True
            self.lat, self.lon = px2ll(cx - dx, cy - dy, self.zoom)
            self.lon = ((self.lon + 180) % 360) - 180
            self._idle.start()
        self.update()

    def mouseReleaseEvent(self, ev):
        if ev.button() == Qt.MouseButton.LeftButton and self._drag and not self._moved:
            st = self._hit(ev.position().x(), ev.position().y())
            self.selected = st.key if st else None
            if st:
                self.stationClicked.emit(st.key)
            self.update()
        self._drag = None

    def mouseDoubleClickEvent(self, ev):
        self.zoom_at(ev.position().x(), ev.position().y(), +1)

    def wheelEvent(self, ev):
        self.zoom_at(ev.position().x(), ev.position().y(), 1 if ev.angleDelta().y() > 0 else -1)

    def leaveEvent(self, ev):
        self._mouse = None
        self.update()

    def keyPressEvent(self, ev):
        k = ev.key()
        if k in (Qt.Key.Key_Plus, Qt.Key.Key_Equal):
            self.zoom_at(self.width() / 2, self.height() / 2, 1)
        elif k == Qt.Key.Key_Minus:
            self.zoom_at(self.width() / 2, self.height() / 2, -1)
        else:
            super().keyPressEvent(ev)

    def contextMenuEvent(self, ev):
        la, lo = self.to_ll(ev.pos().x(), ev.pos().y())
        m = QMenu(self)
        m.addAction("Set my home location here", lambda: self.homeRequested.emit(la, lo))
        m.addAction("Centre here", lambda: self.set_view(la, lo))
        m.addAction(f"Copy {la:.5f}, {lo:.5f}", lambda: QApplication.clipboard().setText(f"{la:.5f}, {lo:.5f}"))
        from PyQt6.QtGui import QDesktopServices
        m.addAction("Open this spot in OpenStreetMap", lambda: QDesktopServices.openUrl(
            QUrl(f"https://www.openstreetmap.org/?mlat={la:.5f}&mlon={lo:.5f}#map={self.zoom}/{la:.5f}/{lo:.5f}")))
        m.exec(ev.globalPos())
