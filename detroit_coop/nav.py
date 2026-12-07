"""Turns controller input into menu actions for the app window.

Used in two places: by the window itself while the engine is stopped, and by the engine
while it runs (it owns the controllers then and passes the actions on).
"""
from . import state as S

BUTTONS = ((S.A, "accept"), (S.B, "back"), (S.START, "start"))
DPAD = ((S.UP, "up"), (S.DOWN, "down"), (S.LEFT, "left"), (S.RIGHT, "right"))
STICK = 20000                 # how far the left stick must be pushed to count as a direction
REPEAT_FIRST, REPEAT_NEXT = 0.42, 0.13   # seconds: holding a direction keeps moving


def direction(st):
    for mask, name in DPAD:
        if st.buttons & mask:
            return name
    if abs(st.lx) >= STICK or abs(st.ly) >= STICK:
        if abs(st.lx) > abs(st.ly):
            return "right" if st.lx > 0 else "left"
        return "down" if st.ly > 0 else "up"
    return None


def busy(st):
    """True while this controller holds a menu button or a direction: it is the one in use."""
    mask = 0
    for bit, _ in BUTTONS:
        mask |= bit
    return bool(st.buttons & mask) or direction(st) is not None


class Navigator:
    """feed() a controller state and get the actions that just happened.

    A button only counts when it goes down, and whatever is already held when
    the navigator starts (or is reset) is ignored until it has been let go.
    """

    def __init__(self):
        self.reset()

    def reset(self):
        self._buttons = None
        self._direction = None
        self._next = float("inf")

    def feed(self, st, now):
        mask = 0
        for bit, _ in BUTTONS:
            mask |= bit
        buttons = st.buttons & mask
        where = direction(st)
        if self._buttons is None:
            self._buttons, self._direction, self._next = buttons, where, float("inf")
            return []
        fresh = buttons & ~self._buttons
        self._buttons = buttons
        out = [name for bit, name in BUTTONS if fresh & bit]
        if where != self._direction:
            self._direction = where
            if where:
                out.append(where)
                self._next = now + REPEAT_FIRST
        elif where and now >= self._next:
            out.append(where)
            self._next = now + REPEAT_NEXT
        return out
