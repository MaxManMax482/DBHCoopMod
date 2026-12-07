"""The app window: who plays whom, start/stop, status, and the overlays.

The window starts the engine (`run --ipc`) as a second process and talks to it over JSON
lines, so drawing can never delay an input. Controllers steer the window too: while the
engine is stopped the window reads them itself, while it runs the engine passes the
presses on (it owns the controllers then).

The window is drawn like the game's own menus (see theme.py): a pale faceted background,
thin and bold dark type, blue bars ending in a strip of triangles, and corner brackets
around the item the controller is on.
"""
import ctypes
import json
import os
import sys
import time
import traceback

from PySide6.QtCore import (QEvent, QObject, QPoint, QPointF, QProcess, QProcessEnvironment, QRect, QRectF,
                            Qt, QTimer, Signal)
from PySide6.QtGui import QColor, QFontMetricsF, QIcon, QPainter, QPen, QPixmap
from PySide6.QtWidgets import (QApplication, QHBoxLayout, QLabel, QLineEdit, QPushButton, QSizePolicy,
                               QVBoxLayout, QWidget)

from . import config, live, nav, overlay, paths, portraits
from . import state as S
from . import theme as T
from .detect import CHARACTERS

PROJECT = paths.HOME           # settings, log and pictures live here
ASK = -1                      # a character nobody owns yet: the players choose on screen
ORDER = ("Connor", "Kara", "Markus")
GAME_URL = "steam://rungameid/1222140"      # Detroit: Become Human in the Steam library
TILT = -1.2                   # degrees: the game sets its titles and name bars slightly askew
ASK_COLOR = QColor(112, 120, 132)


def short_pad_name(name):
    text = (name or "").upper()
    for word in ("WIRELESS", "CONTROLLER", "FOR WINDOWS", "(", ")"):
        text = text.replace(word, "")
    text = " ".join(text.split())
    return text or "CONTROLLER"


def app_icon():
    pm = QPixmap(64, 64)
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.fillRect(QRectF(4, 4, 56, 56), T.ACCENT)
    T.poly(p, [(4, 60), (32, 4), (60, 60)], T.shade(T.ACCENT, 22))
    T.poly(p, [(32, 4), (60, 4), (60, 60)], T.shade(T.ACCENT, -14))
    T.triangle(p, QPointF(33, 34), 20, T.WHITE)
    p.end()
    return QIcon(pm)


def painter(widget):
    p = QPainter(widget)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.setRenderHint(QPainter.RenderHint.TextAntialiasing)
    return p


# ----------------------------------------------------------------------------- small widgets

class NavItem:
    """Something the controller can land on (mixed into the widgets below)."""
    nav_focus = False

    def set_nav_focus(self, on):
        if on != self.nav_focus:
            self.nav_focus = on
            self.update()

    def nav_accept(self):
        pass

    def nav_shape(self):
        """Where the marker's brackets go: a rectangle inside this widget, and its tilt in degrees."""
        return QRectF(self.rect()), 0.0


class Label(QLabel):
    def __init__(self, text="", size=10, weight="normal", spacing=2.0, color=None):
        super().__init__(text)
        self.setFont(T.font(size, weight, spacing))
        self.set_color(color or T.TEXT)

    def set_color(self, color):
        c = QColor(color)
        self.setStyleSheet(f"color: rgba({c.red()},{c.green()},{c.blue()},{c.alpha()}); background: transparent;")


class Heading(QWidget):
    """A section title, bold word then thin words as the game writes them, and a hairline."""

    def __init__(self, bold, thin=""):
        super().__init__()
        self.bold, self.thin = bold, thin
        self.setFixedHeight(22)

    def paintEvent(self, event):
        p = painter(self)
        used = T.rich(p, QRectF(0, 0, self.width(), 22),
                      [(self.bold + "  ", True, T.INK), (self.thin, False, T.DIM)], 8.5, 0.8)
        p.setPen(QPen(T.LINE, 1))
        p.drawLine(QPointF(used + 14, 11.5), QPointF(self.width() - 16, 11.5))
        T.plus(p, self.width() - 5.5, 11.5, T.FAINT, 4)


class Segmented(QWidget):
    """Three-way choice: [PLAYER 1] [ASK] [PLAYER 2]. The chosen one is a faceted bar."""
    changed = Signal(int)

    def __init__(self):
        super().__init__()
        self.options = []          # (value, label, QColor)
        self.value = None
        self.hover = None
        self.setFixedHeight(30)
        self.setMouseTracking(True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)

    def set_options(self, options, value):
        self.options, self.value = options, value
        self.update()

    def _index_at(self, x):
        if not self.options:
            return None
        return max(0, min(len(self.options) - 1, int(x / (self.width() / len(self.options)))))

    def mouseMoveEvent(self, e):
        self.hover = self._index_at(e.position().x())
        self.update()

    def leaveEvent(self, e):
        self.hover = None
        self.update()

    def mousePressEvent(self, e):
        i = self._index_at(e.position().x())
        if i is not None and self.options[i][0] != self.value:
            self.value = self.options[i][0]
            self.update()
            self.changed.emit(self.value)

    def paintEvent(self, event):
        p = painter(self)
        n = len(self.options)
        if not n:
            return
        cell = self.width() / n
        for i, (value, label, color) in enumerate(self.options):
            left = i * cell + (2 if i else 0)
            box = QRectF(left, 0, (i + 1) * cell - (2 if i < n - 1 else 0) - left, self.height())
            chosen = value == self.value
            if chosen:
                T.faceted_bar(p, box, color, seed=i * 3, facets=2)
            else:
                p.fillRect(box, T.PANEL_HI if self.hover == i else T.PANEL)
            p.setFont(T.font(7.5, "bold", 0.8))
            p.setPen(T.on(color) if chosen else T.INK)
            text = p.fontMetrics().elidedText(label, Qt.TextElideMode.ElideRight, int(box.width() - 10))
            p.drawText(box, Qt.AlignmentFlag.AlignCenter, text)


