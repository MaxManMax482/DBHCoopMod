"""Works out which character is being played from the game's save files.

The game writes a checkpoint save (zlib-compressed) that contains its global script
variables by name, among them "GM PlayerIsConnor", "GM PlayerIsKara" and
"GM PlayerIsMarkus". Exactly one of them is set.
"""
import glob
import os
import queue
import re
import struct
import threading
import time
import zlib

CHARACTERS = ("Connor", "Kara", "Markus")
_MARK = bytes.fromhex("2b092290")          # precedes a variable's value in the save stream
_TYPE_BOOL, _TYPE_STRING = 0x2F, 0x9F
_CHAPTER = re.compile(r"^(\d{4})([CKM])?\b")
_LETTER = {"C": "Connor", "K": "Kara", "M": "Markus"}


def saved_games_folder():
    """The user's Saved Games folder. Windows lets people move it, so ask Windows where it is."""
    try:
        import ctypes
        from ctypes import wintypes

        class GUID(ctypes.Structure):
            _fields_ = [("a", wintypes.DWORD), ("b", wintypes.WORD), ("c", wintypes.WORD), ("d", ctypes.c_ubyte * 8)]

        saved_games = GUID(0x4C5C32FF, 0xBB9D, 0x43B0,
                           (ctypes.c_ubyte * 8)(0xB5, 0xB4, 0x2D, 0x72, 0xE5, 0x4E, 0xAA, 0xA4))
        found = ctypes.c_wchar_p()
        ask = ctypes.windll.shell32.SHGetKnownFolderPath
        ask.argtypes = [ctypes.POINTER(GUID), wintypes.DWORD, wintypes.HANDLE, ctypes.POINTER(ctypes.c_wchar_p)]
        ask.restype = ctypes.c_long
        if ask(ctypes.byref(saved_games), 0, None, ctypes.byref(found)) == 0 and found.value:
            folder = found.value
            ctypes.windll.ole32.CoTaskMemFree(ctypes.cast(found, ctypes.c_void_p))
            return folder
    except Exception:
        pass
    return os.path.join(os.path.expanduser("~"), "Saved Games")


def save_roots():
    base = os.path.join(glob.escape(saved_games_folder()), "Quantic Dream",
                        "Detroit Become Human", "S", "*", "R", "*")
    return [p for p in glob.glob(base) if os.path.isdir(p)]


def _variable(data, name):
    nb = name.encode()
    i = data.find(nb)
    if i < 0:
        return None
    j = data.find(_MARK, i + len(nb), i + len(nb) + 40)
    if j < 0:
        return None
    kind, v = data[j - 1], j + 4
    if kind == _TYPE_BOOL:
        return data[v]
    if kind == _TYPE_STRING:
        n = struct.unpack_from("<I", data, v)[0]
        return data[v + 4:v + 4 + n].decode("latin1")
    return None


def decode_checkpoint(path):
    """Return {'character', 'scene', 'in_control', 'paused'} or None if the file can't be read."""
    try:
        with open(path, "rb") as fh:
            raw = fh.read()
        data = zlib.decompress(raw[4:])
    except (OSError, zlib.error):
        return None
    flags = {c: _variable(data, f"GM PlayerIs{c}") for c in CHARACTERS}
    playing = [c for c, v in flags.items() if v == 1]
    return {
        "character": playing[0] if len(playing) == 1 else None,
        "scene": _variable(data, "GM strSceneName"),
        "in_control": _variable(data, "GM bPlayerGPActive"),
        "paused": _variable(data, "GM bPauseActivated"),
    }


_NAMED = re.compile(r"\b(CONNOR|KARA|MARKUS)\b")
_CHECKPOINT_PREFIX = re.compile(r"^\d{2}([CKM])\b")


def checkpoint_character(path, info):
    """Who plays after this checkpoint: (character, sure, why).

    The game saves at the moment one section ends and the next begins. The flags inside
    the file still describe the section that just ended, while the file name describes
    the one that starts ("04A MARKUS WAR HORROR" holds Kara's flags). So a character in
    the file name wins; the flags are trusted when they were saved during gameplay.
    """
    name = os.path.splitext(os.path.basename(path))[0]
    named = {m.title() for m in _NAMED.findall(name.upper())}
    if len(named) == 1:
        return named.pop(), True, "checkpoint name"
    flags = info.get("character")
    if flags and info.get("in_control") == 1:
        return flags, True, "in-game flag"
    m = _CHECKPOINT_PREFIX.match(name)
    if m:
        return _LETTER[m.group(1)], True, "chapter"
    if flags:
        return flags, False, "in-game flag, saved between sections"
    return None, False, "unknown"


