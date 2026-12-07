"""On-screen overlays shown on top of the game.

Two small always-on-top cards in one corner of the screen. They never take focus and
let every click through:
  Banner     - appears when control changes hands.
  ClaimPanel - appears when a character nobody owns shows up, and the players choose
               who takes it by holding their confirm button.

They are drawn like the game's own objective prompts: a white plate with thin and bold
words, dark rows underneath, corner brackets, and the character's picture in brackets.

The drawing is in plain functions (paint_banner, paint_claim) that take a time in seconds,
so a frame can be rendered to an image without opening a window.
"""
import time

from PySide6.QtCore import QPointF, QRectF, Qt, QTimer
from PySide6.QtGui import QColor, QGuiApplication, QPainter, QPen
from PySide6.QtWidgets import QWidget

from . import portraits
from . import theme as T

PICTURE = QRectF(6, 8, 62, 78)            # the character's picture
PLATE_RECT = QRectF(84, 8, 252, 36)       # the white plate
ROW_X, ROW_W, ROW_H, ROW_GAP = 102, 214, 36, 4
BANNER_SIZE = (352, 94)
CLAIM_SIZE = (352, 166)
MARGIN = 28                               # distance from the screen edges
OUT = 0.32                                # seconds a card takes to leave
CORNERS = ("top-right", "top-left", "bottom-right", "bottom-left")
BRACKET = QColor(255, 255, 255, 235)


def _stage(t, start, length):
    """0..1: how far one part of the entrance has come."""
    return T.ease_out((t - start) / length)


def _leaving(t, total):
    """1 while the card is there, falling to 0 over its last moments."""
    if t < 0 or t > total:
        return 0.0
    if t > total - OUT:
        return 1.0 - T.ease_in_out((t - (total - OUT)) / OUT)
    return 1.0


def _picture(p, data, color, t, alpha):
    if not data.get("character"):
        return
    a = _stage(t, 0.16, 0.30)
    if a <= 0:
        return
    p.save()
    p.setOpacity(alpha * a)
    portraits.draw(p, PICTURE, data["character"], color, data.get("zoom"), tight=True)
    p.setOpacity(alpha * min(1.0, a * 1.5))
    T.brackets(p, PICTURE, BRACKET, gap=4 + (1 - a) * 10, arm=8, dots=False, width=1.3)
    p.restore()


def _plate(p, parts, tag, t):
    """The brackets open from the middle, then the white plate wipes in behind a bright edge."""
    r = PLATE_RECT
    spread = _stage(t, 0.0, 0.22)
    wipe = _stage(t, 0.10, 0.30)
    half = r.width() / 2 * spread
    frame = QRectF(r.center().x() - half, r.top(), half * 2, r.height())
    T.brackets(p, frame, BRACKET, gap=5, arm=7, dots=False, width=1.2)
    p.save()
    p.setPen(QPen(T.with_alpha(BRACKET, spread), 1.2))
    for dx in (5.5, 9.5):                 # the double line on the plate's right
        p.drawLine(QPointF(frame.right() + dx, r.top() - 2), QPointF(frame.right() + dx, r.bottom() + 2))
    p.restore()
    if wipe <= 0:
        return
    edge = r.left() + r.width() * wipe
    p.save()
    p.setClipRect(QRectF(r.left(), r.top() - 1, edge - r.left(), r.height() + 2), Qt.ClipOperation.IntersectClip)
    p.fillRect(r, T.PLATE)
    p.fillRect(QRectF(r.right() - 11, r.top(), 3, r.height()), T.INK)       # the plate's end stripes
    p.fillRect(QRectF(r.right() - 5, r.top(), 1, r.height()), T.INK)
    room = r.width() - 14 - 20 - (34 if tag else 0)
    T.rich(p, QRectF(r.left() + 14, r.top(), room, r.height()), parts, 10.5)
    if tag:
        T.micro(p, r.right() - 16, r.top() + 4, tag, T.DIM, align_right=True)
    p.restore()
    if wipe < 1:
        p.fillRect(QRectF(edge - 1, r.top() - 3, 2, r.height() + 6), T.WHITE)


def _row_rect(index):
    top = PLATE_RECT.bottom() + 6 + index * (ROW_H + ROW_GAP)
    return QRectF(ROW_X, top, ROW_W, ROW_H)


