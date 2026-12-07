"""Shared look of the app window and the overlays: colours, type, drawing helpers.

The shapes follow the game's own menus: a pale background of large triangles, thin dark
type mixed with bold, blue bars whose right end is a strip of triangles in different
shades, and corner brackets around whatever is selected. Everything is drawn here in
code; the only pictures are the optional character portraits (see portraits.py).
"""
from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QFont, QFontMetricsF, QLinearGradient, QPainter, QPainterPath, QPen, QPolygonF

# the app window (light, like the pause menu and the flowchart)
BG = QColor(226, 228, 232)
INK = QColor(22, 26, 32)
TEXT = INK
DIM = QColor(22, 26, 32, 150)
FAINT = QColor(22, 26, 32, 85)
LINE = QColor(22, 26, 32, 40)
LINE_HI = QColor(22, 26, 32, 120)
PANEL = QColor(255, 255, 255, 120)
PANEL_HI = QColor(255, 255, 255, 205)
WHITE = QColor(255, 255, 255)
ACCENT = QColor(31, 122, 196)
GOOD = QColor(0, 150, 110)
WARN = QColor(214, 140, 0)
BAD = QColor(205, 50, 50)
TILE = QColor(70, 76, 86)               # the dark square behind a button symbol
# the overlays (on top of the game: a white plate and dark rows, like the scan prompts)
PLATE = QColor(255, 255, 255, 246)
ROW = QColor(8, 10, 14, 208)

MODELS = {"Connor": "RK800", "Kara": "AX400", "Markus": "RK200"}
ROLES = {"Connor": "The investigator", "Kara": "The caretaker", "Markus": "The leader"}
# Also used as light-bar colours; the first two are the defaults in config.py.
PLAYER_COLORS = [(0, 110, 255), (255, 70, 0), (0, 205, 150), (235, 60, 125), (250, 200, 40), (165, 100, 255)]
# How much lighter (+) or darker (-) than the bar each triangle of a facet strip is.
FACET_SHADES = (10, 20, -9, 15, 6, 24, -6, 12)


def font(size, weight="light", spacing=0.0):
    """Century Gothic is the closest installed face to the game's; Segoe UI is the fallback."""
    f = QFont("Century Gothic")
    f.setFamilies(["Century Gothic", "Segoe UI"])
    f.setPointSizeF(size)
    f.setWeight({"light": QFont.Weight.Light, "normal": QFont.Weight.Normal,
                 "semibold": QFont.Weight.Bold, "bold": QFont.Weight.Bold}[weight])
    if spacing:
        f.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, spacing)
    f.setHintingPreference(QFont.HintingPreference.PreferNoHinting)
    return f


def color_of(rgb, alpha=255):
    """Player colours are stored as light-bar values; lift very dark ones so they read on screen."""
    c = QColor(int(rgb[0]), int(rgb[1]), int(rgb[2]))
    if c.lightness() < 95:
        c = c.lighter(140)
    c.setAlpha(alpha)
    return c


def ink_of(color):
    """A player colour dark enough to be read as text on the pale window."""
    c = QColor(color)
    return c.darker(135) if c.lightness() > 140 else c


def on(color):
    """The colour for text on top of a bar of this colour: white, or dark on a very light bar."""
    c = QColor(color)
    return INK if 0.299 * c.red() + 0.587 * c.green() + 0.114 * c.blue() > 165 else WHITE


def with_alpha(color, factor):
    c = QColor(color)
    c.setAlphaF(max(0.0, min(1.0, c.alphaF() * factor)))
    return c


def shade(color, amount):
    return color.lighter(100 + amount) if amount >= 0 else color.darker(100 - amount)


def poly(p, points, color):
    path = QPainterPath()
    path.addPolygon(QPolygonF([QPointF(x, y) for x, y in points]))
    path.closeSubpath()
    p.fillPath(path, color)


def triangle(p, center, size, color, pointing="right"):
    x, y, s = center.x(), center.y(), size
    pts = {"right": [(x - s * 0.5, y - s * 0.6), (x + s * 0.6, y), (x - s * 0.5, y + s * 0.6)],
           "down": [(x - s * 0.6, y - s * 0.5), (x + s * 0.6, y - s * 0.5), (x, y + s * 0.6)]}[pointing]
    poly(p, pts, color)


