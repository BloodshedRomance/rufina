"""Draw the macOS icon: the fox on a rounded tile. Usage: make_icon.py OUT.iconset"""

import os
import sys

from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QColor, QGuiApplication, QImage, QPainter
from PySide6.QtSvg import QSvgRenderer

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
app = QGuiApplication([])
fox = QSvgRenderer(os.path.join(os.path.dirname(__file__), "../src/rufina/rufina.svg"))
os.makedirs(sys.argv[1], exist_ok=True)
for size in (16, 32, 128, 256, 512):
    for scale in (1, 2):
        n = size * scale
        image = QImage(n, n, QImage.Format.Format_ARGB32_Premultiplied)
        image.fill(Qt.GlobalColor.transparent)
        p = QPainter(image)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor("#241310"))
        tile = QRectF(n * 0.1, n * 0.1, n * 0.8, n * 0.8)
        p.drawRoundedRect(tile, n * 0.18, n * 0.18)
        fox.render(p, tile.adjusted(n * 0.05, n * 0.05, -n * 0.05, -n * 0.05))
        p.end()
        suffix = "@2x" if scale == 2 else ""
        image.save(f"{sys.argv[1]}/icon_{size}x{size}{suffix}.png")
