"""Draws the app icon and writes it as packaging/icon.ico (several sizes, PNG inside)."""
import os
import struct
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from PySide6.QtCore import QBuffer, QIODevice, QPointF, QRectF, Qt
from PySide6.QtGui import QGuiApplication, QImage, QPainter

app = QGuiApplication([])
from detroit_coop import theme as T


def png(size):
    img = QImage(size, size, QImage.Format.Format_ARGB32)
    img.fill(Qt.GlobalColor.transparent)
    p = QPainter(img)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.scale(size / 64, size / 64)
    p.fillRect(QRectF(4, 4, 56, 56), T.ACCENT)
    T.poly(p, [(4, 60), (32, 4), (60, 60)], T.shade(T.ACCENT, 22))
    T.poly(p, [(32, 4), (60, 4), (60, 60)], T.shade(T.ACCENT, -14))
    T.triangle(p, QPointF(33, 34), 20, T.WHITE)
    p.end()
    buf = QBuffer()
    buf.open(QIODevice.OpenModeFlag.WriteOnly)
    img.save(buf, "PNG")
    return bytes(buf.data())


sizes = (16, 24, 32, 48, 64, 128, 256)
images = [png(s) for s in sizes]
out = os.path.join(os.path.dirname(os.path.abspath(__file__)), "icon.ico")
with open(out, "wb") as fh:
    fh.write(struct.pack("<HHH", 0, 1, len(sizes)))
    offset = 6 + 16 * len(sizes)
    for size, data in zip(sizes, images):
        fh.write(struct.pack("<BBBBHHII", size % 256, size % 256, 0, 0, 1, 32, len(data), offset))
        offset += len(data)
    for data in images:
        fh.write(data)
print(out)