def faceted_bar(p, rect, color, seed=0, facets=5):
    """The game's button: a plain bar whose right end is a strip of equal triangles, edge
    to edge, each in its own shade. The strip ends in half a triangle exactly on the right
    edge, so every piece is a whole triangle and nothing is cut off."""
    body = QLinearGradient(rect.topLeft(), rect.topRight())
    body.setColorAt(0.0, color.darker(114))
    body.setColorAt(1.0, color)
    p.fillRect(rect, body)
    h = rect.height()
    step = h * 0.5774                    # half the base of a triangle as high as the bar
    count = min(facets, int(rect.width() * 0.6 / step) - 1)
    if count < 1:
        return
    top, bottom = rect.top(), rect.bottom()
    start = rect.right() - (count + 1) * step
    p.save()
    p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    for i in range(count):
        x = start + i * step
        tone = shade(color, FACET_SHADES[(seed + i) % len(FACET_SHADES)])
        if i % 2 == 0:                   # standing on its base
            poly(p, [(x, bottom), (x + step, top), (x + 2 * step, bottom)], tone)
        else:                            # hanging from its base
            poly(p, [(x, top), (x + step, bottom), (x + 2 * step, top)], tone)
    # the half triangle that closes the strip on the bar's edge
    x = rect.right() - step
    tone = shade(color, FACET_SHADES[(seed + count) % len(FACET_SHADES)])
    if count % 2 == 0:
        poly(p, [(x, bottom), (rect.right(), top), (rect.right(), bottom)], tone)
    else:
        poly(p, [(x, top), (rect.right(), top), (rect.right(), bottom)], tone)
    p.restore()


def brackets(p, rect, color, gap=7, arm=10, dots=True, width=1.5):
    """The game's selection marker: corner brackets a little outside, dots on the edges."""
    r = rect.adjusted(-gap, -gap, gap, gap)
    p.save()
    p.setPen(QPen(color, width, Qt.PenStyle.SolidLine, Qt.PenCapStyle.SquareCap))
    for x, sx in ((r.left(), 1), (r.right(), -1)):
        for y, sy in ((r.top(), 1), (r.bottom(), -1)):
            p.drawLine(QPointF(x, y), QPointF(x + arm * sx, y))
            p.drawLine(QPointF(x, y), QPointF(x, y + arm * sy))
    if dots:
        for cx, cy in ((rect.center().x(), rect.top()), (rect.center().x(), rect.bottom()),
                       (rect.left(), rect.center().y()), (rect.right(), rect.center().y())):
            p.fillRect(QRectF(cx - 2.5, cy - 2.5, 5, 5), color)
    p.restore()


def plus(p, x, y, color, size=5):
    p.save()
    p.setPen(QPen(color, 1))
    p.drawLine(QPointF(x - size, y), QPointF(x + size, y))
    p.drawLine(QPointF(x, y - size), QPointF(x, y + size))
    p.restore()


def micro(p, x, y, text, color, align_right=False):
    """The tiny technical labels scattered over the game's menus."""
    p.setFont(font(5.2, "bold", 0.8))
    p.setPen(color)
    box = QRectF(x - 140, y, 140, 11) if align_right else QRectF(x, y, 140, 11)
    p.drawText(box, Qt.AlignmentFlag.AlignVCenter | (Qt.AlignmentFlag.AlignRight if align_right
                                                    else Qt.AlignmentFlag.AlignLeft), text)


def rich(p, rect, parts, size, spacing=0.6, align="left"):
    """One line that mixes thin and bold words, as the game does ("FIND DEVIANT").
    parts: (text, bold, colour). The type shrinks a little before anything is cut.
    Returns the width that was drawn."""
    scale = 1.0
    while True:
        fonts = [font(size * scale, "bold" if bold else "light", spacing) for _, bold, _ in parts]
        widths = [QFontMetricsF(f).horizontalAdvance(text) for f, (text, _, _) in zip(fonts, parts)]
        total = sum(widths)
        if total <= rect.width() or scale <= 0.72:
            break
        scale -= 0.07
    x = {"left": rect.left(), "right": rect.right() - total, "center": rect.center().x() - total / 2}[align]
    p.save()
    if total > rect.width():
        p.setClipRect(rect.adjusted(0, -6, 0, 6), Qt.ClipOperation.IntersectClip)
        x = rect.left()
    for f, (text, _, color), width in zip(fonts, parts, widths):
        p.setFont(f)
        p.setPen(color)
        p.drawText(QRectF(x, rect.top(), width + 8, rect.height()), Qt.AlignmentFlag.AlignVCenter, text)
        x += width
    p.restore()
    return min(total, rect.width())


def para(rect, lean):
    """A parallelogram like the flowchart's pictures: the bottom edge sits `lean` further right."""
    path = QPainterPath()
    path.addPolygon(QPolygonF([QPointF(rect.left(), rect.top()), QPointF(rect.right() - lean, rect.top()),
                               QPointF(rect.right(), rect.bottom()), QPointF(rect.left() + lean, rect.bottom())]))
    path.closeSubpath()
    return path


