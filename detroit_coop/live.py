"""Reads the active character straight from the running game. Read-only: nothing is ever
written to the game.

The game keeps its script variables as objects in memory. Each object holds its name
("GM PlayerIsKara"), a pointer to its value and a pointer to its ID text:

    object + 0x40  pointer to the name (stored inside the object at + 0x48)
    object + 0x88  name length
    object + 0x90  pointer to the value        (1 = this character is being played)
    object + 0x98  pointer to the ID text      (same IDs as in the save files)
    object + 0xA0  pointer to the value record (value is 8 bytes into it)

The objects move when the game loads a new part, so they are checked all the time and
searched again when they are gone. Searching the game's memory keeps a processor core
busy for a while, which is why this runs as its own process (see LiveWatcher) and only
reports changes on its standard output.
"""
import ctypes
import ctypes.wintypes as wt
import json
import os
import queue
import struct
import subprocess
import sys
import threading
import time

EXE = "DetroitBecomeHuman.exe"
PREFIX = b"GM PlayerIs"
IDS = {
    "Connor": b"247c45fc-da57-4da2-931a-07f49ea2cfb7",
    "Kara": b"9a9b593f-22e9-4c5f-b922-01fdfcd3f70d",
    "Markus": b"7e7fe33b-1002-4d8b-8d5f-4fe858c64408",
}
NAME_AT, OBJECT_SIZE = 0x48, 0xB0

_PROCESS_QUERY_INFORMATION, _PROCESS_VM_READ, _SYNCHRONIZE = 0x0400, 0x0010, 0x00100000
_MEM_COMMIT, _MEM_PRIVATE = 0x1000, 0x20000
_WRITABLE, _NO_ACCESS = 0xCC, 0x101          # RW / WC / XRW / XWC; NOACCESS / GUARD
_WAIT_TIMEOUT = 0x102

_k32 = ctypes.WinDLL("kernel32", use_last_error=True)


class _MemoryInfo(ctypes.Structure):
    _fields_ = [("BaseAddress", ctypes.c_void_p), ("AllocationBase", ctypes.c_void_p),
                ("AllocationProtect", wt.DWORD), ("PartitionId", wt.WORD),
                ("RegionSize", ctypes.c_size_t), ("State", wt.DWORD),
                ("Protect", wt.DWORD), ("Type", wt.DWORD)]


class _ProcessEntry(ctypes.Structure):
    _fields_ = [("dwSize", wt.DWORD), ("cntUsage", wt.DWORD), ("th32ProcessID", wt.DWORD),
                ("th32DefaultHeapID", ctypes.c_size_t), ("th32ModuleID", wt.DWORD),
                ("cntThreads", wt.DWORD), ("th32ParentProcessID", wt.DWORD),
                ("pcPriClassBase", ctypes.c_long), ("dwFlags", wt.DWORD),
                ("szExeFile", ctypes.c_wchar * 260)]


_k32.OpenProcess.restype = wt.HANDLE
_k32.OpenProcess.argtypes = [wt.DWORD, wt.BOOL, wt.DWORD]
_k32.CloseHandle.argtypes = [wt.HANDLE]
_k32.WaitForSingleObject.restype = wt.DWORD
_k32.WaitForSingleObject.argtypes = [wt.HANDLE, wt.DWORD]
_k32.VirtualQueryEx.restype = ctypes.c_size_t
_k32.VirtualQueryEx.argtypes = [wt.HANDLE, ctypes.c_void_p, ctypes.POINTER(_MemoryInfo), ctypes.c_size_t]
_k32.ReadProcessMemory.restype = wt.BOOL
_k32.ReadProcessMemory.argtypes = [wt.HANDLE, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_size_t,
                                   ctypes.POINTER(ctypes.c_size_t)]
_k32.CreateToolhelp32Snapshot.restype = wt.HANDLE
_k32.CreateToolhelp32Snapshot.argtypes = [wt.DWORD, wt.DWORD]
_k32.Process32FirstW.argtypes = [wt.HANDLE, ctypes.POINTER(_ProcessEntry)]
_k32.Process32NextW.argtypes = [wt.HANDLE, ctypes.POINTER(_ProcessEntry)]


def find_game(exe=EXE):
    """Process ID of the running game, or None."""
    snap = _k32.CreateToolhelp32Snapshot(0x2, 0)
    if not snap or snap == wt.HANDLE(-1).value:
        return None
    try:
        entry = _ProcessEntry()
        entry.dwSize = ctypes.sizeof(entry)
        ok = _k32.Process32FirstW(snap, ctypes.byref(entry))
        while ok:
            if entry.szExeFile.lower() == exe.lower():
                return entry.th32ProcessID
            ok = _k32.Process32NextW(snap, ctypes.byref(entry))
    finally:
        _k32.CloseHandle(snap)
    return None


