"""Physical controllers, read through SDL2 (Xbox, DualSense, DualShock 4, ...)."""
import ctypes
import os

os.environ.setdefault("PYSDL2_DLL_WARNINGS", "0")
import warnings

with warnings.catch_warnings():
    warnings.simplefilter("ignore")
    import sdl2

from .state import PadState, SDL_BUTTONS

_PLAYSTATION_TYPES = (3, 4, 7)   # SDL_CONTROLLER_TYPE_PS3 / PS4 / PS5
SENSOR_ACCEL, SENSOR_GYRO = 1, 2


def _text(value):
    return value.decode("utf-8", "replace") if value else ""


class PhysicalPad:
    def __init__(self, ctrl):
        self.ctrl = ctrl
        joy = sdl2.SDL_GameControllerGetJoystick(ctrl)
        self.instance_id = sdl2.SDL_JoystickInstanceID(joy)
        self.name = _text(sdl2.SDL_GameControllerName(ctrl)) or "controller"
        self.vid = sdl2.SDL_GameControllerGetVendor(ctrl)
        self.pid = sdl2.SDL_GameControllerGetProduct(ctrl)
        self.sdl_type = int(sdl2.SDL_GameControllerGetType(ctrl))
        self.kind = "playstation" if self.sdl_type in _PLAYSTATION_TYPES else "xbox"
        get_serial = getattr(sdl2, "SDL_GameControllerGetSerial", None)
        self.serial = _text(get_serial(ctrl)) if get_serial else ""
        get_path = getattr(sdl2, "SDL_GameControllerPath", None)
        self.path = _text(get_path(ctrl)) if get_path else ""
        self.has_touch = sdl2.SDL_GameControllerGetNumTouchpads(ctrl) > 0
        self.has_led = bool(sdl2.SDL_GameControllerHasLED(ctrl))
        self.has_gyro = self._enable_sensor(SENSOR_GYRO)
        self.has_accel = self._enable_sensor(SENSOR_ACCEL)
        self._vec = (ctypes.c_float * 3)()
        self._u8 = ctypes.c_uint8()
        self._fx, self._fy, self._fp = ctypes.c_float(), ctypes.c_float(), ctypes.c_float()
        self._rumble = None

    def _enable_sensor(self, sensor):
        if not sdl2.SDL_GameControllerHasSensor(self.ctrl, sensor):
            return False
        return sdl2.SDL_GameControllerSetSensorEnabled(self.ctrl, sensor, 1) == 0

    def describe(self):
        extra = [self.kind, f"{self.vid:04x}:{self.pid:04x}"]
        if self.has_touch:
            extra.append("touchpad")
        if self.has_gyro:
            extra.append("motion")
        return f"{self.name} ({', '.join(extra)})"

    def _sensor(self, sensor):
        if sdl2.SDL_GameControllerGetSensorData(self.ctrl, sensor, self._vec, 3) != 0:
            return None
        return (self._vec[0], self._vec[1], self._vec[2])

    def read(self):
        c = self.ctrl
        get_button, get_axis = sdl2.SDL_GameControllerGetButton, sdl2.SDL_GameControllerGetAxis
        buttons = 0
        for b in SDL_BUTTONS:
            if get_button(c, b):
                buttons |= 1 << b
        st = PadState(buttons, get_axis(c, 0), get_axis(c, 1), get_axis(c, 2), get_axis(c, 3),
                      get_axis(c, 4), get_axis(c, 5))
        if self.has_touch:
            fingers = []
            for f in (0, 1):
                ok = sdl2.SDL_GameControllerGetTouchpadFinger(
                    c, 0, f, ctypes.byref(self._u8), ctypes.byref(self._fx),
                    ctypes.byref(self._fy), ctypes.byref(self._fp))
                down = ok == 0 and self._u8.value != 0
                fingers.append((down, self._fx.value if down else 0.0, self._fy.value if down else 0.0))
            st.touch = tuple(fingers)
        if self.has_gyro:
            st.gyro = self._sensor(SENSOR_GYRO)
        if self.has_accel:
            st.accel = self._sensor(SENSOR_ACCEL)
        return st

    def rumble(self, large, small, ms=1000):
        """large/small are 0..255 motor strengths."""
        value = (large, small)
        if value == (0, 0) and self._rumble in (None, (0, 0)):
            return
        self._rumble = value
        sdl2.SDL_GameControllerRumble(self.ctrl, large * 257, small * 257, ms if any(value) else 0)

    def set_led(self, r, g, b):
        if self.has_led:
            sdl2.SDL_GameControllerSetLED(self.ctrl, int(r), int(g), int(b))

    def close(self):
        if self.ctrl:
            sdl2.SDL_GameControllerClose(self.ctrl)
            self.ctrl = None


