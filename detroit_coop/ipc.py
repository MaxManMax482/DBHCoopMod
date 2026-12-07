"""The line between the engine (controllers, game) and the app window (settings, overlays).

They are two processes so that drawing the window can never delay a controller. The engine
writes one JSON object per line to its standard output and reads commands the same way
from its standard input. When nobody is listening (plain `run`), the channel does nothing.
"""
import json
import queue
import sys
import threading


class Channel:
    def __init__(self):
        self.enabled = False
        self.commands = queue.Queue()
        self._lock = threading.Lock()
        self._out = None

    def start(self, stdin=None, stdout=None):
        """Switch to app mode: events go out as JSON lines, commands come in on stdin."""
        self.enabled = True
        self._out = stdout or sys.stdout
        try:
            self._out.reconfigure(encoding="utf-8")
        except (AttributeError, ValueError):
            pass
        threading.Thread(target=self._read, args=(stdin or sys.stdin,), daemon=True).start()

    def _read(self, stream):
        try:
            for line in stream:
                line = line.strip()
                if not line:
                    continue
                try:
                    self.commands.put(json.loads(line))
                except ValueError:
                    pass
        except (OSError, ValueError):
            pass
        self.commands.put({"cmd": "quit"})       # the app went away: stop cleanly

    def emit(self, ev, **data):
        if not self.enabled:
            return
        data["ev"] = ev
        with self._lock:
            try:
                self._out.write(json.dumps(data) + "\n")
                self._out.flush()
            except (OSError, ValueError):
                self.commands.put({"cmd": "quit"})

    def poll(self):
        """All commands received since the last call."""
        found = []
        while True:
            try:
                found.append(self.commands.get_nowait())
            except queue.Empty:
                return found
