"""Checks the tool without the game and without real controllers.

1. Mapping: controller state -> Xbox 360 / PS4 reports (pure logic).
2. Loopback: creates the virtual pads, feeds them, and reads them back the way a game
   would (SDL and XInput), including touchpad, motion and rumble.

The loopback only uses the right stick, a resting touchpad finger and motion values,
so it cannot click or type anything on the desktop.
"""
import ctypes
import time

from . import state as S
from . import vpads
from .pads import PadManager

_results = []


def check(name, ok, detail=""):
    _results.append(ok)
    print(f"  {'PASS' if ok else 'FAIL'}  {name}" + (f"  [{detail}]" if detail else ""))


def near(a, b, tol):
    return abs(a - b) <= tol


def mapping_tests():
    print("Mapping")
    st = S.PadState(buttons=S.A | S.Y | S.UP | S.RIGHT | S.START, lx=-32768, ly=-32768, rt=32767)
    buttons, lt, rt, lx, ly, rx, ry = vpads.x360_fields(st)
    check("x360 buttons", buttons == 0x1000 | 0x8000 | 0x0001 | 0x0008 | 0x0010, hex(buttons))
    check("x360 stick up is positive Y", (lx, ly) == (-32768, 32767), f"{lx},{ly}")
    check("x360 triggers", (lt, rt) == (0, 255), f"{lt},{rt}")

    buttons, special, lt, rt, lx, ly, rx, ry = vpads.ds4_fields(st)
    check("ds4 cross + triangle + options", buttons & ~0xF == (1 << 5) | (1 << 7) | (1 << 13) | (1 << 11),
          hex(buttons))
    check("ds4 d-pad up-right", buttons & 0xF == 1, str(buttons & 0xF))
    check("ds4 stick up is 0", (lx, ly, rx, ry) == (0, 0, 128, 128), f"{lx},{ly},{rx},{ry}")
    check("ds4 triggers", (lt, rt) == (0, 255), f"{lt},{rt}")

    st = S.PadState(buttons=S.B | S.X | S.TOUCHPAD | S.GUIDE | S.BACK)
    buttons, special = vpads.ds4_fields(st)[:2]
    check("ds4 circle + square + share", buttons & ~0xF == (1 << 6) | (1 << 4) | (1 << 12), hex(buttons))
    check("ds4 PS + touchpad click", special == 3, str(special))
    check("ds4 d-pad released", buttons & 0xF == 8)
    check("x360 touchpad click acts as Back", vpads.x360_fields(S.PadState(buttons=S.TOUCHPAD))[0] == 0x0020)
    check("guide can be withheld", vpads.x360_fields(st, forward_guide=False)[0] & 0x0400 == 0)

    touch = vpads.ds4_touch(S.PadState(touch=((True, 1.0, 1.0), (False, 0.0, 0.0))))
    check("ds4 touch scaling", touch == ((1919, 941), None), str(touch))

    a = S.PadState(buttons=S.A, lx=30000, lt=100)
    b = S.PadState(buttons=S.B, lx=-5000, ly=9000, lt=20000)
    m = S.merge([a, b])
    check("shared control merges both pads", (m.buttons, m.lx, m.lt) == (S.A | S.B, 30000, 20000),
          f"{m.buttons},{m.lx},{m.lt}")

    from . import nav
    n = nav.Navigator()
    held = [n.feed(S.PadState(S.A), 0.0), n.feed(S.PadState(S.A), 0.1)]
    check("menu: a button already held is ignored", held == [[], []], str(held))
    fresh = [n.feed(S.PadState(0), 0.2), n.feed(S.PadState(S.A), 0.3), n.feed(S.PadState(S.A), 0.4)]
    check("menu: a new press counts once", fresh == [[], ["accept"], []], str(fresh))
    n.feed(S.PadState(0), 0.5)
    moves = [n.feed(S.PadState(S.DOWN), t) for t in (1.0, 1.2, 1.5, 1.55, 1.7)]
    check("menu: a held direction repeats", moves == [["down"], [], ["down"], [], ["down"]], str(moves))
    n.feed(S.PadState(0), 2.0)
    stick = n.feed(S.PadState(0, lx=30000, ly=4000), 2.1) + n.feed(S.PadState(S.START, lx=30000), 2.2)
    check("menu: stick and menu button", stick == ["right", "start"], str(stick))


