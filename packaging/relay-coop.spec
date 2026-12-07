# PyInstaller recipe: one folder with two programs that share their files.
#   Relay Co-op.exe      the app window (no console)
#   relay-coop-cli.exe   the engine and the command-line helpers (run, list, unhide, selftest ...)
import os
from PyInstaller.utils.hooks import collect_all

root = os.path.dirname(SPECPATH)
datas, binaries, hidden = [], [], []
for package in ("vgamepad", "sdl2dll"):          # they carry the ViGEm client and SDL2 as plain files
    d, b, h = collect_all(package)
    datas += d
    binaries += b
    hidden += h
icon = os.path.join(SPECPATH, "icon.ico")
unused = ["tkinter", "unittest", "pydoc", "PySide6.QtNetwork", "PySide6.QtQml", "PySide6.QtQuick"]


def analysis(script):
    return Analysis([os.path.join(SPECPATH, script)], pathex=[root], datas=datas, binaries=binaries,
                    hiddenimports=hidden + ["detroit_coop.live"], excludes=unused, noarchive=False)


app, cli = analysis("run_app.py"), analysis("run_cli.py")
app_exe = EXE(PYZ(app.pure), app.scripts, [], exclude_binaries=True, name="Relay Co-op",
              console=False, icon=icon, upx=False)
cli_exe = EXE(PYZ(cli.pure), cli.scripts, [], exclude_binaries=True, name="relay-coop-cli",
              console=True, icon=icon, upx=False)
COLLECT(app_exe, app.binaries, app.datas, cli_exe, cli.binaries, cli.datas, name="Relay Co-op", upx=False)
