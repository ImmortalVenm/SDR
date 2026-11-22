"""Render the Skywave app icon (PNG + multi-size ICO). Run once; outputs are committed."""
import os
import sys

from PyQt6.QtCore import QPointF, QRectF, Qt
from PyQt6.QtGui import QColor, QGuiApplication, QImage, QLinearGradient, QPainter, QPainterPath, QPen

OUT = os.path.join(os.path.dirname(__file__), "..", "skywave", "resources")


def render(size=512):
    img = QImage(size, size, QImage.Format.Format_ARGB32)
    img.fill(Qt.GlobalColor.transparent)
    p = QPainter(img)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    s = size / 512
    bg = QLinearGradient(0, 0, 0, size)
    bg.setColorAt(0, QColor("#12324a"))
    bg.setColorAt(1, QColor("#060b10"))
    p.setBrush(bg)
    p.setPen(Qt.PenStyle.NoPen)
    p.drawRoundedRect(QRectF(16 * s, 16 * s, 480 * s, 480 * s), 96 * s, 96 * s)
    # waterfall stripes
    for i, (x, w, c) in enumerate([(150, 34, "#ff8a3d"), (300, 22, "#ffd166"), (360, 14, "#e85d75")]):
        g = QLinearGradient(0, 300 * s, 0, 470 * s)
        col = QColor(c)
        g.setColorAt(0, col)
        col2 = QColor(c)
        col2.setAlpha(0)
        g.setColorAt(1, col2)
        p.setBrush(g)
        p.drawRect(QRectF((x - w / 2) * s, 300 * s, w * s, 170 * s))
    # spectrum trace
    path = QPainterPath(QPointF(56 * s, 290 * s))
    pts = [(100, 286), (128, 280), (140, 200), (150, 120), (160, 200), (172, 280), (260, 284), (290, 270),
           (300, 190), (310, 270), (350, 282), (360, 230), (370, 282), (456, 288)]
    for x, y in pts:
        path.lineTo(QPointF(x * s, y * s))
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.setPen(QPen(QColor("#5cf2b0"), 14 * s, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap,
                  Qt.PenJoinStyle.RoundJoin))
    p.drawPath(path)
    # tuning line
    p.setPen(QPen(QColor("#ff5a5a"), 8 * s))
    p.drawLine(QPointF(150 * s, 70 * s), QPointF(150 * s, 470 * s))
    p.end()
    return img


if __name__ == "__main__":
    app = QGuiApplication(sys.argv)
    arrows_only = "--arrows" in sys.argv
if __name__ == "__main__" and "--arrows" not in sys.argv:
    os.makedirs(OUT, exist_ok=True)
    big = render(512)
    big.save(os.path.join(OUT, "skywave.png"))
    render(256).save(os.path.join(OUT, "skywave-256.png"))
    from PIL import Image
    im = Image.open(os.path.join(OUT, "skywave.png"))
    im.save(os.path.join(OUT, "skywave.ico"), sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)])
    print("icons written to", os.path.abspath(OUT))


def arrows():
    """Small spin-box/combo arrows used by the dark stylesheet (Qt's defaults vanish on dark styles)."""
    from PyQt6.QtGui import QPolygonF
    for name, pts in (("arrow-up", [(1, 6), (5, 2), (9, 6)]), ("arrow-down", [(1, 3), (5, 7), (9, 3)])):
        for suffix, col in (("", "#9fb3c2"), ("-disabled", "#3c4b56")):
            img = QImage(20, 20, QImage.Format.Format_ARGB32)   # drawn at 2x for HiDPI
            img.fill(Qt.GlobalColor.transparent)
            p = QPainter(img)
            p.setRenderHint(QPainter.RenderHint.Antialiasing)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(col))
            p.drawPolygon(QPolygonF([QPointF(x * 2, y * 2) for x, y in pts]))
            p.end()
            img.save(os.path.join(OUT, f"{name}{suffix}.png"))


if __name__ == "__main__" and "--arrows" in sys.argv:
    arrows()