def _row(p, rect, color, glyph, parts, fill=0.0, locked=False):
    """A dark row under the plate, like the prompt's sub-tasks."""
    if locked:                            # the game's locked entry
        p.fillRect(rect, T.with_alpha(T.ROW, 0.6))
        T.lock(p, QPointF(rect.left() + 24, rect.center().y()), 11, QColor(255, 255, 255, 170))
        T.rich(p, QRectF(rect.left() + 42, rect.top(), 80, rect.height()),
               [("[...]", True, QColor(255, 255, 255, 170))], 9)
        return
    p.fillRect(rect, T.ROW)
    if fill > 0:
        width = rect.width() * min(1.0, fill)
        p.fillRect(QRectF(rect.left(), rect.top(), width, rect.height()), T.with_alpha(color, 0.72))
        if fill < 1:
            p.fillRect(QRectF(rect.left() + width - 1.5, rect.top(), 1.5, rect.height()), T.WHITE)
    else:
        p.fillRect(QRectF(rect.left(), rect.top(), 3, rect.height()), color)
    left = rect.left() + 14
    if glyph:
        T.glyph(p, QPointF(rect.left() + 24, rect.center().y()), 9, glyph, T.WHITE)
        left = rect.left() + 44
    T.rich(p, QRectF(left, rect.top(), rect.right() - left - 10, rect.height()), parts, 9)


def _rows_in(p, t, index, alpha):
    """Start drawing a row: it drops out from under the plate. Returns False while it is hidden."""
    a = _stage(t, 0.26 + index * 0.08, 0.26)
    if a <= 0:
        return False
    p.save()
    p.setOpacity(alpha * a)
    p.translate(0, -(1 - a) * 12)
    return True


def _setup(p, alpha):
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.setRenderHint(QPainter.RenderHint.TextAntialiasing)
    p.setOpacity(alpha)


def paint_banner(p, w, h, data, t):
    """data: label, title, tag, lead, player, color (QColor), glyph ('xbox'/'playstation'/None),
    character (for the picture, or None), seconds, zoom."""
    alpha = _leaving(t, data.get("seconds", 2.8))
    if alpha <= 0:
        return
    _setup(p, alpha)
    color = data["color"]
    _picture(p, data, color, t, alpha)
    _plate(p, [(data.get("label", "") + "  ", False, T.INK), (data.get("title", ""), True, T.INK)],
           data.get("tag", ""), t)
    if _rows_in(p, t, 0, alpha):
        parts = [(data["lead"] + "  ", False, QColor(255, 255, 255, 220))] if data.get("lead") else []
        parts.append((data.get("player", ""), True, color.lighter(128)))
        _row(p, _row_rect(0), color, data.get("glyph"), parts)
        p.restore()


def claim_end(data):
    """The moment (in seconds since it appeared) the choice card is gone."""
    done = data.get("t_done")
    return done + 2.0 if done is not None else data.get("timeout_s", 20) + 0.4


def paint_claim(p, w, h, data, t):
    """data: character, tag, players [{name, color, glyph}], progress [a, b], timeout_s,
    winner (None or index), t_done (time the choice was made, or None), zoom."""
    alpha = _leaving(t, claim_end(data))
    if alpha <= 0:
        return
    _setup(p, alpha)
    winner = data.get("winner")
    players = data["players"]
    name = data["character"].upper()
    color = players[winner]["color"] if winner is not None else T.ACCENT
    _picture(p, data, color, t, alpha)
    if winner is None:
        parts = [("WHO PLAYS  ", False, T.INK), (name, True, T.INK)]
    else:
        parts = [(players[winner]["name"].upper() + "  ", True, T.INK), ("PLAYS  ", False, T.INK), (name, True, T.INK)]
    _plate(p, parts, data.get("tag", "") if winner is None else "", t)

    white = QColor(255, 255, 255)
    for i, pl in enumerate(players):
        if not _rows_in(p, t, i, alpha):
            continue
        rect = _row_rect(i)
        if winner is None:
            _row(p, rect, pl["color"], pl.get("glyph") or "xbox",
                 [("HOLD  ", False, QColor(255, 255, 255, 220)), (pl["name"].upper(), True, white)],
                 fill=data["progress"][i])
        elif winner == i:
            _row(p, rect, pl["color"], pl.get("glyph") or "xbox",
                 [(pl["name"].upper() + "  ", True, white), ("SELECTED", False, white)], fill=1.0)
        else:
            _row(p, rect, pl["color"], None, [], locked=True)
        p.restore()

    # time left before both simply share the character, in the style of the game's timers
    if winner is None and _rows_in(p, t, 2, alpha):
        left = max(0.0, data.get("timeout_s", 20) - t)
        box = QRectF(ROW_X, _row_rect(2).top(), 124, 26)
        p.fillRect(box, T.with_alpha(T.ROW, 0.78))
        T.rich(p, box.adjusted(12, 0, -8, 0), [("SHARED IN  ", False, QColor(255, 255, 255, 190)),
                                                (f"00:{int(left + 0.999):02d}", True, white)], 7.5)
        p.restore()