class Process:
    """A process opened for reading only."""

    def __init__(self, pid):
        self.pid = pid
        self.handle = _k32.OpenProcess(_PROCESS_QUERY_INFORMATION | _PROCESS_VM_READ | _SYNCHRONIZE,
                                       False, pid)
        if not self.handle:
            raise OSError(ctypes.get_last_error(), f"cannot open process {pid}")
        self._got = ctypes.c_size_t()

    def close(self):
        if self.handle:
            _k32.CloseHandle(self.handle)
            self.handle = None

    def alive(self):
        return _k32.WaitForSingleObject(self.handle, 0) == _WAIT_TIMEOUT

    def read(self, address, size):
        buf = ctypes.create_string_buffer(size)
        if not _k32.ReadProcessMemory(self.handle, ctypes.c_void_p(address), buf, size,
                                      ctypes.byref(self._got)):
            return None
        return buf.raw if self._got.value == size else None

    def read_into(self, address, cbuf, size):
        """Fill a reusable buffer; returns the number of bytes read (0 on failure)."""
        if not _k32.ReadProcessMemory(self.handle, ctypes.c_void_p(address), cbuf, size,
                                      ctypes.byref(self._got)):
            return 0
        return self._got.value

    def regions(self):
        """(start, size) of the memory the game can write to: where its objects live."""
        info, address = _MemoryInfo(), 0
        while _k32.VirtualQueryEx(self.handle, ctypes.c_void_p(address), ctypes.byref(info),
                                  ctypes.sizeof(info)):
            base, size = info.BaseAddress or 0, info.RegionSize
            if (info.State == _MEM_COMMIT and info.Type == _MEM_PRIVATE
                    and info.Protect & _WRITABLE and not info.Protect & _NO_ACCESS):
                yield base, size
            address = base + size
            if address >= 0x7FFFFFFF0000:
                break


def check_object(proc, name_address):
    """If a real 'GM PlayerIs<character>' variable sits here: (character, object, value address,
    neighbours). Otherwise None. The ID text makes a chance match practically impossible."""
    obj = name_address - NAME_AT
    blob = proc.read(obj, OBJECT_SIZE)
    if not blob:
        return None
    name = blob[NAME_AT:NAME_AT + 64].split(b"\0")[0]
    character = name[len(PREFIX):].decode("latin1")
    if not name.startswith(PREFIX) or character not in IDS:
        return None
    q = lambda off: struct.unpack_from("<Q", blob, off)[0]
    if q(0x40) != name_address or struct.unpack_from("<I", blob, 0x88)[0] != len(name):
        return None
    value_at, id_at, record = q(0x90), q(0x98), q(0xA0)
    if value_at != record + 8 or proc.read(id_at, 36) != IDS[character]:
        return None
    return character, obj, value_at, {q(0x08), q(0x10)}


def _pick(found):
    """One object per character out of the candidates, or None if a character is missing.
    Old copies can linger in freed memory; the live three sit next to each other in a list."""
    if any(not found.get(c) for c in IDS):
        return None
    for kara in found["Kara"]:
        for connor in found["Connor"]:
            for markus in found["Markus"]:
                if kara[2] == {connor[0], markus[0]} and kara[0] in connor[2] and kara[0] in markus[2]:
                    return {"Kara": kara, "Connor": connor, "Markus": markus}
    return None


def locate(proc, hint=None, chunk=16 << 20, stop=None):
    """Search the game's memory for the three flag objects.
    Returns {character: (object, value address)} or None."""
    regions = list(proc.regions())
    if hint is None:
        hint = 0x90000000                       # where the game's script heap has been so far
    regions.sort(key=lambda r: 0 if r[0] <= hint < r[0] + r[1] else min(abs(r[0] - hint), abs(r[0] + r[1] - hint)))
    overlap = 128
    buf = bytearray(chunk + overlap)
    cbuf = (ctypes.c_char * len(buf)).from_buffer(buf)
    found = {c: [] for c in IDS}
    seen = set()
    for base, size in regions:
        offset = 0
        while offset < size:
            if stop is not None and stop():
                return None
            got = proc.read_into(base + offset, cbuf, min(len(buf), size - offset))
            i = buf.find(PREFIX, 0, got) if got else -1
            fresh = False
            while i >= 0:
                address = base + offset + i
                if address not in seen:
                    seen.add(address)
                    hit = check_object(proc, address)
                    if hit:
                        found[hit[0]].append(hit[1:])
                        fresh = True
                i = buf.find(PREFIX, i + 1, got)
            if fresh:
                picked = _pick(found)
                if picked:
                    return {c: (o, v) for c, (o, v, _) in picked.items()}
            offset += chunk
    if all(len(found[c]) == 1 for c in IDS):    # complete and unambiguous, just not adjacent
        return {c: found[c][0][:2] for c in IDS}
    return None


def read_flags(proc, where):
    """{character: value} or None when the objects are no longer there."""
    flags = {}
    for character, (obj, value_at) in where.items():
        raw = proc.read(value_at, 1)
        if raw is None:
            return None
        flags[character] = raw[0]
    return flags


def still_there(proc, where):
    for character, (obj, value_at) in where.items():
        hit = check_object(proc, obj + NAME_AT)
        if not hit or hit[0] != character or hit[2] != value_at:
            return False
    return True


def _parent_gone(parent):
    return parent is not None and not parent.alive()


