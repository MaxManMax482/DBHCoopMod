"""Controller state shared by the reading side (physical pads) and the writing side (virtual pads)."""

# Button bits follow SDL's SDL_GameControllerButton numbering (bit = 1 << button).
A, B, X, Y = 1 << 0, 1 << 1, 1 << 2, 1 << 3          # south, east, west, north
BACK, GUIDE, START = 1 << 4, 1 << 5, 1 << 6          # View/Share-Create, Xbox/PS, Menu/Options
LS, RS = 1 << 7, 1 << 8                              # stick clicks
LB, RB = 1 << 9, 1 << 10
UP, DOWN, LEFT, RIGHT = 1 << 11, 1 << 12, 1 << 13, 1 << 14
MISC1 = 1 << 15                                      # Xbox Share / DualSense mute
TOUCHPAD = 1 << 20                                   # touchpad click

BUTTON_NAMES = {
    "a": A, "b": B, "x": X, "y": Y, "back": BACK, "guide": GUIDE, "start": START,
    "leftstick": LS, "rightstick": RS, "leftshoulder": LB, "rightshoulder": RB,
    "dpup": UP, "dpdown": DOWN, "dpleft": LEFT, "dpright": RIGHT,
    "misc1": MISC1, "touchpad": TOUCHPAD,
}
SDL_BUTTONS = tuple(range(0, 16)) + (20,)

NO_TOUCH = ((False, 0.0, 0.0), (False, 0.0, 0.0))


class PadState:
    """One snapshot of a controller, in SDL conventions.

    Sticks are -32768..32767 with Y pointing down, triggers 0..32767.
    touch is two fingers of (down, x, y) with x/y in 0..1.
    gyro is rad/s, accel is m/s^2, both None when the pad has no sensors.
    """

    __slots__ = ("buttons", "lx", "ly", "rx", "ry", "lt", "rt", "touch", "gyro", "accel")

    def __init__(self, buttons=0, lx=0, ly=0, rx=0, ry=0, lt=0, rt=0,
                 touch=NO_TOUCH, gyro=None, accel=None):
        self.buttons = buttons
        self.lx, self.ly, self.rx, self.ry = lx, ly, rx, ry
        self.lt, self.rt = lt, rt
        self.touch = touch
        self.gyro = gyro
        self.accel = accel

    def key(self):
        return (self.buttons, self.lx, self.ly, self.rx, self.ry, self.lt, self.rt,
                self.touch, self.gyro, self.accel)

    def is_idle(self, deadzone=8000):
        return (self.buttons == 0 and self.lt < 2000 and self.rt < 2000
                and abs(self.lx) < deadzone and abs(self.ly) < deadzone
                and abs(self.rx) < deadzone and abs(self.ry) < deadzone
                and not self.touch[0][0] and not self.touch[1][0])


NEUTRAL = PadState()


def _stick(states, xa, ya):
    """Pick the stick that is pushed furthest."""
    best = max(states, key=lambda s: getattr(s, xa) ** 2 + getattr(s, ya) ** 2)
    return getattr(best, xa), getattr(best, ya)


def merge(states):
    """Combine several pads into one, for shared control."""
    if not states:
        return NEUTRAL
    if len(states) == 1:
        return states[0]
    out = PadState()
    for s in states:
        out.buttons |= s.buttons
    out.lx, out.ly = _stick(states, "lx", "ly")
    out.rx, out.ry = _stick(states, "rx", "ry")
    out.lt = max(s.lt for s in states)
    out.rt = max(s.rt for s in states)
    out.touch = next((s.touch for s in states if s.touch[0][0] or s.touch[1][0]), NO_TOUCH)
    out.gyro = next((s.gyro for s in states if s.gyro is not None), None)
    out.accel = next((s.accel for s in states if s.accel is not None), None)
    return out
