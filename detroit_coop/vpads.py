"""Virtual controllers the game sees (ViGEmBus via vgamepad): Xbox 360 and DualShock 4."""
from . import state as S

# PadState buttons -> XInput wButtons
_X360_BUTTONS = (
    (S.A, 0x1000), (S.B, 0x2000), (S.X, 0x4000), (S.Y, 0x8000),
    (S.BACK, 0x0020), (S.START, 0x0010), (S.GUIDE, 0x0400),
    (S.LS, 0x0040), (S.RS, 0x0080), (S.LB, 0x0100), (S.RB, 0x0200),
    (S.UP, 0x0001), (S.DOWN, 0x0002), (S.LEFT, 0x0004), (S.RIGHT, 0x0008),
    (S.TOUCHPAD, 0x0020),   # a touchpad click from a PlayStation pad acts as View/Back
)

# PadState buttons -> DS4 wButtons (bits 4..15); the d-pad is a hat in bits 0..3
_DS4_BUTTONS = (
    (S.X, 1 << 4), (S.A, 1 << 5), (S.B, 1 << 6), (S.Y, 1 << 7),
    (S.LB, 1 << 8), (S.RB, 1 << 9), (S.BACK, 1 << 12), (S.START, 1 << 13),
    (S.LS, 1 << 14), (S.RS, 1 << 15),
)
_DS4_TRIGGER_L, _DS4_TRIGGER_R = 1 << 10, 1 << 11
_DS4_PS, _DS4_TOUCH_CLICK = 1, 2
_HAT = {  # (up, right, down, left) -> DS4 hat value
    (1, 0, 0, 0): 0, (1, 1, 0, 0): 1, (0, 1, 0, 0): 2, (0, 1, 1, 0): 3,
    (0, 0, 1, 0): 4, (0, 0, 1, 1): 5, (0, 0, 0, 1): 6, (1, 0, 0, 1): 7,
}
_HAT_NONE = 8

# Raw DS4 sensor units per SI unit, per axis (x, y, z). Measured by feeding raw values
# to the virtual pad and reading them back through SDL, which applies the calibration
# data the virtual pad reports. With these, motion passes through 1:1.
GYRO_RAW_PER_RAD_S = (937.74, 942.78, 943.58)
ACCEL_RAW_PER_M_S2 = (826.43, 823.32, 815.16)
ACCEL_OFFSET_M_S2 = (0.3594, 0.0510, 0.6281)


def _load_vgamepad():
    """Import vgamepad, also when this folder's path is too long for Windows to load its DLL."""
    import ctypes
    import importlib
    import os
    try:
        return importlib.import_module("vgamepad")
    except OSError:
        original = ctypes.CDLL

        def long_path_cdll(name, *args, **kwargs):
            if isinstance(name, str) and not name.startswith("\\\\?\\"):
                name = "\\\\?\\" + os.path.abspath(name)
            return original(name, *args, **kwargs)

        ctypes.CDLL = long_path_cdll
        try:
            return importlib.import_module("vgamepad")
        finally:
            ctypes.CDLL = original


def _clamp16(v):
    return -32768 if v < -32768 else 32767 if v > 32767 else int(v)


def x360_fields(st, forward_guide=True):
    """PadState -> (wButtons, lt, rt, lx, ly, rx, ry) for an XInput report."""
    buttons = 0
    for src, dst in _X360_BUTTONS:
        if st.buttons & src:
            buttons |= dst
    if not forward_guide:
        buttons &= ~0x0400
    return (buttons, st.lt >> 7, st.rt >> 7,
            st.lx, _clamp16(-st.ly), st.rx, _clamp16(-st.ry))


