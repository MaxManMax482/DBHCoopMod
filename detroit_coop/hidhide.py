"""Hides the real controllers from the game with HidHide, and puts everything back afterwards.

Only talks to HidHide through its own command-line tool. Before changing anything it
writes the previous settings to a file, so `unhide` can restore them even after a crash.
"""
import json
import os
import re
import shutil
import subprocess
import sys

from . import paths

_REGISTRY_KEY = r"SOFTWARE\Nefarius Software Solutions e.U.\HidHide"   # written by HidHide's installer
BACKUP = paths.file(".hidhide_restore.json")
TIMEOUT = 15.0                # seconds HidHide's tool gets to answer one question
_VID = re.compile(r"VID(?:_|&(?:00)?0[12])([0-9A-F]{4})", re.I)
_PID = re.compile(r"PID[_&]([0-9A-F]{4})", re.I)


class Problem(RuntimeError):
    """HidHide could not be asked, or said no."""


def _install_folders():
    """Where HidHide may be: first where its installer says it put it, then the usual places."""
    try:
        import winreg
        for view in (winreg.KEY_WOW64_64KEY, winreg.KEY_WOW64_32KEY):
            try:
                with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, _REGISTRY_KEY, 0, winreg.KEY_READ | view) as key:
                    yield winreg.QueryValueEx(key, "Path")[0]
            except OSError:
                pass
    except ImportError:
        pass
    for var in ("ProgramW6432", "ProgramFiles", "ProgramFiles(x86)"):
        base = os.environ.get(var)
        for vendor in ("Nefarius Software Solutions", "Nefarius Software Solutions e.U", "Nefarius Software Solutions e.U."):
            if base:
                yield os.path.join(base, vendor, "HidHide")


def cli_path():
    for folder in _install_folders():
        for sub in ("x64", "", "arm64", "x86"):
            exe = os.path.join(str(folder), sub, "HidHideCLI.exe")
            if os.path.isfile(exe):
                return exe
    return shutil.which("HidHideCLI.exe")


def _run(*args):
    exe = cli_path()
    if not exe:
        raise Problem("HidHide is not installed (HidHideCLI.exe not found)")
    # Its standard input must be closed off. HidHide's tool reads commands from standard
    # input whenever that is not a keyboard, and under the app window ours is the pipe the
    # window sends its commands through: the tool would wait on it forever (and take the
    # window's commands away from us). The time limit is there so that nothing HidHide
    # does can ever freeze the controllers again.
    try:
        done = subprocess.run([exe, *args], stdin=subprocess.DEVNULL, capture_output=True, text=True,
                              errors="replace", timeout=TIMEOUT,
                              creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except subprocess.TimeoutExpired:
        raise Problem(f"HidHide did not answer within {TIMEOUT:.0f} seconds") from None
    if done.returncode and "Error code" in (done.stderr or ""):
        if "0x0005" in done.stderr:       # only one program can talk to HidHide at a time
            raise Problem("HidHide is in use by another program (close HidHide's own configuration window)")
        raise Problem("HidHide reported: " + done.stderr.strip().splitlines()[-1][:200])
    return done.stdout


def _quoted(output, flag):
    return re.findall(re.escape(flag) + r'\s+"([^"]+)"', output)


def snapshot():
    """Current HidHide settings: cloak on/off, hidden devices, allowed applications."""
    return {
        "cloak": "--cloak-on" in _run("--cloak-state"),
        "hidden": _quoted(_run("--dev-list"), "--dev-hide"),
        "apps": _quoted(_run("--app-list"), "--app-reg"),
    }


def gaming_devices():
    """Present gaming devices as dicts with 'name', 'instance', 'base', 'vid', 'pid'."""
    try:
        data = json.loads(_run("--dev-gaming") or "[]")
    except json.JSONDecodeError:
        return []
    found = []

    def walk(node, name=""):
        if isinstance(node, list):
            for item in node:
                walk(item, name)
        elif isinstance(node, dict):
            name = node.get("friendlyName") or name
            instance = node.get("deviceInstancePath")
            if instance and node.get("present", True):
                base = node.get("baseContainerDeviceInstancePath") or ""
                ids = instance + " " + base
                vid, pid = _VID.search(ids), _PID.search(ids)
                found.append({
                    "name": name or node.get("product") or "device",
                    "instance": instance, "base": base,
                    "vid": int(vid.group(1), 16) if vid else 0,
                    "pid": int(pid.group(1), 16) if pid else 0,
                })
            for value in node.values():
                if isinstance(value, (list, dict)):
                    walk(value, name)

    walk(data)
    return found


def paths_for(pads, devices, loose=True):
    """HidHide device paths to hide for the given physical pads. Returns (paths, unmatched pads).

    loose: an Xbox pad whose exact model isn't listed matches any Microsoft controller.
    Only safe before the virtual pads exist, because a virtual Xbox pad is one too.
    """
    paths, unmatched = [], []
    for pad in pads:
        hits = [d for d in devices if pad.vid and (d["vid"], d["pid"]) == (pad.vid, pad.pid)]
        if not hits and loose and pad.kind == "xbox":
            hits = [d for d in devices if d["vid"] == 0x045E]
        if not hits:
            unmatched.append(pad)
        for d in hits:
            for p in (d["instance"], d["base"]):
                if p and p not in paths:
                    paths.append(p)
    return paths, unmatched


def python_executables():
    """A venv's python.exe only launches the real interpreter, so both need to be allowed."""
    exes = {os.path.abspath(sys.executable)}
    base = getattr(sys, "_base_executable", None)
    if base:
        exes.add(os.path.abspath(base))
    return sorted(exes)


def hide(paths, extra_apps=()):
    """Hide the given devices from every program except this one. Returns what was changed."""
    before = snapshot()
    if not os.path.exists(BACKUP):           # keep the oldest backup if a previous run crashed
        with open(BACKUP, "w", encoding="utf-8") as fh:
            json.dump(before, fh, indent=2)
    args = []
    for app in list(python_executables()) + list(extra_apps):
        if app not in before["apps"]:
            args += ["--app-reg", app]
    added = [p for p in paths if p not in before["hidden"]]
    for path in added:
        args += ["--dev-hide", path]
    args.append("--cloak-on")
    _run(*args)
    after = snapshot()
    missing = [p for p in paths if p not in after["hidden"]]
    return {"ok": after["cloak"] and not missing, "missing": missing,
            "added": [p for p in added if p not in missing]}


def restore():
    """Put HidHide back to how it was before `hide`. Returns True if there was something to restore."""
    if not os.path.exists(BACKUP):
        return False
    with open(BACKUP, encoding="utf-8") as fh:
        before = json.load(fh)
    now = snapshot()
    args = []
    for path in now["hidden"]:
        if path not in before["hidden"]:
            args += ["--dev-unhide", path]
    for app in now["apps"]:
        if app not in before["apps"]:
            args += ["--app-unreg", app]
    args.append("--cloak-on" if before["cloak"] else "--cloak-off")
    _run(*args)
    os.remove(BACKUP)
    return True