class Swatches(QWidget):
    """A row of colour squares; the chosen one sits in small brackets."""
    changed = Signal(tuple)
    STEP = 24

    def __init__(self):
        super().__init__()
        self.value = None
        self.setFixedSize(len(T.PLAYER_COLORS) * self.STEP, 24)
        self.setCursor(Qt.CursorShape.PointingHandCursor)

    def set_value(self, rgb):
        self.value = tuple(rgb)
        self.update()

    def mousePressEvent(self, e):
        i = int(e.position().x() // self.STEP)
        if 0 <= i < len(T.PLAYER_COLORS):
            self.value = T.PLAYER_COLORS[i]
            self.update()
            self.changed.emit(self.value)

    def step(self):
        """The next colour in the row (what the controller does)."""
        colors = [tuple(c) for c in T.PLAYER_COLORS]
        at = colors.index(self.value) if self.value in colors else -1
        self.value = colors[(at + 1) % len(colors)]
        self.update()
        self.changed.emit(self.value)

    def paintEvent(self, event):
        p = painter(self)
        for i, rgb in enumerate(T.PLAYER_COLORS):
            square = QRectF(i * self.STEP + 5, 5, 14, 14)
            p.fillRect(square, T.color_of(rgb))
            if tuple(rgb) == self.value:
                T.brackets(p, square, T.INK, gap=3.5, arm=4, dots=False, width=1.3)


class Toggle(NavItem, QWidget):
    """An option that is on or off: a small ON/OFF cell and its name."""
    changed = Signal(bool)

    def __init__(self, text, value=True):
        super().__init__()
        self.text, self.value = text, value
        self.setFixedHeight(32)
        self.setMinimumWidth(216)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setAttribute(Qt.WidgetAttribute.WA_Hover)

    def mousePressEvent(self, e):
        self.nav_accept()

    def nav_accept(self):
        self.value = not self.value
        self.update()
        self.changed.emit(self.value)

    def paintEvent(self, event):
        p = painter(self)
        p.fillRect(self.rect(), T.PANEL_HI if self.underMouse() or self.nav_focus else T.PANEL)
        cell = QRectF(6, 6, 46, 20)
        if self.value:
            T.faceted_bar(p, cell, T.ACCENT, seed=1, facets=1)
        else:
            p.fillRect(cell, QColor(22, 26, 32, 34))
        p.setFont(T.font(7, "bold", 0.8))
        p.setPen(T.WHITE if self.value else T.DIM)
        p.drawText(cell.adjusted(7, 0, 0, 0) if self.value else cell,
                   Qt.AlignmentFlag.AlignVCenter if self.value else Qt.AlignmentFlag.AlignCenter,
                   "ON" if self.value else "OFF")
        p.setFont(T.font(7.5, "bold", 0.8))
        p.setPen(T.INK if self.value else T.DIM)
        p.drawText(QRectF(64, 0, self.width() - 68, 32), Qt.AlignmentFlag.AlignVCenter, self.text)


class Button(NavItem, QPushButton):
    """The game's menu button: a pale plate with bold dark text. Under the mouse or the
    controller's marker (and always, for the main button) it is the blue faceted bar."""

    def __init__(self, text, primary=False):
        super().__init__(text)
        self.primary = primary
        self.tone = T.ACCENT
        self.setFont(T.font(12 if primary else 7.5, "bold", 2.0 if primary else 0.8))
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFixedHeight(46 if primary else 32)
        self.setFlat(True)
        self.setAttribute(Qt.WidgetAttribute.WA_Hover)

    def set_tone(self, color):
        self.tone = color
        self.update()

    def nav_accept(self):
        if self.isEnabled():
            self.click()

    def paintEvent(self, event):
        p = painter(self)
        box = QRectF(self.rect())
        hot = (self.underMouse() or self.nav_focus) and self.isEnabled()
        if self.isEnabled() and (self.primary or hot):
            tone = self.tone if self.primary else T.ACCENT
            T.faceted_bar(p, box, T.shade(tone, 12) if self.primary and hot else tone,
                          seed=3 if self.primary else 0, facets=5 if self.primary else 2)
            p.setPen(T.WHITE)
        else:
            p.fillRect(box, T.PANEL)
            for x in (box.left(), box.right() - 3):          # the small marks on a plate's ends
                p.fillRect(QRectF(x, box.center().y() - 1.5, 3, 3), T.LINE_HI)
            p.setPen(T.INK if self.isEnabled() else T.FAINT)
        p.setFont(self.font())
        p.drawText(box.adjusted(18 if self.primary else 14, 0, -4, 0), Qt.AlignmentFlag.AlignVCenter, self.text())


class WindowButton(QPushButton):
    """Minimise / close, top right."""

    def __init__(self, kind):
        super().__init__()
        self.kind = kind
        self.setFixedSize(34, 26)
        self.setFlat(True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setAttribute(Qt.WidgetAttribute.WA_Hover)

    def paintEvent(self, event):
        p = painter(self)
        hot = self.underMouse()
        p.fillRect(self.rect(), (T.BAD if self.kind == "close" else T.ACCENT) if hot else T.PANEL)
        c = QPointF(self.width() / 2, self.height() / 2)
        p.setPen(QPen(T.WHITE if hot else T.INK, 1.5))
        if self.kind == "close":
            p.drawLine(QPointF(c.x() - 4.5, c.y() - 4.5), QPointF(c.x() + 4.5, c.y() + 4.5))
            p.drawLine(QPointF(c.x() - 4.5, c.y() + 4.5), QPointF(c.x() + 4.5, c.y() - 4.5))
        else:
            p.drawLine(QPointF(c.x() - 5, c.y() + 3.5), QPointF(c.x() + 5, c.y() + 3.5))


class CharacterCard(NavItem, QWidget):
    """One of the three characters: their picture cut as a parallelogram, the name on a
    tilted blue bar, and who plays them."""
    changed = Signal(str, int)
    PICTURE_H = 150
    LEAN = 56
    BAR = QRectF(0, 128, 204, 38)

    def __init__(self, character):
        super().__init__()
        self.character = character
        self.owner_color = None
        self.owner_name = ""
        self.live = False            # True while the game says this character is on screen
        self.setMinimumWidth(300)
        self.setFixedHeight(252)
        self.choice = Segmented()
        self.choice.changed.connect(lambda v: self.changed.emit(self.character, v))
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addStretch(1)
        lay.addWidget(self.choice)

    def set_state(self, players, owner):
        options = [(0, players[0]["name"].upper(), T.color_of(players[0]["color"])),
                   (ASK, "ASK", ASK_COLOR),
                   (1, players[1]["name"].upper(), T.color_of(players[1]["color"]))]
        self.owner_color = T.color_of(players[owner]["color"]) if owner in (0, 1) else None
        self.owner_name = players[owner]["name"].upper() if owner in (0, 1) else ""
        self.choice.set_options(options, owner)
        self.update()

    def set_live(self, live):
        if live != self.live:
            self.live = live
            self.update()

    def nav_accept(self):
        """Player 1 -> ask on screen -> Player 2 -> Player 1 ..."""
        order = [0, ASK, 1]
        at = order.index(self.choice.value) if self.choice.value in order else -1
        self.choice.value = order[(at + 1) % len(order)]
        self.choice.update()
        self.changed.emit(self.character, self.choice.value)

    def nav_shape(self):
        return QRectF(self.BAR), TILT

    def paintEvent(self, event):
        p = painter(self)
        w = self.width()
        col = self.owner_color or ASK_COLOR
        picture = QRectF(10, 0, w - 10, self.PICTURE_H)
        p.save()
        p.setClipPath(T.para(picture, self.LEAN))
        portraits.draw(p, picture, self.character, col)
        p.restore()
        if self.live:                # the dark slab the game uses for its timers
            slab = QRectF(picture.right() - self.LEAN - 96, 10, 88, 20)
            p.fillRect(slab, T.ROW)
            p.fillRect(QRectF(slab.left() + 8, slab.center().y() - 3, 6, 6), QColor(60, 220, 160))
            p.setFont(T.font(6.2, "bold", 0.8))
            p.setPen(T.WHITE)
            p.drawText(slab.adjusted(22, 0, 0, 0), Qt.AlignmentFlag.AlignVCenter, "ON SCREEN")
        bar = self.BAR
        p.save()
        p.translate(bar.left(), bar.center().y())
        p.rotate(TILT)
        p.translate(-bar.left(), -bar.center().y())
        T.faceted_bar(p, bar, T.ACCENT, seed=ORDER.index(self.character) * 3)
        p.setFont(T.font(13, "bold", 1.0))
        p.setPen(T.WHITE)
        p.drawText(bar.adjusted(14, 0, 0, 0), Qt.AlignmentFlag.AlignVCenter, self.character.upper())
        p.restore()
        T.micro(p, bar.right() + 12, bar.top() + 22, T.MODELS[self.character], T.DIM)
        T.rich(p, QRectF(2, 172, w - 4, 18), [(T.ROLES[self.character].upper(), False, T.DIM)], 7.5, 0.8)
        if self.owner_color:
            parts = [("PLAYED BY  ", False, T.INK), (self.owner_name, True, T.ink_of(self.owner_color))]
        else:
            parts = [("CHOSEN  ", False, T.INK), ("IN THE GAME", True, T.INK), ("  ON FIRST APPEARANCE", False, T.DIM)]
        T.rich(p, QRectF(2, 191, w - 4, 20), parts, 8.5, 0.8)


class PlayerPanel(NavItem, QWidget):
    """Name, colour and controller of one player."""
    changed = Signal()

    def __init__(self, index):
        super().__init__()
        self.index = index
        self.color = T.ACCENT
        self.pad_kind = None
        self.status = "NOT STARTED"
        self.status_tone = T.DIM
        self.setFixedHeight(94)
        self.name = QLineEdit()
        self.name.setFont(T.font(15, "light", 1.4))
        self.name.setMaxLength(18)
        self.name.setStyleSheet(
            "QLineEdit { color: rgb(22,26,32); background: transparent; border: none;"
            " border-bottom: 1px solid rgba(22,26,32,60); padding: 0 0 3px 0;"
            " selection-background-color: rgba(31,122,196,110); selection-color: rgb(22,26,32); }"
            "QLineEdit:focus { border-bottom: 2px solid rgba(31,122,196,235); padding-bottom: 2px; }")
        self.name.editingFinished.connect(self.changed.emit)
        self.swatches = Swatches()
        self.swatches.changed.connect(self._color_picked)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(22, 24, 16, 32)
        row = QHBoxLayout()
        row.addWidget(self.name, 1)
        row.addSpacing(18)
        row.addWidget(self.swatches, 0, Qt.AlignmentFlag.AlignBottom)
        lay.addLayout(row)
        lay.addStretch(1)

    def _color_picked(self, rgb):
        self.color = T.color_of(rgb)
        self.update()
        self.changed.emit()

    def nav_accept(self):
        self.swatches.step()          # the name needs a keyboard; the colour does not

    def set_player(self, data):
        if self.name.text() != data["name"] and not self.name.hasFocus():
            self.name.setText(data["name"])
        self.swatches.set_value(tuple(data["color"]))
        self.color = T.color_of(data["color"])
        self.update()

    def set_status(self, text, tone=None, kind="keep"):
        self.status, self.status_tone = text, tone or T.DIM
        if kind != "keep":
            self.pad_kind = kind
        self.update()

    def paintEvent(self, event):
        p = painter(self)
        w, h = self.width(), self.height()
        p.fillRect(self.rect(), T.PANEL)
        p.fillRect(QRectF(0, 0, 4, h), self.color)
        T.micro(p, 22, 8, f"PLAYER {self.index + 1}", T.ink_of(self.color))
        x = 22
        if self.pad_kind:
            T.glyph(p, QPointF(x + 9, h - 18), 8.5, self.pad_kind, T.ink_of(self.color))
            x += 28
        T.rich(p, QRectF(x, h - 30, w - x - 16, 24), [(self.status, True, self.status_tone)], 7.5, 0.8)


class Header(QWidget):
    """The title, set askew over a rule as on the game's flowchart, and under it the
    status: one bold line (what is going on) and one thin line (what to do / who plays)."""

    def __init__(self):
        super().__init__()
        self.tone = T.DIM
        self.top = "ENGINE STOPPED"
        self.bottom = ""
        self.setFixedHeight(134)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)

    def set(self, tone=None, top=None, bottom=None):
        if tone is not None:
            self.tone = tone
        if top is not None:
            self.top = top
        if bottom is not None:
            self.bottom = bottom
        self.update()

    def paintEvent(self, event):
        p = painter(self)
        p.translate(0, 20)
        p.rotate(TILT)
        T.rich(p, QRectF(0, -16, 420, 16), [("2 PLAYERS  ", True, T.INK), ("ONE STORY", False, T.DIM)], 8.5, 0.8)
        p.setPen(QPen(T.INK, 1.6))
        p.drawLine(QPointF(0, 4), QPointF(620, 4))
        p.setFont(T.font(47, "light", 4.0))              # the faint echo behind the title
        p.setPen(QColor(22, 26, 32, 13))
        p.drawText(QRectF(-10, -6, 900, 78), Qt.AlignmentFlag.AlignVCenter, "RELAY CO-OP")
        p.setFont(T.font(30, "light", 2.0))
        p.setPen(T.INK)
        p.drawText(QRectF(-2, 8, 700, 52), Qt.AlignmentFlag.AlignVCenter, "RELAY CO-OP")
        # the status tag, in small brackets
        room = self.width() - 40
        tone = T.ink_of(self.tone) if self.tone.alpha() == 255 else T.INK
        first = [("STATUS  ", False, tone), (self.top, True, tone)]
        widths = [sum(QFontMetricsF(T.font(7.5, "bold" if bold else "light", 0.8)).horizontalAdvance(text)
                      for text, bold, _ in line) for line in (first, [(self.bottom, False, T.DIM)])]
        tag = QRectF(5, 70, min(room, max(150.0, max(widths) + 22)), 36 if self.bottom else 22)
        T.brackets(p, tag, tone, gap=4, arm=6, dots=False, width=1.3)
        T.rich(p, QRectF(tag.left() + 8, tag.top() + 2, tag.width() - 16, 18), first, 7.5, 0.8)
        if self.bottom:
            T.rich(p, QRectF(tag.left() + 8, tag.top() + 17, tag.width() - 16, 18),
                   [(self.bottom, False, T.INK)], 7.5, 0.8)


class Hints(QWidget):
    """Button hints, bottom right, as the game shows them: a dark tile with the button's
    symbol and what it does. The symbols follow the controller that was used last."""

    def __init__(self):
        super().__init__()
        self.kind = "xbox"
        self.items = []               # (action, label)
        self.message = ""             # shown instead while there is nothing to steer with
        self.setFixedHeight(26)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)

    @property
    def active(self):
        return bool(self.items)

    def set(self, kind, items, message=""):
        if (kind, items, message) != (self.kind, self.items, self.message):
            self.kind, self.items, self.message = kind, items, message
            self.update()

    def paintEvent(self, event):
        p = painter(self)
        x = float(self.width())
        if not self.items:
            T.rich(p, QRectF(0, 0, x, self.height()), [(self.message, False, T.DIM)], 7.5, 0.8, "right")
            return
        for action, label in reversed(self.items):
            p.setFont(T.font(7.5, "bold", 0.8))
            width = p.fontMetrics().horizontalAdvance(label)
            x -= width
            p.setPen(T.INK)
            p.drawText(QRectF(x, 0, width + 6, self.height()), Qt.AlignmentFlag.AlignVCenter, label)
            x -= 31
            T.symbol_tile(p, QRectF(x, 2, 22, 22), self.kind, action)
            x -= 22