def serve(out=sys.stdout, parent_pid=None, poll=0.1):
    """Child-process loop: prints one JSON object per line whenever something changes."""
    def say(**msg):
        try:
            out.write(json.dumps(msg) + "\n")
            out.flush()
        except (OSError, ValueError):
            raise SystemExit(0)                 # nobody is listening any more

    parent = None
    if parent_pid:
        try:
            parent = Process(parent_pid)
        except OSError:
            parent = None
    last_hint = None
    while not _parent_gone(parent):
        pid = find_game()
        if pid is None:
            time.sleep(2.0)
            continue
        try:
            proc = Process(pid)
        except OSError as exc:
            say(event="error", text=f"cannot read the game's memory: {exc}")
            time.sleep(10.0)
            continue
        say(event="game", pid=pid)
        where, reported, pending, checked = None, None, (None, 0), 0.0
        while proc.alive() and not _parent_gone(parent):
            if where is None:
                started = time.monotonic()
                where = locate(proc, last_hint, stop=lambda: _parent_gone(parent) or not proc.alive())
                if where is None:
                    time.sleep(3.0)             # menus and loading screens have no flags yet
                    continue
                last_hint = where["Kara"][0]
                say(event="found", seconds=round(time.monotonic() - started, 1))
                checked = time.monotonic()
            now = time.monotonic()
            flags = read_flags(proc, where)
            if flags is None or (now - checked > 1.0 and not still_there(proc, where)):
                where, pending = None, (None, 0)
                say(event="lost")
                continue
            if now - checked > 1.0:
                checked = now
            active = [c for c, v in flags.items() if v == 1]
            current = active[0] if len(active) == 1 and all(v in (0, 1) for v in flags.values()) else None
            # Two identical readings in a row: during a handover the flags flip one by one.
            pending = (current, pending[1] + 1) if current == pending[0] else (current, 1)
            if current and pending[1] >= 2 and current != reported:
                reported = current
                say(event="character", character=current)
            time.sleep(poll)
        proc.close()
        say(event="closed")
    return 0


class LiveWatcher:
    """Runs `serve` in a separate process and turns its output into router events."""

    def __init__(self):
        self.events = queue.Queue()
        self.messages = queue.Queue()     # (state, text): searching / live / loading / closed / error
        self.locked = False               # True while the flags are being read from the game
        self.character = None
        if getattr(sys, "frozen", False):                 # the packaged app starts itself again
            command, folder = [sys.executable, "live"], None
        else:
            base = getattr(sys, "_base_executable", None) or sys.executable
            command = [base, "-m", "detroit_coop.live"]
            folder = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        flags = getattr(subprocess, "CREATE_NO_WINDOW", 0) | 0x4000      # below-normal priority
        self.proc = subprocess.Popen(
            command + ["--serve", str(os.getpid())], cwd=folder,
            stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True,
            creationflags=flags)
        threading.Thread(target=self._pump, daemon=True).start()

    def _pump(self):
        for line in self.proc.stdout:
            try:
                msg = json.loads(line)
            except ValueError:
                continue
            kind = msg.get("event")
            if kind == "character":
                self.character = msg["character"]
                self.events.put({"character": msg["character"], "sure": True, "source": "live",
                                 "file": "", "scene": "read from the running game"})
            elif kind == "found":
                self.locked = True
                self.messages.put(("live", f"Reading the active character live from the game "
                                           f"(found after {msg['seconds']} s)."))
            elif kind == "lost":
                self.locked = False
                self.messages.put(("loading", "The game is loading; looking for the character flags again."))
            elif kind == "game":
                self.messages.put(("searching", "Game is running; looking for the character flags."))
            elif kind == "closed":
                self.locked = False
                self.messages.put(("closed", "Game closed."))
            elif kind == "error":
                self.messages.put(("error", "Live detection: " + msg.get("text", "error")))

    def stop(self):
        if self.proc and self.proc.poll() is None:
            self.proc.terminate()


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    if argv[:1] == ["--serve"]:
        return serve(parent_pid=int(argv[1]) if len(argv) > 1 else None)
    # Diagnostic: show what the game says right now.
    pid = find_game()
    if pid is None:
        print("The game is not running.")
        return 1
    proc = Process(pid)
    started = time.monotonic()
    print("Searching the game's memory (read-only)...")
    where = locate(proc)
    if not where:
        print(f"No character flags found after {time.monotonic() - started:.0f} s. "
              "They only exist while a chapter is loaded.")
        return 1
    print(f"Found after {time.monotonic() - started:.1f} s. Ctrl+C to stop.")
    last = None
    try:
        while proc.alive():
            flags = read_flags(proc, where)
            if flags is None or not still_there(proc, where):
                print("Flags moved (the game loaded something); searching again...")
                where = None
                while where is None and proc.alive():
                    where = locate(proc)
                continue
            if flags != last:
                active = [c for c, v in flags.items() if v == 1]
                print(f"[{time.strftime('%H:%M:%S')}] {flags}  ->  {' / '.join(active) or 'nobody'}", flush=True)
                last = flags
            time.sleep(0.2)
    except KeyboardInterrupt:
        pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
