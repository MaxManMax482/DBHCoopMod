"""Where the tool keeps its files, and how it starts itself.

Run from source, everything lives in the project folder. As a packaged app it lives in
the folder the program file is in, so the settings, the log and the `portraits` folder
sit next to it. If that folder cannot be written to (under Program Files, say), they go
to the user's own application-data folder instead.
"""
import os
import sys

APP_NAME = "Relay Co-op"
CLI_NAME = "relay-coop-cli.exe"       # the packaged command-line program; it is also the engine
FROZEN = bool(getattr(sys, "frozen", False))


def _writable(folder):
    probe = os.path.join(folder, ".write-test")
    try:
        with open(probe, "w"):
            pass
        os.remove(probe)
        return True
    except OSError:
        return False


def _home():
    if not FROZEN:
        return os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    folder = os.path.dirname(os.path.abspath(sys.executable))
    if _writable(folder):
        return folder
    fallback = os.path.join(os.environ.get("LOCALAPPDATA") or os.path.expanduser("~"), APP_NAME)
    os.makedirs(fallback, exist_ok=True)
    return fallback


HOME = _home()


def file(name):
    """Full path of one of the tool's own files (config.json, coop.log, ...)."""
    return os.path.join(HOME, name)


def command_line():
    """The start of a command that runs this tool's command line: add 'run', 'live' ...
    The app window uses it to start the engine, the engine to start its game reader."""
    if FROZEN:
        cli = os.path.join(os.path.dirname(os.path.abspath(sys.executable)), CLI_NAME)
        return [cli if os.path.exists(cli) else sys.executable]
    python = os.path.join(os.path.dirname(sys.executable), "python.exe")     # pythonw has no output
    return [python if os.path.exists(python) else sys.executable, "-u", "-m", "detroit_coop"]