def facets_bg(p, rect):
    """The pale background of large overlapping triangles."""
    w, h = rect.width(), rect.height()
    shapes = (((-0.05, 0.0), (0.40, 0.0), (0.18, 0.62)), ((0.30, 1.0), (0.56, 0.10), (0.84, 1.0)),
              ((0.50, 0.0), (0.98, 0.0), (0.74, 0.55)), ((0.70, 1.0), (1.05, 0.30), (1.05, 1.0)),
              ((-0.05, 0.40), (0.20, 1.0), (-0.05, 1.0)), ((0.18, 0.62), (0.40, 0.0), (0.56, 0.10)))
    tones = (QColor(255, 255, 255, 120), QColor(120, 126, 136, 32), QColor(255, 255, 255, 90),
             QColor(120, 126, 136, 24), QColor(255, 255, 255, 70), QColor(120, 126, 136, 18))
    p.save()
    p.setClipRect(rect)
    for points, tone in zip(shapes, tones):
        poly(p, [(rect.left() + x * w, rect.top() + y * h) for x, y in points], tone)
    p.restore()


def glyph(p, center, radius, kind, color, fill=None):
    """The confirm button of a controller: A in a ring for Xbox, a cross in a ring for PlayStation."""
    p.save()
    p.setPen(QPen(color, max(1.2, radius * 0.11)))
    p.setBrush(fill if fill is not None else Qt.BrushStyle.NoBrush)
    p.drawEllipse(center, radius, radius)
    if kind == "playstation":
        d = radius * 0.42
        p.setPen(QPen(color, max(1.4, radius * 0.14), Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        p.drawLine(QPointF(center.x() - d, center.y() - d), QPointF(center.x() + d, center.y() + d))
        p.drawLine(QPointF(center.x() - d, center.y() + d), QPointF(center.x() + d, center.y() - d))
    else:
        p.setFont(font(radius * 0.9, "bold"))
        p.setPen(color)
        box = QRectF(center.x() - radius, center.y() - radius, radius * 2, radius * 2)
        p.drawText(box, Qt.AlignmentFlag.AlignCenter, "A")
    p.restore()


def symbol_tile(p, rect, kind, action):
    """A button hint as the game shows it: a dark square with the button's symbol.
    action: 'move', 'accept', 'back' or 'start'."""
    p.save()
    p.fillRect(rect, TILE)
    c = rect.center()
    r = rect.width() * 0.25
    if action == "move":                  # the d-pad
        arm, half = r * 1.25, r * 0.42
        p.fillRect(QRectF(c.x() - arm, c.y() - half, arm * 2, half * 2), WHITE)
        p.fillRect(QRectF(c.x() - half, c.y() - arm, half * 2, arm * 2), WHITE)
    elif action == "start":
        p.setPen(QPen(WHITE, 1.6))
        for dy in (-r * 0.8, 0, r * 0.8):
            p.drawLine(QPointF(c.x() - r, c.y() + dy), QPointF(c.x() + r, c.y() + dy))
    elif kind == "playstation":
        if action == "accept":
            p.setPen(QPen(QColor(125, 205, 235), 1.7))
            p.drawLine(QPointF(c.x() - r, c.y() - r), QPointF(c.x() + r, c.y() + r))
            p.drawLine(QPointF(c.x() - r, c.y() + r), QPointF(c.x() + r, c.y() - r))
        else:
            p.setPen(QPen(QColor(245, 150, 150), 1.7))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawEllipse(c, r * 1.05, r * 1.05)
    else:
        p.setFont(font(rect.height() * 0.42, "bold"))
        p.setPen(QColor(130, 215, 110) if action == "accept" else QColor(245, 120, 110))
        p.drawText(rect, Qt.AlignmentFlag.AlignCenter, "A" if action == "accept" else "B")
    p.restore()


def lock(p, center, size, color):
    """The small padlock of a locked entry."""
    p.save()
    p.fillRect(QRectF(center.x() - size / 2, center.y() - size * 0.08, size, size * 0.62), color)
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.setPen(QPen(color, max(1.2, size * 0.16)))
    p.drawArc(QRectF(center.x() - size * 0.28, center.y() - size * 0.52, size * 0.56, size * 0.9), 0, 180 * 16)
    p.restore()


def button_word(kind):
    return "CROSS" if kind == "playstation" else "A"


def ease_out(t):
    t = max(0.0, min(1.0, t))
    return 1 - (1 - t) ** 3


def ease_in_out(t):
    t = max(0.0, min(1.0, t))
    return 4 * t ** 3 if t < 0.5 else 1 - (-2 * t + 2) ** 3 / 2