class _Overlay(QWidget):
    """A see-through, click-through window that only exists while it has something to show."""

    def __init__(self, size):
        super().__init__(None, Qt.WindowType.FramelessWindowHint | Qt.WindowType.WindowStaysOnTopHint
                         | Qt.WindowType.Tool | Qt.WindowType.WindowTransparentForInput
                         | Qt.WindowType.WindowDoesNotAcceptFocus | Qt.WindowType.NoDropShadowWindowHint)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.base = size
        self.scale = 1.0
        self.data = None
        self.started = 0.0
        self.timer = QTimer(self)
        self.timer.setInterval(16)
        self.timer.timeout.connect(self._frame)

    def _place(self, corner, size):
        screen = QGuiApplication.primaryScreen().geometry()
        # Sized for a 1080-line screen and scaled with the screen so it reads the same everywhere.
        self.scale = max(0.7, min(2.4, screen.height() / 1080.0 * max(0.5, min(2.0, float(size)))))
        w, h = int(self.base[0] * self.scale), int(self.base[1] * self.scale)
        gap = int(MARGIN * self.scale)
        self.setFixedSize(w, h)
        x = screen.x() + gap if "left" in corner else screen.x() + screen.width() - w - gap
        y = screen.y() + screen.height() - h - gap if "bottom" in corner else screen.y() + gap
        self.move(x, y)

    def _begin(self, data, corner, size):
        corner = corner if corner in CORNERS else CORNERS[0]
        self._place(corner, size)
        data["zoom"] = self.scale * self.devicePixelRatioF()
        self.data = data
        self.started = time.monotonic()
        self.show()
        self.raise_()
        self.timer.start()
        self.update()

    def elapsed(self):
        return time.monotonic() - self.started

    def _finished(self):
        raise NotImplementedError

    def _frame(self):
        if self.data is None or self._finished():
            self.timer.stop()
            self.hide()
            self.data = None
        else:
            self.update()

    def paintEvent(self, event):
        if self.data is None:
            return
        p = QPainter(self)
        p.scale(self.scale, self.scale)
        self._paint(p)
        p.end()


class Banner(_Overlay):
    def __init__(self):
        super().__init__(BANNER_SIZE)

    def announce(self, data, corner="top-right", size=1.0):
        self._begin(data, corner, size)

    def _finished(self):
        return self.elapsed() > self.data.get("seconds", 2.8)

    def _paint(self, p):
        paint_banner(p, *self.base, self.data, self.elapsed())


class ClaimPanel(_Overlay):
    def __init__(self):
        super().__init__(CLAIM_SIZE)

    def ask(self, data, corner="top-right", size=1.0):
        data.setdefault("progress", [0.0, 0.0])
        data.update(winner=None, t_done=None)
        self._begin(data, corner, size)

    def progress(self, values):
        if self.data:
            self.data["progress"] = values

    def decided(self, winner):
        if self.data and self.data.get("winner") is None:
            self.data.update(winner=winner, t_done=self.elapsed())

    def cancel(self):
        """Leave quickly: nobody chose, or the choice was made another way."""
        if self.data and self.data.get("t_done") is None:
            self.data.update(t_done=self.elapsed() - 1.6, winner=self.data.get("winner"))
            self.data["timeout_s"] = 0.0

    def _finished(self):
        return self.elapsed() > claim_end(self.data)

    def _paint(self, p):
        paint_claim(p, *self.base, self.data, self.elapsed())
