"""The router: reads both players' controllers and lets only the right one through to the game."""
import ctypes
import os
import queue
import threading
import time

from . import config, detect, hidhide, ipc, live, nav, paths, vpads
from . import state as S
from .pads import PadManager

SHARED = None      # both controllers reach the game
LOG_FILE = paths.file("coop.log")
UI = ipc.Channel()  # talks to the app window when started with --ipc, silent otherwise


def log(msg):
    if UI.enabled:
        UI.emit("log", text=msg)
    else:
        print(f"[{time.strftime('%H:%M:%S')}] {msg}", flush=True)
    try:
        with open(LOG_FILE, "a", encoding="utf-8") as fh:
            fh.write(f"{time.strftime('%Y-%m-%d %H:%M:%S')} {msg}\n")
    except OSError:
        pass


def _vk(name):
    """'F9' -> Windows virtual-key code. Returns 0 for 'none' / unknown."""
    name = (name or "").strip().upper()
    if name.startswith("F") and name[1:].isdigit() and 1 <= int(name[1:]) <= 24:
        return 0x70 + int(name[1:]) - 1
    return 0


class Player:
    def __init__(self, index, cfg):
        self.index = index
        self.name = cfg["name"]
        self.characters = cfg["characters"]
        self.color = tuple(cfg["color"])
        self.pad = None
        self.output = None            # "x360" or "ds4"
        self.combo_since = None
        self.combo_fired = False
        self.sent_rumble = None
        self.sent_rumble_at = 0.0
        self.sent_led = None
        self.pulse_until = 0.0

    def label(self):
        who = "/".join(self.characters) or "no character"
        return f"{self.name} ({who})"