def chapter_character(filename):
    """'0201C Teammates.qdsav' -> 'Connor'. Mixed chapters ('02A ...') give None."""
    name = os.path.basename(filename)
    if name.startswith("0101 Hostage"):
        return "Connor"
    m = _CHAPTER.match(name)
    return _LETTER.get(m.group(2)) if m else None


def _scan(root):
    """All save files under a save root as {path: (mtime, size)}."""
    found = {}
    patterns = (os.path.join(root, "Checkpoints-*", "Game", "Checkpoints", "**", "*.qdsav"),
                os.path.join(root, "Default-*", "Game", "Chapters", "*.qdsav"))
    for pattern in patterns:
        for path in glob.glob(pattern, recursive=True):
            try:
                st = os.stat(path)
            except OSError:
                continue
            found[path] = (st.st_mtime, st.st_size)
    return found


def _is_chapter_file(path):
    return os.path.basename(os.path.dirname(path)).lower() == "chapters"


def latest_checkpoint(roots=None):
    """(path, info) of the most recently written checkpoint, or (None, None)."""
    best = None
    for root in roots or save_roots():
        for path, (mtime, _) in _scan(root).items():
            if not _is_chapter_file(path) and (best is None or mtime > best[0]):
                best = (mtime, path)
    if not best:
        return None, None
    return best[1], decode_checkpoint(best[1])


class SaveWatcher(threading.Thread):
    """Puts {'character', 'source', 'file', 'scene'} on .events whenever the game writes a save."""

    def __init__(self, roots=None, chapter_hint=True, interval=0.25):
        super().__init__(daemon=True)
        self.roots = roots or save_roots()
        self.chapter_hint = chapter_hint
        self.interval = interval
        self.events = queue.Queue()
        self._halt = threading.Event()
        self._seen = {}
        self._pending = {}
        for root in self.roots:
            self._seen.update(_scan(root))

    def stop(self):
        self._halt.set()

    def run(self):
        while not self._halt.wait(self.interval):
            current = {}
            for root in self.roots:
                current.update(_scan(root))
            for path, stamp in current.items():
                if self._seen.get(path) == stamp:
                    continue
                # Wait until the file stops changing before reading it.
                if self._pending.get(path) != stamp:
                    self._pending[path] = stamp
                    continue
                if self._process(path):
                    self._seen[path] = stamp
                    self._pending.pop(path, None)

    def _process(self, path):
        name = os.path.basename(path)
        if _is_chapter_file(path):
            if self.chapter_hint:
                who = chapter_character(path)
                if who:
                    self.events.put({"character": who, "sure": True, "source": "chapter start",
                                     "file": name, "scene": name[:-6]})
            return True
        info = decode_checkpoint(path)
        if info is None:
            return False          # still being written, try again next round
        who, sure, why = checkpoint_character(path, info)
        if who:
            self.events.put({"character": who, "sure": sure, "source": why,
                             "file": name, "scene": name[:-6]})
        return True


def print_table(roots=None):
    """Diagnostic: the active-character flags of every checkpoint on disk."""
    rows = []
    for root in roots or save_roots():
        for path, (mtime, _) in sorted(_scan(root).items(), key=lambda kv: kv[1][0]):
            if _is_chapter_file(path):
                continue
            info = decode_checkpoint(path) or {}
            who, sure, why = checkpoint_character(path, info)
            rows.append((time.strftime("%Y-%m-%d %H:%M", time.localtime(mtime)),
                         (who or "?") + ("" if sure else "?"), why,
                         info.get("character") or "?", os.path.basename(path)))
    if not rows:
        print("No checkpoint saves found.")
        return
    print(f"{'written':<17} {'plays next':<10} {'decided by':<36} {'flag':<7} file")
    for when, who, why, flag, name in rows:
        print(f"{when:<17} {who:<10} {why:<36} {flag:<7} {name}")
