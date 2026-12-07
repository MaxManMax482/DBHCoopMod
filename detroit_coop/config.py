"""Loads config.json and fills in defaults."""
import json
import os

from . import paths
from .detect import CHARACTERS
from .state import BUTTON_NAMES

DEFAULT_PATH = paths.file("config.json")

DEFAULTS = {
    "players": [
        {"name": "Player 1", "characters": ["Markus", "Kara"], "color": [0, 110, 255]},
        {"name": "Player 2", "characters": ["Connor"], "color": [255, 70, 0]},
    ],
    "virtual_pad": "auto",          # auto | x360 | ds4
    "hide_controllers": True,
    "forward_guide_button": True,
    "switch_hotkey": "F9",
    "switch_combo": ["leftstick", "rightstick"],
    "switch_combo_hold_ms": 500,
    "handoff_rumble_ms": 350,
    "lightbar": "player",           # player | game
    "poll_hz": 500,
    "live_detection": True,         # read the active character from the running game
    "save_watcher": {"enabled": True, "chapter_start_hint": True},
    "ask_new_characters": True,     # a character nobody owns: let the players choose on screen
    "claim_hold_ms": 700,           # how long A / Cross must be held to take a new character
    "claim_timeout_s": 20,          # nobody chose: both players share that character for now
    # corner: top-right | top-left | bottom-right | bottom-left; size: 1.0 = normal
    "overlay": {"enabled": True, "seconds": 2.8, "corner": "top-right", "size": 1.0},
    "launch_game": True,            # START in the app also starts the game through Steam
}
CORNERS = ("top-right", "top-left", "bottom-right", "bottom-left")


class ConfigError(Exception):
    pass


def load(path=None):
    path = path or DEFAULT_PATH
    cfg = json.loads(json.dumps(DEFAULTS))
    if os.path.exists(path):
        try:
            with open(path, encoding="utf-8") as fh:
                user = json.load(fh)
        except json.JSONDecodeError as e:
            raise ConfigError(f"{path} is not valid JSON: {e}")
        for key, value in user.items():
            if isinstance(value, dict) and isinstance(cfg.get(key), dict):
                cfg[key].update(value)
            else:
                cfg[key] = value
    _validate(cfg)
    cfg["_path"] = path
    return cfg


def save(cfg, path=None):
    """Write the settings back to config.json (internal keys starting with '_' stay out)."""
    path = path or cfg.get("_path") or DEFAULT_PATH
    data = {k: v for k, v in cfg.items() if not k.startswith("_")}
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(data, fh, indent=2)
        fh.write("\n")
    os.replace(tmp, path)


def assign(cfg, character, player_index):
    """Give a character to one player (or to nobody with None) in the settings dict."""
    for i, p in enumerate(cfg["players"]):
        owned = [c for c in p["characters"] if c != character]
        if i == player_index:
            owned.append(character)
        p["characters"] = owned


def _validate(cfg):
    if len(cfg["players"]) != 2:
        raise ConfigError("config needs exactly 2 players.")
    owned = {}
    for p in cfg["players"]:
        p.setdefault("name", "Player")
        p["characters"] = [c.strip().title() for c in p.get("characters", [])]
        p.setdefault("color", [255, 255, 255])
        for c in p["characters"]:
            if c not in CHARACTERS:
                raise ConfigError(f"unknown character '{c}' (use {', '.join(CHARACTERS)}).")
            if c in owned:
                raise ConfigError(f"{c} is assigned to both {owned[c]} and {p['name']}.")
            owned[c] = p["name"]
    if cfg["virtual_pad"] not in ("auto", "x360", "ds4"):
        raise ConfigError("virtual_pad must be auto, x360 or ds4.")
    if cfg["overlay"].get("corner") not in CORNERS:
        raise ConfigError(f"overlay corner must be one of {', '.join(CORNERS)}.")
    for b in cfg["switch_combo"]:
        if b not in BUTTON_NAMES:
            raise ConfigError(f"unknown button '{b}' in switch_combo (use {', '.join(BUTTON_NAMES)}).")