class Marker(QWidget):
    """The game's selection marker: corner brackets a little outside the item, and dots on
    its edges. It lies on top of the whole window so it can glide from one item to the next."""
    GLIDE = 0.16                  # seconds from one item to the next

    def __init__(self, parent):
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.shape = None             # (QRectF in the window, tilt) as drawn right now
        self.source = None
        self.target = None
        self.began = 0.0
        self.fresh = False            # appearing (the brackets close in) instead of gliding
        self.timer = QTimer(self)
        self.timer.setInterval(16)
        self.timer.timeout.connect(self._frame)
        self.hide()

    def go(self, shape):
        if shape is None:
            self.shape = self.target = None
            self.timer.stop()
            self.hide()
            return
        self.fresh = self.shape is None
        self.source = self.shape or shape
        self.target = shape
        self.shape = self.source
        self.began = time.monotonic()
        self.show()
        self.raise_()
        self.timer.start()
        self.update()

    def finish(self):
        """Jump to the end of the movement."""
        if self.target is not None:
            self.began = time.monotonic() - 10.0
            self._frame()

    def _progress(self):
        return T.ease_out((time.monotonic() - self.began) / self.GLIDE)

    def _frame(self):
        f = self._progress()
        (a, tilt_a), (b, tilt_b) = self.source, self.target

        def mix(x, y):
            return x + (y - x) * f

        self.shape = (QRectF(mix(a.left(), b.left()), mix(a.top(), b.top()),
                             mix(a.width(), b.width()), mix(a.height(), b.height())), mix(tilt_a, tilt_b))
        if f >= 1:
            self.timer.stop()
        self.update()

    def paintEvent(self, event):
        if self.shape is None:
            return
        p = painter(self)
        rect, tilt = self.shape
        f = self._progress() if self.fresh else 1.0
        p.setOpacity(min(1.0, 0.25 + f))
        p.translate(rect.left(), rect.center().y())
        p.rotate(tilt)
        p.translate(-rect.left(), -rect.center().y())
        T.brackets(p, rect, T.INK, gap=7 + (1 - f) * 12, arm=10, dots=True, width=1.6)