class Router:
    def __init__(self, cfg):
        self.cfg = cfg
        self.players = [Player(i, p) for i, p in enumerate(cfg["players"])]
        self.mgr = PadManager()
        self.vpads = {}
        self.active = SHARED
        self.watcher = None
        self.live = None
        self.character = None         # the character the game last reported
        self.claim = None             # set while the players choose who takes a new character
        self.menu = False             # True while the app window is in front: controllers steer it
        self.nav = nav.Navigator()
        self._rumble_seen = set()     # virtual pads the game has rumbled so far (logged once each)
        self.hidden = False
        self.combo_mask = 0
        for b in cfg["switch_combo"]:
            self.combo_mask |= S.BUTTON_NAMES[b]
        self.hotkey = _vk(cfg["switch_hotkey"])
        self._hotkey_down = False
        self._next_housekeeping = 0.0
        self._closed = False

    # ---------------------------------------------------------------- setup

    def assign_pads(self):
        """Each player presses A / Cross on the controller they want to use."""
        taken = set()
        released = {}                 # controller -> buttons seen let go since we started
        for p in self.players:
            log(f"{p.label()}: press A (Xbox) or Cross (PlayStation) on your controller...")
            UI.emit("need_pad", player=p.index)
            warned = 0.0
            while p.pad is None:
                self.mgr.update()
                self._check_commands()
                free = [pad for pad in self.mgr.pads.values() if pad.instance_id not in taken]
                if not free and time.monotonic() - warned > 10:
                    log("  waiting for a controller to be connected...")
                    warned = time.monotonic()
                for pad in self.mgr.pads.values():
                    # A press only counts when it is new: the press that started the engine
                    # from the app window must not also pick a controller.
                    buttons = pad.read().buttons
                    fresh = buttons & released.get(pad.instance_id, 0)
                    released[pad.instance_id] = ~buttons
                    if UI.enabled and fresh & S.START:
                        log("Cancelled with the controller.")
                        raise KeyboardInterrupt
                    if fresh & S.A and p.pad is None and pad.instance_id not in taken:
                        p.pad = pad
                        taken.add(pad.instance_id)
                time.sleep(0.01)
            log(f"  -> {p.pad.describe()}")
            UI.emit("pad", player=p.index, name=p.pad.name, kind=p.pad.kind)
            while p.pad.read().buttons & S.A:        # wait for the button to be let go
                self.mgr.update()
                time.sleep(0.01)

    def choose_outputs(self):
        mode = self.cfg["virtual_pad"]
        for p in self.players:
            p.output = mode if mode != "auto" else ("ds4" if p.pad.kind == "playstation" else "x360")

    def hide_real_pads(self):
        if not self.cfg["hide_controllers"] or self.cfg.get("_no_hide"):
            log("Controllers are NOT hidden from the game (hide_controllers is off).")
            return
        if not hidhide.cli_path():
            log("HidHide is not installed, so the game will also see the real controllers.")
            return
        try:
            paths, unmatched = hidhide.paths_for([p.pad for p in self.players], hidhide.gaming_devices())
            for pad in unmatched:
                log(f"Could not find {pad.name} in HidHide's device list; it stays visible to the game.")
            if not paths:
                return
            result = hidhide.hide(paths)
        except (RuntimeError, OSError) as exc:
            # Carry on without hiding: playing with doubled input beats not playing at all.
            self.hidden = os.path.exists(hidhide.BACKUP)      # put back whatever was changed so far
            log(f"HidHide problem: {exc}. The real controllers are NOT hidden, "
                "so the game may see every press twice.")
            return
        self.hidden = True
        if result["ok"]:
            log(f"Hid {len(paths)} device entr{'y' if len(paths) == 1 else 'ies'} from the game with HidHide.")
        else:
            log("HidHide did not accept the change. Try running this tool as administrator.")

    def create_virtual_pads(self):
        kinds = sorted({p.output for p in self.players})
        self.mgr.capture_virtual(True)
        for kind in kinds:
            self.vpads[kind] = vpads.create(kind, self.cfg["forward_guide_button"])
        deadline = time.monotonic() + 3.0
        while time.monotonic() < deadline and len(self.mgr.virtual) < len(kinds):
            self.mgr.update()
            time.sleep(0.02)
        time.sleep(0.3)
        self.mgr.capture_virtual(False)
        names = {"x360": "Xbox 360 controller", "ds4": "PS4 controller"}
        log("The game will see: " + " + ".join(f"virtual {names[k]}" for k in kinds))

    def start_watcher(self):
        if self.cfg.get("live_detection", True):
            try:
                self.live = live.LiveWatcher()
                log("Live detection is on: the active character is read from the running game.")
            except OSError as exc:
                log(f"Live detection could not start ({exc}); falling back to the save files.")
        if not self.cfg["save_watcher"]["enabled"]:
            return
        roots = detect.save_roots()
        if not roots:
            log("No Detroit save folder found yet; automatic switching is off until one exists.")
            return
        self.watcher = detect.SaveWatcher(roots, self.cfg["save_watcher"]["chapter_start_hint"])
        self.watcher.start()
        path, info = detect.latest_checkpoint(roots)
        if info:
            who, _, _ = detect.checkpoint_character(path, info)
            if who:
                log(f"Last checkpoint on disk: {who} ({info['scene']}).")

    # ---------------------------------------------------------------- switching

    def allowed(self, player):
        if self.claim or self.menu:
            return False              # nobody reaches the game during a choice or in the app's menu
        return self.active is SHARED or self.active == player.index

    def owner_of(self, character):
        return next((p for p in self.players if character in p.characters), None)

    def set_active(self, who, reason, character=None, announce=True):
        if self.claim:                # any decision ends an open choice
            UI.emit("claim_cancelled", character=self.claim["character"])
            self.claim = None
        elif who == self.active:
            return
        self.active = who
        if who is SHARED:
            log(f"Shared control: both controllers reach the game. ({reason})")
        else:
            p = self.players[who]
            log(f">>> {p.name} is in control. ({reason})")
            if self.cfg["handoff_rumble_ms"] > 0:
                p.pulse_until = time.monotonic() + self.cfg["handoff_rumble_ms"] / 1000.0
        if announce:
            UI.emit("active", who=who, character=character, reason=reason)

    # ---------------------------------------------------------------- choosing a new character

    def _start_claim(self, character):
        """A character nobody owns has appeared: both players are asked on screen."""
        if self.claim and self.claim["character"] == character:
            return
        now = time.monotonic()
        self.claim = {"character": character, "since": now, "held": [None, None],
                      "armed": [False, False], "sent": 0.0, "last": None}
        log(f"New character: {character}. Hold A (Xbox) or Cross (PlayStation) to play {character}.")
        UI.emit("claim", character=character, hold_ms=self.cfg["claim_hold_ms"],
                timeout_s=self.cfg["claim_timeout_s"])
        if self.cfg["handoff_rumble_ms"] > 0:
            for p in self.players:
                p.pulse_until = now + 0.18

    def _check_claim(self, states, now):
        c = self.claim
        hold = max(0.05, self.cfg["claim_hold_ms"] / 1000.0)
        progress = []
        for p, st in zip(self.players, states):
            i = p.index
            if p.pad is None or not st.buttons & S.A:
                c["armed"][i], c["held"][i] = True, None     # a press only counts once it is fresh
            elif c["armed"][i] and c["held"][i] is None:
                c["held"][i] = now
            progress.append(min(1.0, (now - c["held"][i]) / hold) if c["held"][i] is not None else 0.0)
        winner = next((i for i, v in enumerate(progress) if v >= 1.0), None)
        if winner is not None:
            self._finish_claim(winner)
        elif now - c["since"] > self.cfg["claim_timeout_s"]:
            self.set_active(SHARED, f"nobody chose {c['character']}", c["character"])
        elif progress != c["last"] and now - c["sent"] >= 0.03:
            c["last"], c["sent"] = progress, now
            UI.emit("claim_progress", progress=[round(v, 3) for v in progress])

    def _finish_claim(self, winner):
        character = self.claim["character"]
        self.claim = None
        self._assign(character, winner)
        try:
            config.save(self.cfg)
        except OSError as exc:
            log(f"Could not save the choice to config.json: {exc}")
        UI.emit("claimed", character=character, who=winner)
        self.active = object()        # not equal to anyone, so the handover below always happens
        self.set_active(winner, f"{self.players[winner].name} chose {character}", character, announce=False)

    def _assign(self, character, player_index):
        config.assign(self.cfg, character, player_index)
        for p, pc in zip(self.players, self.cfg["players"]):
            p.characters = pc["characters"]

    # ---------------------------------------------------------------- commands from the app

    def _check_commands(self):
        for cmd in UI.poll():
            name = cmd.get("cmd")
            if name == "quit":
                raise KeyboardInterrupt
            if name == "cycle":
                self.cycle("app")
            elif name == "reload":
                self._reload()
            elif name == "focus":
                self.menu = bool(cmd.get("on"))
                self.nav.reset()
            elif name == "assign" and cmd.get("character") in detect.CHARACTERS:
                who = cmd.get("player")
                if self.claim and self.claim["character"] == cmd["character"] and who in (0, 1):
                    self._finish_claim(who)

    def _reload(self):
        """The app changed config.json: take over names, colours and who owns whom."""
        try:
            fresh = config.load(self.cfg.get("_path"))
        except (config.ConfigError, OSError) as exc:
            log(f"Could not re-read the settings: {exc}")
            return
        for key in ("players", "handoff_rumble_ms", "lightbar", "ask_new_characters",
                    "claim_hold_ms", "claim_timeout_s", "overlay"):
            self.cfg[key] = fresh[key]
        for p, pc in zip(self.players, self.cfg["players"]):
            p.name, p.characters, p.color = pc["name"], pc["characters"], tuple(pc["color"])
            p.sent_led = None
        log("Settings updated.")
        if self.character:
            self._hand_over(self.character, f"{self.character}, assignment changed")

    def cycle(self, reason):
        order = [SHARED, 0, 1]
        self.set_active(order[(order.index(self.active) + 1) % len(order)], reason)

    def _check_combo(self, p, st, now):
        if not self.combo_mask or (st.buttons & self.combo_mask) != self.combo_mask:
            p.combo_since, p.combo_fired = None, False
            return
        if p.combo_since is None:
            p.combo_since = now
        elif not p.combo_fired and (now - p.combo_since) * 1000 >= self.cfg["switch_combo_hold_ms"]:
            p.combo_fired = True
            if self.active == p.index:
                self.set_active(SHARED, f"{p.name} released control")
            else:
                self.set_active(p.index, f"{p.name} took control")

    def _check_hotkey(self):
        if not self.hotkey:
            return
        down = bool(ctypes.windll.user32.GetAsyncKeyState(self.hotkey) & 0x8000)
        if down and not self._hotkey_down:
            self.cycle(self.cfg["switch_hotkey"])
        self._hotkey_down = down

    def _check_watcher(self):
        if self.live:
            while not self.live.messages.empty():
                state, text = self.live.messages.get_nowait()
                log(text)
                UI.emit("game", state=state)
            while not self.live.events.empty():
                ev = self.live.events.get_nowait()
                self._hand_over(ev["character"], f"{ev['character']}, read live from the game")
        if not self.watcher:
            return
        while True:
            try:
                ev = self.watcher.events.get_nowait()
            except queue.Empty:
                return
            if self.live and self.live.locked:
                continue          # the game itself is being read; a save only knows the past
            if not ev["sure"] and self.active is not SHARED:
                continue          # a guess must not override a decision already made
            self._hand_over(ev["character"], f"{ev['character']}, {ev['source']}: {ev['scene']}")

    def _hand_over(self, character, reason):
        self.character = character
        owner = self.owner_of(character)
        if owner is not None:
            self.set_active(owner.index, reason, character)
        elif self.cfg.get("ask_new_characters", True) and all(p.pad is not None for p in self.players):
            self._start_claim(character)
        else:
            self.set_active(SHARED, f"{reason} - nobody owns {character}", character)

    # ---------------------------------------------------------------- feedback

    def _game_rumble(self):
        """What the game wants to rumble right now. With two virtual pads the game only
        rumbles one of them (in practice the PS4 one), whoever is playing, so the strongest
        request from any of them goes to the player in control."""
        large = small = 0
        for kind, vp in self.vpads.items():
            motors = vp.motors
            if any(motors) and kind not in self._rumble_seen:
                self._rumble_seen.add(kind)
                names = {"x360": "Xbox 360 controller", "ds4": "PS4 controller"}
                log(f"The game sends rumble to the virtual {names.get(kind, kind)}.")
            large, small = max(large, motors[0]), max(small, motors[1])
        return large, small

    def _feedback(self, now):
        game_rumble = self._game_rumble()
        for p in self.players:
            if p.pad is None:
                continue
            if now < p.pulse_until:
                rumble = (220, 220)
            elif self.allowed(p):
                rumble = game_rumble
            else:
                rumble = (0, 0)
            if rumble != p.sent_rumble or (any(rumble) and now - p.sent_rumble_at > 0.4):
                p.pad.rumble(rumble[0], rumble[1])
                p.sent_rumble, p.sent_rumble_at = rumble, now

            if self.active is SHARED or self.claim:
                level = 0.35
            else:
                level = 1.0 if self.active == p.index else 0.05
            led = tuple(int(c * level) for c in p.color)
            if self.cfg["lightbar"] == "game" and self.allowed(p):
                led = getattr(self.vpads[p.output], "lightbar", None) or led
            if led != p.sent_led:
                p.pad.set_led(*led)
                p.sent_led = led

    def _hotplug(self, added, removed):
        for pad in removed:
            for p in self.players:
                if p.pad is pad:
                    p.pad, p.sent_rumble, p.sent_led = None, None, None
                    log(f"{p.name}'s controller disconnected. Reconnect it to continue.")
                    UI.emit("pad_lost", player=p.index)
        for pad in added:
            missing = [p for p in self.players if p.pad is None]
            if missing:
                missing[0].pad = pad
                log(f"{missing[0].name} is back on {pad.describe()}.")
                UI.emit("pad", player=missing[0].index, name=pad.name, kind=pad.kind)
                if self.hidden:
                    threading.Thread(target=self._hide_again, args=(pad,), daemon=True).start()

    def _hide_again(self, pad):
        """A controller can come back under a new device ID (Bluetooth reconnect, another
        USB port), which HidHide does not know yet. Runs in its own thread: HidHide's
        command-line tool takes a moment and the controllers must keep flowing meanwhile."""
        try:
            paths, _ = hidhide.paths_for([pad], hidhide.gaming_devices(), loose=False)
            added = hidhide.hide(paths)["added"] if paths else []
        except Exception as exc:              # never let this take the router down
            log(f"Could not re-check HidHide after the reconnect: {exc}")
            return
        if added:
            log(f"{pad.name} came back under a new device ID; hid it from the game again.")

    # ---------------------------------------------------------------- main loop

    def tick(self):
        """One pass: read both controllers, forward whoever is allowed, handle switching."""
        added, removed = self.mgr.update()
        if added or removed:
            self._hotplug(added, removed)
        now = time.monotonic()
        states = []
        for p in self.players:
            st = p.pad.read() if p.pad else S.NEUTRAL
            self._check_combo(p, st, now)
            if p.pad and p.pad.kind == "xbox" and p.output == "ds4" and st.buttons & S.BACK:
                st.buttons = (st.buttons & ~S.BACK) | S.TOUCHPAD   # View acts as the touchpad click
            states.append(st)
        if self.claim:
            self._check_claim(states, now)
        elif self.menu:
            actions = self.nav.feed(S.merge(states), now)
            if actions:                   # the window shows the button symbols of the controller in use
                kind = next((p.pad.kind for p, st in zip(self.players, states) if p.pad and nav.busy(st)), None)
                for action in actions:
                    UI.emit("nav", action=action, kind=kind)
        for kind, vp in self.vpads.items():
            sources = [st for p, st in zip(self.players, states)
                       if p.output == kind and self.allowed(p)]
            vp.send(S.merge(sources))
        if now >= self._next_housekeeping:
            self._next_housekeeping = now + 0.02
            self._check_commands()
            self._check_hotkey()
            self._check_watcher()
            self._feedback(now)

    def run(self):
        interval = 1.0 / max(50, int(self.cfg["poll_hz"]))
        log(f"Running. {self.cfg['switch_hotkey']} cycles Player 1 / Player 2 / shared. "
            f"Hold {' + '.join(self.cfg['switch_combo'])} on a controller to take or release control. "
            "Ctrl+C quits.")
        log("Shared control: both controllers reach the game until a character is detected or someone takes control.")
        UI.emit("running", outputs=sorted(self.vpads))
        while True:
            self.tick()
            time.sleep(interval)

    def close(self):
        if self._closed:
            return
        self._closed = True
        if self.watcher:
            self.watcher.stop()
        if self.live:
            self.live.stop()
        for p in self.players:
            if p.pad:
                p.pad.rumble(0, 0)
        for vp in self.vpads.values():
            vp.close()
        self.vpads.clear()
        self.mgr.close()
        if self.hidden:
            try:
                if hidhide.restore():
                    log("HidHide settings restored.")
            except (RuntimeError, OSError) as exc:
                log(f"HidHide problem: could not put its settings back ({exc}). "
                    "They are put back at the next start, or with the 'unhide' command.")


