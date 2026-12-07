"""Character pictures for the app window and the overlays.

A picture is any image file in the `portraits` folder named after the character:
connor.png, kara.jpg, markus.png ... (png, jpg, jpeg, bmp). Replace a file and the app
picks the new one up by itself. A character without a picture gets a drawn stand-in.

Pictures are cut to fill the space they are shown in. The cut keeps the horizontal
centre and the upper part, so a picture works best with the face in the upper middle.
"""
import os
import time

from PySide6.QtCore import QPointF, QRect, QRectF, Qt
from PySide6.QtGui import QColor, QImage, QImageReader, QLinearGradient, QPainter, QPen, QPixmap

from . import paths

FOLDER = paths.file("portraits")
EXTENSIONS = (".png", ".jpg", ".jpeg", ".bmp")
FOCUS = (0.5, 0.18)           # which part survives the cut: 0 = left/top, 1 = right/bottom
TIGHT = 0.66                  # small tiles only use this share of the width, from the top: the face
RECHECK = 2.0                 # seconds between looks at the folder

_files = {}                   # character -> (checked at, path or None, modified time)
_images = {}                  # path -> (modified time, QImage)
_scaled = {}                  # (path, modified time, width, height, tight) -> QPixmap


def path_of(character):
    """The picture file for a character, or None."""
    for ext in EXTENSIONS:
        path = os.path.join(FOLDER, character.lower() + ext)
        if os.path.isfile(path):
            return path
    return None


def _current(character):
    now = time.monotonic()
    known = _files.get(character)
    if known and now - known[0] < RECHECK:
        return known[1], known[2]
    path = path_of(character)
    try:
        changed = os.path.getmtime(path) if path else 0.0
    except OSError:
        path, changed = None, 0.0
    _files[character] = (now, path, changed)
    return path, changed


def image(character):
    path, changed = _current(character)
    if not path:
        return None, None
    cached = _images.get(path)
    if cached and cached[0] == changed:
        return cached[1], (path, changed)
    reader = QImageReader(path)
    reader.setAutoTransform(True)
    img = reader.read()
    if img.isNull():
        img = None
    _images[path] = (changed, img)
    for key in [k for k in _scaled if k[0] == path]:
        del _scaled[key]
    return img, (path, changed)


def has(character):
    return image(character)[0] is not None


def pixmap(character, width, height, tight=False):
    """The picture cut and scaled to exactly width x height pixels, or None.
    tight: zoom in on the face (for the small tiles in the overlays)."""
    img, stamp = image(character)
    width, height = max(1, int(round(width))), max(1, int(round(height)))
    if img is None:
        return None
    key = stamp + (width, height, tight)
    if key not in _scaled:
        # the area the cut may use: everything, or the upper middle for a tight cut
        area_w = img.width() * (TIGHT if tight else 1.0)
        area_x = (img.width() - area_w) * FOCUS[0]
        scale = max(width / area_w, height / img.height())
        part_w, part_h = min(area_w, width / scale), min(img.height(), height / scale)
        left = area_x + (area_w - part_w) * FOCUS[0]
        top = (img.height() - part_h) * (0.0 if tight else FOCUS[1])
        part = img.copy(QRect(int(left), int(top), max(1, int(part_w)), max(1, int(part_h))))
        part = part.scaled(width, height, Qt.AspectRatioMode.IgnoreAspectRatio,
                           Qt.TransformationMode.SmoothTransformation)
        if len(_scaled) > 64:
            _scaled.clear()
        _scaled[key] = QPixmap.fromImage(part)
    return _scaled[key]


def _stand_in(p, rect, color):
    """A plain android bust, for a character without a picture."""
    p.save()
    p.setClipRect(rect)
    back = QLinearGradient(rect.topLeft(), rect.bottomLeft())
    back.setColorAt(0, QColor(30, 41, 60))
    back.setColorAt(1, QColor(10, 14, 22))
    p.fillRect(rect, back)
    size = min(rect.width(), rect.height() * 0.8)
    cx = rect.center().x()
    head = QPointF(cx, rect.top() + rect.height() * 0.40)
    r = size * 0.21
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QColor(255, 255, 255, 30))
    p.drawEllipse(head, r * 0.86, r * 1.08)
    p.drawRoundedRect(QRectF(cx - size * 0.45, head.y() + r * 1.42, size * 0.9, rect.height()),
                      size * 0.22, size * 0.22)
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.setPen(QPen(color, max(1.2, size * 0.022)))
    p.drawEllipse(QPointF(cx + r * 0.6, head.y() - r * 0.28), r * 0.17, r * 0.17)
    p.restore()


def draw(p, rect, character, color, zoom=None, tight=False):
    """Fill rect with the character's picture (or the stand-in).
    zoom = real pixels per unit of the painter, so the picture is scaled only once."""
    if zoom is None:
        zoom = p.device().devicePixelRatioF()
    pm = pixmap(character, rect.width() * zoom, rect.height() * zoom, tight)
    if pm is None:
        _stand_in(p, rect, color)
        return False
    p.save()
    p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
    p.drawPixmap(rect, pm, QRectF(pm.rect()))
    p.restore()
    return True