# ----------------------------------------------------------------------------- controllers

class PadReader(QObject):
    """Reads every connected controller for the window while the engine is stopped.
    It must be stopped before the engine starts: the engine takes the controllers then."""
    action = Signal(str, str)         # what was pressed, and on which kind of controller

    def __init__(self, parent=None):
        super().__init__(parent)
        self.mgr = None
        self.kind = ""                # 'xbox' / 'playstation': the controller used last
        self.nav = nav.Navigator()
        self.timer = QTimer(self)
        self.timer.setInterval(16)
        self.timer.timeout.connect(self._tick)

    def start(self):
        if self.mgr is None:
            try:
                from .pads import PadManager
                self.mgr = PadManager()
            except Exception:             # no SDL, no controllers: the mouse still works
                self.mgr = None
                return
        self.nav.reset()
        self.timer.start()

    def stop(self):
        self.timer.stop()
        if self.mgr is not None:
            self.mgr.close()
            self.mgr = None

    def count(self):
        return len(self.mgr.pads) if self.mgr is not None else 0

    def first_kind(self):
        """The kind of a connected controller, before any of them has been used."""
        if self.mgr is not None:
            for pad in self.mgr.pads.values():
                return pad.kind
        return ""

    def _tick(self):
        self.mgr.update()
        pads = list(self.mgr.pads.values())
        states = [pad.read() for pad in pads]
        for pad, st in zip(pads, states):
            if nav.busy(st):
                self.kind = pad.kind
                break
        for action in self.nav.feed(S.merge(states), time.monotonic()):
            self.action.emit(action, self.kind)