class _XInputState(ctypes.Structure):
    _fields_ = [("packet", ctypes.c_uint32), ("buttons", ctypes.c_uint16),
                ("lt", ctypes.c_uint8), ("rt", ctypes.c_uint8),
                ("lx", ctypes.c_int16), ("ly", ctypes.c_int16),
                ("rx", ctypes.c_int16), ("ry", ctypes.c_int16)]


def _xinput_states():
    try:
        dll = ctypes.WinDLL("xinput1_4.dll")
    except OSError:
        return []
    out = []
    for slot in range(4):
        st = _XInputState()
        if dll.XInputGetState(slot, ctypes.byref(st)) == 0:
            out.append((slot, st.rx, st.ry))
    return out


def _wait(mgr, condition, timeout=2.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        mgr.update()
        if condition():
            return True
        time.sleep(0.005)
    return False


def loopback_tests():
    print("Loopback through the virtual controllers")
    mgr = PadManager()
    mgr.keep_virtual_open = True
    real = len(mgr.pads)
    mgr.capture_virtual(True)
    vx = vd = None
    try:
        vx = vpads.create("x360")
        vd = vpads.create("ds4")
        found = _wait(mgr, lambda: len(mgr.virtual) >= 2, 6.0)
        seen = [p for p in mgr.virtual.values() if p]
        check("both virtual pads show up as controllers", found, "; ".join(p.describe() for p in seen))
        rx360 = next((p for p in seen if p.kind == "xbox"), None)
        rds4 = next((p for p in seen if p.kind == "playstation"), None)

        if rx360:
            vx.send(S.PadState(rx=20000, ry=-12000))
            ok = _wait(mgr, lambda: near(rx360.read().rx, 20000, 300) and near(rx360.read().ry, -12000, 300))
            got = rx360.read()
            check("x360 stick arrives (SDL)", ok, f"rx={got.rx} ry={got.ry}")
            slots = _xinput_states()
            check("x360 stick arrives (XInput)", any(rx == 20000 and ry == 12000 for _, rx, ry in slots),
                  str(slots))
            import sdl2
            sdl2.SDL_GameControllerRumble(rx360.ctrl, 0x8000, 0x4000, 300)
            ok = _wait(mgr, lambda: any(vx.motors))
            check("x360 rumble from the game comes back", ok, str(vx.motors))
            sdl2.SDL_GameControllerRumble(rx360.ctrl, 0, 0, 0)
            vx.send(S.NEUTRAL)
            check("x360 returns to neutral", _wait(mgr, lambda: near(rx360.read().rx, 0, 300)))

        if rds4:
            sent_gyro, sent_accel = (1.0, -0.5, 0.25), (1.0, 9.0, -2.0)
            vd.send(S.PadState(rx=20000, ry=-12000, touch=((True, 0.25, 0.75), (False, 0.0, 0.0)),
                               gyro=sent_gyro, accel=sent_accel))
            ok = _wait(mgr, lambda: near(rds4.read().rx, 20000, 400) and near(rds4.read().ry, -12000, 400))
            got = rds4.read()
            check("ds4 stick arrives", ok, f"rx={got.rx} ry={got.ry}")
            ok = _wait(mgr, lambda: rds4.read().touch[0][0])
            down, tx, ty = rds4.read().touch[0]
            # SDL scales a DS4's touchpad height by 920 where the pad reports up to 941.
            check("ds4 touchpad finger arrives",
                  ok and near(tx, 0.25, 0.01) and near(ty, 0.75 * 941 / 920, 0.01),
                  f"down={down} x={tx:.3f} y={ty:.3f}")
            time.sleep(0.1)
            mgr.update()
            got = rds4.read()
            if got.gyro and got.accel:
                gyro_ok = all(near(g, s, 0.02) for g, s in zip(got.gyro, sent_gyro))
                accel_ok = all(near(a, s, 0.05) for a, s in zip(got.accel, sent_accel))
                check("ds4 gyro passes through 1:1", gyro_ok,
                      "sent " + str(sent_gyro) + " got " + ", ".join(f"{v:.3f}" for v in got.gyro))
                check("ds4 accelerometer passes through 1:1", accel_ok,
                      "sent " + str(sent_accel) + " got " + ", ".join(f"{v:.3f}" for v in got.accel))
            else:
                check("ds4 motion readable", False, "SDL reports no sensors on the virtual pad")
            import sdl2
            sdl2.SDL_GameControllerRumble(rds4.ctrl, 0x8000, 0x4000, 300)
            ok = _wait(mgr, lambda: any(vd.motors))
            check("ds4 rumble from the game comes back", ok, str(vd.motors))
            sdl2.SDL_GameControllerRumble(rds4.ctrl, 0, 0, 0)
            vd.send(S.NEUTRAL)
            check("ds4 finger lifts and stick returns", _wait(
                mgr, lambda: not rds4.read().touch[0][0] and near(rds4.read().rx, 0, 400)))
        check("no real controller was mistaken for a virtual one", len(mgr.pads) == real)
    finally:
        for v in (vx, vd):
            if v:
                v.close()
        mgr.close()


def _fake_checkpoint(path, character, in_control, scene="test scene"):
    """Write a tiny file in the game's save layout (u32 length + zlib, named variables)."""
    import struct
    import zlib
    mark = bytes.fromhex("2b092290")
    data = b"DetroitBecomeHuman test\x00"
    for who in ("Connor", "Kara", "Markus"):
        data += f"GM PlayerIs{who}".encode() + b"\x01\x20\xed\x51\xff\xff\xff\x2f" + mark
        data += bytes([1 if who == character else 0]) + b"\x00" * 8
    data += b"GM bPlayerGPActive" + b"\x01\x20\xff\xff\xff\x2f" + mark + bytes([in_control]) + b"\x00" * 8
    data += b"GM strSceneName" + b"\x01\x20\xff\xff\xff\x9f" + mark
    data += struct.pack("<I", len(scene)) + scene.encode() + b"\x00" * 8
    with open(path, "wb") as fh:
        fh.write(struct.pack("<I", len(data)) + zlib.compress(data))


def detection_tests():
    import os
    import queue
    import tempfile
    from . import detect
    print("Save detection")
    with tempfile.TemporaryDirectory() as root:
        cps = os.path.join(root, "Checkpoints-cv1-sv7", "Game", "Checkpoints")
        chapters = os.path.join(root, "Default-cv1-sv7", "Game", "Chapters")
        os.makedirs(os.path.join(cps, "04A Final"))
        os.makedirs(chapters)

        probe = os.path.join(root, "probe.qdsav")
        _fake_checkpoint(probe, "Kara", 1, "0201K Dark Night")
        info = detect.decode_checkpoint(probe)
        check("reads the flags out of a save", info == {"character": "Kara", "scene": "0201K Dark Night",
                                                        "in_control": 1, "paused": None}, str(info))
        cases = (
            ("04A MARKUS WAR HORROR.qdsav", "Kara", 0, ("Markus", True)),     # name beats stale flag
            ("04K HOUSE - CONNOR INTERVENTION.qdsav", "Connor", 1, ("Connor", True)),
            ("01K GO UPSTAIRS.qdsav", "Kara", 1, ("Kara", True)),             # flag during gameplay
            ("04K BACK IN THE HOUSE.qdsav", "Connor", 0, ("Kara", True)),     # chapter beats stale flag
            ("Checkpoint.qdsav", "Kara", 0, ("Kara", False)),                 # only a guess
        )
        for name, flag, gp, want in cases:
            _fake_checkpoint(probe, flag, gp)
            got = detect.checkpoint_character(os.path.join(cps, name), detect.decode_checkpoint(probe))[:2]
            check(f"decides '{name[:-6]}'", got == want, str(got))
        check("chapter file name gives the character",
              (detect.chapter_character("0201C Teammates.qdsav"), detect.chapter_character("02A Crossroads.qdsav"),
               detect.chapter_character("0101 Hostage.qdsav")) == ("Connor", None, "Connor"))

        watcher = detect.SaveWatcher([root], interval=0.05)
        watcher.start()
        try:
            _fake_checkpoint(os.path.join(cps, "04A Final", "04A KARA ABOUT TO DIE.qdsav"), "Markus", 0)
            ev = watcher.events.get(timeout=3)
            check("watcher reports a new checkpoint", (ev["character"], ev["sure"]) == ("Kara", True), str(ev))
            _fake_checkpoint(os.path.join(chapters, "0301M Mass Grave.qdsav"), "Kara", 0)
            ev = watcher.events.get(timeout=3)
            check("watcher reports a chapter start", (ev["character"], ev["source"]) == ("Markus", "chapter start"),
                  str(ev))
        except queue.Empty:
            check("watcher reports new saves", False, "no event within 3 s")
        finally:
            watcher.stop()
            watcher.join(1)


class _FakeWatcher:
    def __init__(self):
        import queue
        self.events = queue.Queue()

    def stop(self):
        pass


def router_tests():
    """Two extra virtual Xbox pads stand in for the players' real controllers."""
    import copy
    from . import config, router
    print("Router with two simulated controllers")
    vg = vpads._load_vgamepad()
    cfg = copy.deepcopy(config.DEFAULTS)
    config._validate(cfg)
    cfg.update(hide_controllers=False, handoff_rumble_ms=0, switch_hotkey="none")
    cfg["save_watcher"]["enabled"] = False
    quiet, router.log = router.log, lambda msg: None
    r = router.Router(cfg)
    fakes, rumbles = [], [[0, 0], [0, 0]]
    try:
        _wait(r.mgr, lambda: False, 1.0)     # let real controllers that are switched on show up first
        for i in range(2):
            known = set(r.mgr.pads)
            fake = vg.VX360Gamepad()

            def on_rumble(client, target, large, small, led, user, slot=rumbles[i]):
                slot[0], slot[1] = large, small

            fake.register_notification(on_rumble)
            fakes.append(fake)
            _wait(r.mgr, lambda: len(set(r.mgr.pads) - known) == 1, 6.0)
            new = [pad for iid, pad in r.mgr.pads.items() if iid not in known]
            if len(new) != 1:
                check("simulated controllers are detected", False, f"found {len(new)} new pads")
                return
            r.players[i].pad = new[0]
        fake = None      # the list holds the only references, so dropping one unplugs it
        check("simulated controllers are detected", True)
        r.choose_outputs()
        r.create_virtual_pads()
        out = r.vpads["x360"].pad.report
        check("two Xbox pads share one virtual Xbox pad",
              list(r.vpads) == ["x360"] and all(p.pad is not None for p in r.players),
              f"outputs={list(r.vpads)} pads={len(r.mgr.pads)}")

        def stick(i, x):
            fakes[i].report.sThumbRX = x
            fakes[i].update()

        def settle(want):
            end = time.monotonic() + 2.0
            while time.monotonic() < end:
                r.tick()
                if out.sThumbRX == want:
                    return True
                time.sleep(0.005)
            return False

        stick(0, 10000)
        stick(1, -30000)
        check("shared: the stronger stick wins", settle(-30000), str(out.sThumbRX))
        r.set_active(0, "test")
        check("player 1 in control: player 2 is blocked", settle(10000), str(out.sThumbRX))

        r.watcher = _FakeWatcher()
        r.watcher.events.put({"character": "Connor", "sure": True, "source": "test", "scene": "", "file": ""})
        check("save says Connor: player 2 takes over", settle(-30000) and r.active == 1, f"active={r.active}")
        r.watcher.events.put({"character": "Kara", "sure": False, "source": "test", "scene": "", "file": ""})
        settle(None)
        check("a guess does not override a decision", r.active == 1, f"active={r.active}")
        r.watcher.events.put({"character": "Markus", "sure": True, "source": "test", "scene": "", "file": ""})
        check("save says Markus: player 1 takes over", settle(10000) and r.active == 0, f"active={r.active}")

        p2, combo = r.players[1], S.PadState(buttons=S.LS | S.RS)
        now = time.monotonic()
        r._check_combo(p2, combo, now)
        r._check_combo(p2, combo, now + 0.2)
        early = r.active
        r._check_combo(p2, combo, now + 0.6)
        r._check_combo(p2, combo, now + 0.9)
        check("holding both sticks takes control once", (early, r.active) == (0, 1), f"{early}->{r.active}")
        r._check_combo(p2, S.NEUTRAL, now + 1.0)
        r._check_combo(p2, combo, now + 1.1)
        r._check_combo(p2, combo, now + 1.7)
        check("holding again releases control to shared", r.active is router.SHARED, f"active={r.active}")

        r.set_active(0, "test")
        r.vpads["x360"].motors = (100, 50)
        end = time.monotonic() + 2.0
        while time.monotonic() < end and rumbles[0] != [100, 50]:
            r.tick()
            time.sleep(0.01)
        check("game rumble goes to the player in control only", rumbles == [[100, 50], [0, 0]],
              f"p1={rumbles[0]} p2={rumbles[1]}")
        r.set_active(1, "test")
        end = time.monotonic() + 2.0
        while time.monotonic() < end and rumbles != [[0, 0], [100, 50]]:
            r.tick()
            time.sleep(0.01)
        check("rumble follows the handover", rumbles == [[0, 0], [100, 50]], f"p1={rumbles[0]} p2={rumbles[1]}")
        r.vpads["x360"].motors = (0, 0)
        r.set_active(router.SHARED, "test")

        # A character nobody owns: both players are asked, a fresh hold on A decides.
        import os
        import tempfile
        cfg["_path"] = os.path.join(tempfile.mkdtemp(prefix="coop_selftest_"), "config.json")
        cfg.update(claim_hold_ms=150, claim_timeout_s=5)
        r._assign("Kara", None)
        r._hand_over("Kara", "test")
        stick(0, 22222)
        check("new character: players are asked and nothing reaches the game",
              r.claim is not None and settle(0), f"claim={r.claim is not None} stick={out.sThumbRX}")
        button_a = vg.XUSB_BUTTON.XUSB_GAMEPAD_A
        fakes[1].press_button(button_a)
        fakes[1].update()
        end = time.monotonic() + 3.0
        while time.monotonic() < end and r.claim:
            r.tick()
            time.sleep(0.005)
        fakes[1].release_button(button_a)
        fakes[1].update()
        check("holding A takes the new character", r.claim is None and r.active == 1
              and "Kara" in r.players[1].characters, f"active={r.active} owners={[p.characters for p in r.players]}")
        check("the choice is saved", os.path.exists(cfg["_path"]))
        r._assign("Kara", 0)
        r.set_active(router.SHARED, "test")

        gone = r.players[1].pad
        fakes[1].unregister_notification()
        fakes[1].cmp_func = None
        fakes[1] = None
        end = time.monotonic() + 4.0
        while time.monotonic() < end and r.players[1].pad is gone:
            r.tick()
            time.sleep(0.01)
        check("a disconnected controller is noticed", r.players[1].pad is None)
        stick(0, 12345)
        check("the other player keeps working", settle(12345), str(out.sThumbRX))
        fakes[1] = vg.VX360Gamepad()
        end = time.monotonic() + 6.0
        while time.monotonic() < end and r.players[1].pad is None:
            r.tick()
            time.sleep(0.01)
        check("a reconnected controller goes back to its player", r.players[1].pad is not None)
    finally:
        router.log = quiet
        for fake in fakes:
            if fake is not None and fake.cmp_func is not None:
                fake.unregister_notification()
                fake.cmp_func = None
        fakes.clear()
        r.close()


def main():
    mapping_tests()
    detection_tests()
    loopback_tests()
    router_tests()
    failed = _results.count(False)
    print(f"\n{len(_results) - failed} passed, {failed} failed")
    return 1 if failed else 0