class PadManager:
    """Opens every controller SDL finds and keeps the list current while they come and go."""

    def __init__(self):
        # JOYSTICK_THREAD: this program has no window, so SDL needs its own thread to
        # receive Windows' controller messages (without it Xbox pads never show up).
        for hint in (b"SDL_JOYSTICK_ALLOW_BACKGROUND_EVENTS", b"SDL_JOYSTICK_HIDAPI_PS5_RUMBLE",
                     b"SDL_JOYSTICK_HIDAPI_PS4_RUMBLE", b"SDL_JOYSTICK_THREAD"):
            sdl2.SDL_SetHint(hint, b"1")
        # Read Xbox pads through XInput: SDL's raw-input path only gets data while one of
        # this program's windows has focus, and the game has focus while we run.
        sdl2.SDL_SetHint(b"SDL_JOYSTICK_RAWINPUT", b"0")
        if sdl2.SDL_Init(sdl2.SDL_INIT_GAMECONTROLLER) != 0:
            raise RuntimeError("SDL could not start: " + _text(sdl2.SDL_GetError()))
        self.pads = {}            # instance id -> PhysicalPad
        self.virtual = {}         # instance id -> PhysicalPad or None (our own virtual pads, never routed)
        self.keep_virtual_open = False   # the self-test reads the virtual pads back through SDL
        self._capture_virtual = False
        self._event = sdl2.SDL_Event()
        self.update()

    def update(self):
        """Refresh controller state. Returns (added, removed) lists of PhysicalPad."""
        added, removed = [], []
        sdl2.SDL_GameControllerUpdate()
        ev = self._event
        while sdl2.SDL_PollEvent(ctypes.byref(ev)):
            if ev.type == sdl2.SDL_CONTROLLERDEVICEADDED:
                if self._capture_virtual and not self.keep_virtual_open:
                    self.virtual[sdl2.SDL_JoystickGetDeviceInstanceID(ev.cdevice.which)] = None
                    continue
                ctrl = sdl2.SDL_GameControllerOpen(ev.cdevice.which)
                if not ctrl:
                    continue
                pad = PhysicalPad(ctrl)
                if pad.instance_id in self.pads or pad.instance_id in self.virtual:
                    continue
                if self._capture_virtual:
                    self.virtual[pad.instance_id] = pad
                else:
                    self.pads[pad.instance_id] = pad
                    added.append(pad)
            elif ev.type == sdl2.SDL_CONTROLLERDEVICEREMOVED:
                pad = self.pads.pop(ev.cdevice.which, None)
                if pad:
                    pad.close()
                    removed.append(pad)
                else:
                    gone = self.virtual.pop(ev.cdevice.which, None)
                    if gone:
                        gone.close()
        return added, removed

    def capture_virtual(self, on):
        """While on, newly appearing controllers are treated as our own virtual pads."""
        self.update()
        self._capture_virtual = on

    def close(self):
        for pad in list(self.pads.values()) + list(self.virtual.values()):
            if pad is not None:
                pad.rumble(0, 0)
                pad.close()
        self.pads.clear()
        self.virtual.clear()
        sdl2.SDL_Quit()