# ----------------------------------------------------------------------------- engine process

class Engine(QProcess):
    """The controller engine as a child process. Emits every event it reports."""
    event = Signal(dict)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._buffer = b""
        self.setProcessChannelMode(QProcess.ProcessChannelMode.SeparateChannels)
        self.readyReadStandardOutput.connect(self._read)
        self.finished.connect(lambda *_: self.event.emit({"ev": "exited"}))

    def running(self):
        return self.state() != QProcess.ProcessState.NotRunning

    def launch(self):
        command = paths.command_line() + ["run", "--ipc"]
        env = QProcessEnvironment.systemEnvironment()
        env.insert("PYTHONIOENCODING", "utf-8")
        self.setProcessEnvironment(env)
        self.setWorkingDirectory(PROJECT)
        self._buffer = b""
        self.start(command[0], command[1:])

    def send(self, **cmd):
        if self.running():
            self.write((json.dumps(cmd) + "\n").encode("utf-8"))

    def _read(self):
        self._buffer += bytes(self.readAllStandardOutput())
        *lines, self._buffer = self._buffer.split(b"\n")
        for line in lines:
            try:
                msg = json.loads(line.decode("utf-8", "replace"))
            except ValueError:
                continue
            if isinstance(msg, dict):
                self.event.emit(msg)

    def shut_down(self, wait_ms=6000):
        """Ask the engine to stop so it can put HidHide back; only kill it if it does not answer."""
        if not self.running():
            return
        self.send(cmd="quit")
        if not self.waitForFinished(wait_ms):
            self.kill()
            self.waitForFinished(2000)


# ----------------------------------------------------------------------------- main window