def ds4_fields(st, forward_guide=True):
    """PadState -> (wButtons, bSpecial, lt, rt, lx, ly, rx, ry) for a DS4 report."""
    buttons = 0
    for src, dst in _DS4_BUTTONS:
        if st.buttons & src:
            buttons |= dst
    lt, rt = st.lt >> 7, st.rt >> 7
    if lt:
        buttons |= _DS4_TRIGGER_L
    if rt:
        buttons |= _DS4_TRIGGER_R
    b = st.buttons
    hat = _HAT.get((int(bool(b & S.UP)), int(bool(b & S.RIGHT)),
                    int(bool(b & S.DOWN)), int(bool(b & S.LEFT))), _HAT_NONE)
    special = 0
    if forward_guide and b & S.GUIDE:
        special |= _DS4_PS
    if b & S.TOUCHPAD:
        special |= _DS4_TOUCH_CLICK
    return (buttons | hat, special, lt, rt,
            (st.lx + 32768) >> 8, (st.ly + 32768) >> 8,
            (st.rx + 32768) >> 8, (st.ry + 32768) >> 8)


def ds4_touch(st):
    """PadState -> two fingers as (x, y) in DS4 touchpad units, or None when lifted."""
    return tuple((round(x * 1919), round(y * 941)) if down else None for down, x, y in st.touch)


class _Virtual:
    kind = ""

    def __init__(self, forward_guide=True):
        self.forward_guide = forward_guide
        self.motors = (0, 0)      # (large, small) 0..255, written from ViGEm's thread
        self.lightbar = None      # (r, g, b) the game asked for, DS4 only
        self._last = None
        self.pad = None

    def send(self, st):
        key = st.key()
        if key == self._last:
            return False
        self._last = key
        self._write(st)
        return True

    def close(self):
        if self.pad is not None:
            try:
                self._write(S.NEUTRAL)
            except Exception:
                pass
            self.pad = None


class VirtualX360(_Virtual):
    kind = "x360"

    def __init__(self, forward_guide=True):
        super().__init__(forward_guide)
        self.pad = _load_vgamepad().VX360Gamepad()
        self.pad.register_notification(self._feedback)

    def _feedback(self, client, target, large_motor, small_motor, led_number, user_data):
        self.motors = (large_motor, small_motor)

    def _write(self, st):
        r = self.pad.report
        (r.wButtons, r.bLeftTrigger, r.bRightTrigger,
         r.sThumbLX, r.sThumbLY, r.sThumbRX, r.sThumbRY) = x360_fields(st, self.forward_guide)
        self.pad.update()


class VirtualDS4(_Virtual):
    kind = "ds4"

    def __init__(self, forward_guide=True):
        super().__init__(forward_guide)
        self.pad = _load_vgamepad().VDS4Gamepad()
        self.pad._use_extended_report = True   # always send the full report (touchpad + motion)
        self.pad.register_notification(self._feedback)
        self._touch = (None, None)

    def _feedback(self, client, target, large_motor, small_motor, lightbar_color, user_data):
        self.motors = (large_motor, small_motor)
        self.lightbar = (lightbar_color.Red, lightbar_color.Green, lightbar_color.Blue)

    def _write(self, st):
        r = self.pad.report
        (r.wButtons, r.bSpecial, r.bTriggerL, r.bTriggerR,
         r.bThumbLX, r.bThumbLY, r.bThumbRX, r.bThumbRY) = ds4_fields(st, self.forward_guide)
        touch = ds4_touch(st)
        if touch != self._touch:
            self._touch = touch
            self.pad.touchpad(*touch)
        if st.gyro is not None:
            self.pad.gyroscope(*(_clamp16(v * k) for v, k in zip(st.gyro, GYRO_RAW_PER_RAD_S)))
        if st.accel is not None:
            self.pad.accelerometer(*(_clamp16((v - o) * k) for v, o, k in
                                     zip(st.accel, ACCEL_OFFSET_M_S2, ACCEL_RAW_PER_M_S2)))
        self.pad.update()


def create(kind, forward_guide=True):
    return {"x360": VirtualX360, "ds4": VirtualDS4}[kind](forward_guide)