def _install_close_handler(router):
    """Restore HidHide even when the console window is closed with the X button."""
    handler_type = ctypes.WINFUNCTYPE(ctypes.c_int, ctypes.c_uint)

    def on_event(event):
        if event in (2, 5, 6):          # close, logoff, shutdown
            if router.hidden:
                try:
                    hidhide.restore()
                except (RuntimeError, OSError):
                    pass                # the backup file stays, so the next start restores
        return 0

    handler = handler_type(on_event)
    ctypes.windll.kernel32.SetConsoleCtrlHandler(handler, 1)
    return handler                      # keep a reference alive


def main(cfg, hide=True, app=False):
    if app:
        UI.start()
    try:
        if hidhide.cli_path() and hidhide.restore():
            log("Restored HidHide settings left over from a previous run.")
    except (RuntimeError, OSError) as exc:
        log(f"HidHide problem: could not put back the settings of a previous run ({exc}).")
    if not hide:
        cfg["_no_hide"] = True        # for this run only; never written back to config.json
    router = Router(cfg)
    keep = _install_close_handler(router)
    try:
        router.assign_pads()
        router.choose_outputs()
        router.hide_real_pads()
        router.create_virtual_pads()
        router.start_watcher()
        router.run()
    except KeyboardInterrupt:
        log("Stopping.")
    except Exception as exc:
        log(f"Stopped because of an error: {exc!r}")
        raise
    finally:
        router.close()
        UI.emit("stopped")
        del keep