class MainWindow(QWidget):
    def __init__(self, cfg):
        super().__init__(None, Qt.WindowType.FramelessWindowHint | Qt.WindowType.Window)
        self.cfg = cfg
        self.setWindowTitle("Relay Co-op")
        self.setWindowIcon(app_icon())
        self.setFixedSize(1040, 784)
        self.pads = [None, None]          # {"name", "kind"} of each player's controller
        self.active = None
        self.character = None
        self.game_state = None
        self.claim_until = 0.0
        self.open_url = os.startfile      # how the game is started; replaced in tests
        self.nav_at = None                # the item the controller is on
        self.nav_kind = ""                # the kind of controller that was used last
        self.notice = ""                  # a standing warning from the engine, shown with the status
        self._focus_sent = None           # what the engine was last told about our window
        self.banner = overlay.Banner()
        self.claim = overlay.ClaimPanel()
        self.engine = Engine(self)
        self.engine.event.connect(self.on_event)
        self.reader = PadReader(self)
        self.reader.action.connect(self.on_nav)
        self._build()
        self.marker = Marker(self)
        self.marker.setGeometry(self.rect())
        self.refresh()
        self.status.set(bottom=self._idle_text())
        QApplication.instance().installEventFilter(self)
        self._hint_timer = QTimer(self)
        self._hint_timer.setInterval(1000)
        self._hint_timer.timeout.connect(self._update_hint)
        self._hint_timer.start()
        QTimer.singleShot(60, self.reader.start)

    # ------------------------------------------------------------ layout
    def _build(self):
        root = QVBoxLayout(self)
        root.setContentsMargins(36, 0, 36, 18)
        root.setSpacing(0)

        bar = QHBoxLayout()
        bar.setContentsMargins(0, 14, 0, 0)
        bar.setSpacing(6)
        self.status = Header()
        bar.addWidget(self.status, 1)
        for kind, slot in (("minimise", self.showMinimized), ("close", self.close)):
            b = WindowButton(kind)
            b.clicked.connect(slot)
            bar.addWidget(b, 0, Qt.AlignmentFlag.AlignTop)
        root.addLayout(bar)
        root.addSpacing(4)

        root.addWidget(Heading("CHARACTERS", "WHO PLAYS WHOM"))
        root.addSpacing(10)
        cards = QHBoxLayout()
        cards.setSpacing(18)
        self.cards = {}
        for name in ORDER:
            card = CharacterCard(name)
            card.changed.connect(self.assign)
            self.cards[name] = card
            cards.addWidget(card)
        root.addLayout(cards)
        root.addSpacing(18)

        root.addWidget(Heading("PLAYERS", "NAME, COLOUR, CONTROLLER"))
        root.addSpacing(8)
        players = QHBoxLayout()
        players.setSpacing(18)
        self.panels = []
        for i in range(2):
            panel = PlayerPanel(i)
            panel.changed.connect(self.players_edited)
            self.panels.append(panel)
            players.addWidget(panel)
        root.addLayout(players)
        root.addSpacing(18)

        root.addWidget(Heading("OPTIONS"))
        root.addSpacing(8)
        options = QHBoxLayout()
        options.setSpacing(14)
        self.t_overlay = Toggle("ON-SCREEN OVERLAY", self.cfg["overlay"]["enabled"])
        self.t_rumble = Toggle("HANDOVER RUMBLE", self.cfg["handoff_rumble_ms"] > 0)
        self.t_launch = Toggle("START THE GAME TOO", bool(self.cfg.get("launch_game", True)))
        for toggle in (self.t_overlay, self.t_rumble, self.t_launch):
            toggle.changed.connect(self.options_edited)
            options.addWidget(toggle)
        options.addStretch(1)
        self.b_corner = Button("")
        self.b_corner.setFixedWidth(232)
        self.b_corner.clicked.connect(self.next_corner)
        options.addWidget(self.b_corner)
        root.addLayout(options)
        root.addSpacing(14)

        actions = QHBoxLayout()
        actions.setSpacing(14)
        self.action_buttons = []
        for text, slot in (("PREVIEW HANDOVER", self.preview_banner), ("PREVIEW CHOICE", self.preview_claim),
                           ("NEW PLAYTHROUGH", self.new_playthrough)):
            b = Button(text)
            b.setFixedWidth(176)
            b.clicked.connect(slot)
            actions.addWidget(b, 0, Qt.AlignmentFlag.AlignBottom)
            self.action_buttons.append(b)
        actions.addStretch(1)
        self.start = Button("START", primary=True)
        self.start.setFixedWidth(232)
        self.start.clicked.connect(self.toggle_engine)
        actions.addWidget(self.start)
        root.addLayout(actions)
        root.addStretch(1)

        self.hints = Hints()
        root.addWidget(self.hints)
        self.nav_items = (list(self.cards.values()) + self.panels
                          + [self.t_overlay, self.t_rumble, self.t_launch, self.b_corner]
                          + self.action_buttons + [self.start])
        self._update_hint()

    def paintEvent(self, event):
        p = painter(self)
        rect = QRectF(self.rect())
        p.fillRect(rect, T.BG)
        T.facets_bg(p, rect)
        for x, y in ((706, 58), (478, 116), (1016, 432), (20, 562), (600, 764)):
            T.plus(p, x, y, T.FAINT)
        for x, y, text in ((742, 30, "RC / 4.2"), (742, 44, "D BKN"), (36, 760, "GM / 7.2")):
            T.micro(p, x, y, text, T.FAINT)
        p.setPen(QPen(T.LINE_HI, 1))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawRect(QRectF(0.5, 0.5, self.width() - 1, self.height() - 1))

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if hasattr(self, "marker"):
            self.marker.setGeometry(self.rect())

    def mousePressEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton and e.position().y() < 150 and self.windowHandle():
            self.windowHandle().startSystemMove()

    # ------------------------------------------------------------ controller
    def eventFilter(self, obj, event):
        if event.type() == QEvent.Type.MouseButtonPress and self.nav_at is not None:
            self._nav_to(None)            # the mouse took over: hide the controller's marker
        return False

    def changeEvent(self, event):
        if event.type() in (QEvent.Type.ActivationChange, QEvent.Type.WindowStateChange):
            self._send_focus()
        super().changeEvent(event)

    def in_front(self):
        return self.isActiveWindow() and not self.isMinimized()

    def _send_focus(self):
        """Tell the engine whether our window is in front. While it is, the controllers
        steer this window and nothing reaches the game."""
        on = self.in_front()
        if on != self._focus_sent and self.engine.running():
            self._focus_sent = on
            self.engine.send(cmd="focus", on=on)

    def _pad_kind(self):
        """Whose button symbols to show: the controller used last, else any that is known."""
        if self.nav_kind:
            return self.nav_kind
        for pad in self.pads:
            if pad and pad.get("kind"):
                return pad["kind"]
        return self.reader.first_kind() or "xbox"

    def _update_hint(self):
        if self.engine.running() or self.reader.count():
            word = self.start.text()
            self.hints.set(self._pad_kind(), [("move", "MOVE"), ("accept", "SELECT"),
                                              ("back", "GO TO " + word), ("start", word)])
        else:
            self.hints.set(self._pad_kind(), [], "CONNECT A CONTROLLER TO STEER THIS WINDOW WITH IT")

    def _nav_to(self, item):
        if self.nav_at is not None:
            self.nav_at.set_nav_focus(False)
        self.nav_at = item
        if item is None:
            self.marker.go(None)
            return
        item.set_nav_focus(True)
        rect, tilt = item.nav_shape()
        self.marker.go((rect.translated(QPointF(item.mapTo(self, QPoint(0, 0)))), tilt))

    def _nav_box(self, item):
        return QRect(item.mapTo(self, QPoint(0, 0)), item.size())

    def _nav_move(self, direction):
        """Go to the nearest item in that direction; items in line with the current one win."""
        here = self._nav_box(self.nav_at)
        best, best_score = None, None
        for item in self.nav_items:
            if item is self.nav_at or not item.isEnabled():
                continue
            box = self._nav_box(item)
            if direction in ("left", "right"):
                along = box.center().x() - here.center().x()
                across = max(0, box.top() - here.bottom(), here.top() - box.bottom())
            else:
                along = box.center().y() - here.center().y()
                across = max(0, box.left() - here.right(), here.left() - box.right())
            if direction in ("left", "up"):
                along = -along
            same_row = box.top() <= here.bottom() and box.bottom() >= here.top()
            if along <= 4 or same_row != (direction in ("left", "right")):
                continue                  # sideways stays in its row, up and down leave it
            # In line with the current item beats everything that is not; then the nearest.
            offset = abs((box.center().y() - here.center().y()) if direction in ("left", "right")
                         else (box.center().x() - here.center().x()))
            score = (across > 0, along + 3 * across, offset)
            if best_score is None or score < best_score:
                best, best_score = item, score
        if best is not None:
            self._nav_to(best)

    def on_nav(self, action, kind=None):
        """One controller action: up/down/left/right, accept, back or start."""
        if kind and kind != self.nav_kind:
            self.nav_kind = kind
            self._update_hint()
        if not self.in_front():
            return
        if action == "start":
            if self.start.isEnabled():
                self.toggle_engine()
            return
        if self.nav_at is None:           # first press only shows where the marker is
            self._nav_to(self.cards[ORDER[0]] if action != "back" else self.start)
        elif action == "accept":
            self.nav_at.nav_accept()
        elif action == "back":
            self._nav_to(self.start)
        else:
            self._nav_move(action)

    # ------------------------------------------------------------ settings
    def owner(self, character):
        for i, pl in enumerate(self.cfg["players"]):
            if character in pl["characters"]:
                return i
        return ASK

    def refresh(self):
        players = self.cfg["players"]
        for name, card in self.cards.items():
            card.set_state(players, self.owner(name))
            card.set_live(self.engine.running() and self.character == name and self.game_state == "live")
        for i, panel in enumerate(self.panels):
            panel.set_player(players[i])
        self.b_corner.setText("OVERLAY:  " + self.cfg["overlay"]["corner"].replace("-", " ").upper())

    def save(self):
        try:
            config.save(self.cfg)
        except OSError as exc:
            self.status.set(T.BAD, bottom=f"COULD NOT SAVE SETTINGS: {exc}".upper())
        self.engine.send(cmd="reload")

    def assign(self, character, who):
        config.assign(self.cfg, character, who if who in (0, 1) else None)
        self.refresh()
        self.save()

    def players_edited(self):
        for i, panel in enumerate(self.panels):
            name = panel.name.text().strip() or f"Player {i + 1}"
            self.cfg["players"][i]["name"] = name
            if panel.swatches.value:
                self.cfg["players"][i]["color"] = list(panel.swatches.value)
        self.refresh()
        self.save()

    def options_edited(self, *_):
        self.cfg["overlay"]["enabled"] = self.t_overlay.value
        if self.t_rumble.value != (self.cfg["handoff_rumble_ms"] > 0):
            self.cfg["handoff_rumble_ms"] = 350 if self.t_rumble.value else 0
        self.cfg["launch_game"] = self.t_launch.value
        if not self.engine.running():
            self.status.set(bottom=self._idle_text())
        self.save()

    def next_corner(self):
        corners = list(config.CORNERS)
        at = corners.index(self.cfg["overlay"]["corner"])
        self.cfg["overlay"]["corner"] = corners[(at + 1) % len(corners)]
        self.refresh()
        self.save()
        self.preview_banner()             # show where it will appear from now on

    def new_playthrough(self):
        """Nobody owns anybody: each character is chosen on screen when they first appear."""
        for name in CHARACTERS:
            config.assign(self.cfg, name, None)
        self.refresh()
        self.save()
        self.status.set(bottom="NEW PLAYTHROUGH: EACH CHARACTER IS CHOSEN ON SCREEN WHEN THEY FIRST APPEAR")

    # ------------------------------------------------------------ overlays
    def _player_look(self, i):
        pl = self.cfg["players"][i]
        pad = self.pads[i] or {}
        return {"name": pl["name"], "color": T.color_of(pl["color"]), "glyph": pad.get("kind") or "xbox",
                "pad": short_pad_name(pad.get("name")) if pad else ""}

    def show_banner(self, who, character, manual=False):
        if not self.cfg["overlay"]["enabled"] or time.monotonic() < self.claim_until:
            return
        seconds = float(self.cfg["overlay"].get("seconds", 2.8))
        data = dict(label="NOW PLAYING" if character else "CONTROL", tag=T.MODELS.get(character, ""))
        if who in (0, 1):
            look = self._player_look(who)
            name = look["name"].upper()
            data.update(title=(character or name).upper(), color=look["color"],
                        glyph=look["glyph"] if self.pads[who] else None)
            if character:
                data.update(lead="PLAYED BY", player=name)
            else:
                data.update(lead="YOUR", player="TURN")
        else:
            data.update(title=(character or "SHARED").upper(), lead="BOTH", player="PLAYERS",
                        color=T.ACCENT, glyph=None)
        data.update(character=character or None, seconds=seconds)
        self.banner.announce(data, *self._overlay_place())

    def _overlay_place(self):
        return self.cfg["overlay"].get("corner", "top-right"), self.cfg["overlay"].get("size", 1.0)

    def show_claim(self, character, timeout_s):
        self.banner.hide()
        self.claim.ask({"character": character, "tag": T.MODELS.get(character, ""),
                        "players": [self._player_look(0), self._player_look(1)], "timeout_s": timeout_s},
                       *self._overlay_place())

    def preview_banner(self):
        keep, self.cfg["overlay"]["enabled"] = self.cfg["overlay"]["enabled"], True
        self.claim_until = 0.0
        who = 1 if self.active == 0 else 0
        owned = self.cfg["players"][who]["characters"]
        self.show_banner(who, owned[0] if owned else "Kara")
        self.cfg["overlay"]["enabled"] = keep

    def preview_claim(self):
        self.show_claim("Markus", 8)
        self._demo = 0.0
        timer = QTimer(self)
        timer.setInterval(30)

        def step():
            self._demo += 0.03
            if self._demo < 1.4:
                self.claim.progress([0.0, 0.0])
            elif self._demo < 2.6:
                self.claim.progress([min(0.45, (self._demo - 1.4) / 2.0), min(1.0, (self._demo - 1.6) / 1.0)])
            else:
                self.claim.decided(1)
                timer.stop()
                timer.deleteLater()

        timer.timeout.connect(step)
        timer.start()

    # ------------------------------------------------------------ engine
    def toggle_engine(self):
        if self.engine.running():
            self.status.set(T.WARN, "STOPPING", "PUTTING THE CONTROLLERS BACK")
            self.start.setEnabled(False)
            self.engine.send(cmd="quit")
            QTimer.singleShot(7000, lambda: self.engine.kill() if self.engine.running() else None)
            return
        self.pads = [None, None]
        self.active, self.character, self.game_state = None, None, None
        self._focus_sent = None
        self.notice = ""
        for panel in self.panels:
            panel.set_status("WAITING", T.DIM, None)
        self.status.set(T.WARN, "STARTING", "LOOKING FOR CONTROLLERS")
        self.start.setText("STOP")
        self.start.set_tone(T.BAD)
        self.reader.stop()                # the engine reads the controllers from here on
        self.engine.launch()
        self._update_hint()

    def launch_game(self):
        """Start the game through Steam, unless it is running already or the option is off."""
        if not self.cfg.get("launch_game", True):
            return "off"
        if live.find_game():
            return "running"
        try:
            self.open_url(GAME_URL)
        except OSError:
            self.status.set(T.BAD, "READY  ·  START THE GAME",
                            "COULD NOT START THE GAME THROUGH STEAM  ·  PLEASE START IT YOURSELF")
            return "failed"
        self.status.set(T.ACCENT, "STARTING THE GAME", self._control_text())
        # Get out of the way: while this window is in front the controllers steer it, not the game.
        QTimer.singleShot(1500, lambda: self.showMinimized() if self.engine.running() else None)
        return "started"

    def _control_text(self):
        if self.active in (0, 1):
            who = self.cfg["players"][self.active]["name"].upper()
            text = f"{who} IS IN CONTROL" + (f"  ·  {self.character.upper()}" if self.character else "")
        else:
            text = "SHARED CONTROL  ·  BOTH CONTROLLERS REACH THE GAME"
        return f"{self.notice}  ·  {text}" if self.notice else text

    def on_event(self, msg):
        ev = msg.get("ev")
        if ev == "need_pad":
            i = msg["player"]
            self.panels[i].set_status("PRESS  A  OR  CROSS  ON YOUR CONTROLLER", T.WARN, None)
            self.status.set(T.WARN, "CHOOSE CONTROLLERS",
                            f"{self.cfg['players'][i]['name'].upper()}: PRESS A (XBOX) OR CROSS (PLAYSTATION)"
                            " ON YOUR CONTROLLER  ·  MENU / OPTIONS CANCELS")
        elif ev == "pad":
            i = msg["player"]
            self.pads[i] = {"name": msg.get("name"), "kind": msg.get("kind")}
            self.panels[i].set_status(short_pad_name(msg.get("name")), T.TEXT, msg.get("kind"))
            self._update_hint()
        elif ev == "pad_lost":
            i = msg["player"]
            self.panels[i].set_status("CONTROLLER DISCONNECTED  ·  RECONNECT IT TO CONTINUE", T.BAD)
        elif ev == "running":
            self.status.set(T.ACCENT, "READY  ·  START THE GAME", self._control_text())
            self._focus_sent = None
            self._send_focus()
            self.launch_game()
        elif ev == "nav":
            self.on_nav(msg.get("action"), msg.get("kind"))
        elif ev == "game":
            self.game_state = msg.get("state")
            top = {"searching": "GAME RUNNING  ·  WAITING FOR A CHAPTER", "live": "LIVE  ·  READING THE GAME",
                   "loading": "GAME IS LOADING", "closed": "GAME CLOSED  ·  START THE GAME",
                   "error": "CANNOT READ THE GAME"}.get(self.game_state, "")
            tone = {"live": T.GOOD, "error": T.BAD, "closed": T.ACCENT}.get(self.game_state, T.WARN)
            self.status.set(tone, top, self._control_text())
            self.refresh()
        elif ev == "active":
            self.active = msg.get("who")
            if msg.get("character"):
                self.character = msg["character"]
            self.status.set(bottom=self._control_text())
            self.refresh()
            self.show_banner(self.active, msg.get("character"))
        elif ev == "claim":
            self.character = msg["character"]
            self.refresh()
            self.status.set(bottom=f"NEW CHARACTER: {msg['character'].upper()}  ·  HOLD A OR CROSS TO PLAY THEM")
            if self.cfg["overlay"]["enabled"]:
                self.show_claim(msg["character"], msg.get("timeout_s", 20))
        elif ev == "claim_progress":
            self.claim.progress(msg.get("progress", [0, 0]))
        elif ev == "claimed":
            self.active = msg["who"]
            self.claim_until = time.monotonic() + 2.2
            self.claim.decided(msg["who"])
            try:
                self.cfg = config.load(self.cfg.get("_path"))      # the engine saved the choice
            except (config.ConfigError, OSError):
                config.assign(self.cfg, msg["character"], msg["who"])
            self.refresh()
            self.status.set(bottom=self._control_text())
        elif ev == "claim_cancelled":
            self.claim.cancel()
        elif ev == "log":
            text = msg.get("text", "")
            if text.startswith("HidHide problem") and "NOT hidden" in text:
                self.notice = "CONTROLLERS NOT HIDDEN FROM THE GAME (SEE COOP.LOG)"
            if not self.engine.running() or self.game_state is None:
                if "HidHide did not accept" in text or "error" in text.lower() or "problem" in text.lower():
                    self.status.set(T.BAD, bottom=text.upper())
        elif ev in ("stopped", "exited"):
            if ev == "exited" or not self.engine.running():
                self._stopped()

    def _stopped(self):
        self.start.setEnabled(True)
        self.start.setText("START")
        self.start.set_tone(T.ACCENT)
        self.game_state, self.character, self.active = None, None, None
        self.notice = ""
        for panel in self.panels:
            panel.set_status("NOT STARTED", T.DIM, None)
        self.status.set(T.DIM, "ENGINE STOPPED", self._idle_text())
        self.refresh()
        self.reader.start()               # the controllers steer this window again
        self._update_hint()

    def _idle_text(self):
        if self.cfg.get("launch_game", True):
            return "PRESS START: BOTH PLAYERS CHOOSE A CONTROLLER, THEN THE GAME STARTS"
        return "PRESS START, THEN START THE GAME"

    def closeEvent(self, event):
        self.banner.hide()
        self.claim.hide()
        self.reader.stop()
        self.engine.shut_down()
        event.accept()


def _log_crash(kind, value, tb):
    try:
        with open(os.path.join(PROJECT, "app.log"), "a", encoding="utf-8") as fh:
            fh.write(time.strftime("%Y-%m-%d %H:%M:%S ") + "".join(traceback.format_exception(kind, value, tb)))
    except OSError:
        pass
    sys.__excepthook__(kind, value, tb)


def main():
    sys.excepthook = _log_crash
    try:        # own taskbar entry and icon instead of Python's
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("RelayCoop.App")
    except (AttributeError, OSError):
        pass
    app = QApplication(sys.argv[:1])
    app.setWindowIcon(app_icon())
    try:
        cfg = config.load()
    except config.ConfigError as exc:
        from PySide6.QtWidgets import QMessageBox
        QMessageBox.critical(None, "Relay Co-op", f"config.json has a problem:\n{exc}")
        return 2
    window = MainWindow(cfg)
    window.show()
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
