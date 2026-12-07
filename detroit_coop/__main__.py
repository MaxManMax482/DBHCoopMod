"""Command line: python -m detroit_coop <app|run|list|saves|live|selftest|unhide>
(packaged: relay-coop-cli <the same>)"""
import argparse
import sys


def cmd_run(args):
    from . import config, router
    try:
        cfg = config.load(args.config)
    except config.ConfigError as e:
        if args.ipc:
            import json
            print(json.dumps({"ev": "log", "text": f"Config problem: {e}"}), flush=True)
            print(json.dumps({"ev": "stopped"}), flush=True)
        else:
            print(f"Config problem: {e}")
        return 2
    router.main(cfg, hide=not args.no_hide, app=args.ipc)
    return 0


def cmd_app(args):
    from . import app
    return app.main()


def cmd_list(args):
    from . import hidhide
    from .pads import PadManager
    import time
    mgr = PadManager()
    end = time.monotonic() + 1.5
    while time.monotonic() < end:        # give SDL a moment to find everything
        mgr.update()
        time.sleep(0.05)
    print("Controllers this tool can read:")
    for pad in mgr.pads.values():
        print(f"  - {pad.describe()}" + (f"  serial {pad.serial}" if pad.serial else ""))
    if not mgr.pads:
        print("  (none - connect or switch on a controller)")
    mgr.close()
    if hidhide.cli_path():
        snap = hidhide.snapshot()
        print(f"\nHidHide: hiding is {'ON' if snap['cloak'] else 'off'}, "
              f"{len(snap['hidden'])} hidden device(s), {len(snap['apps'])} allowed app(s)")
        for dev in hidhide.gaming_devices():
            mark = "hidden" if dev["instance"] in snap["hidden"] else "visible"
            print(f"  - {dev['name']}  {dev['vid']:04x}:{dev['pid']:04x}  [{mark}]\n      {dev['instance']}")
    else:
        print("\nHidHide is not installed.")
    return 0


def cmd_saves(args):
    from . import detect
    detect.print_table()
    return 0


def cmd_live(args):
    from . import live
    return live.main(["--serve", args.serve] if args.serve else [])


def cmd_selftest(args):
    from . import selftest
    return selftest.main()


def cmd_unhide(args):
    from . import hidhide
    if hidhide.restore():
        print("HidHide settings restored.")
    else:
        print("Nothing to restore: this tool has no leftover HidHide changes.")
    return 0


def main(argv=None):
    frozen = getattr(sys, "frozen", False)
    parser = argparse.ArgumentParser(prog="relay-coop-cli" if frozen else "detroit_coop", description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    run = sub.add_parser("run", help="start the co-op router (start this before the game)")
    run.add_argument("--config", help="path to config.json")
    run.add_argument("--no-hide", action="store_true", help="do not hide the real controllers")
    run.add_argument("--ipc", action="store_true", help="talk to the app window instead of printing text")
    run.set_defaults(func=cmd_run)
    sub.add_parser("app", help="open the app window (settings, start/stop, overlays)").set_defaults(func=cmd_app)
    sub.add_parser("list", help="show controllers and HidHide state").set_defaults(func=cmd_list)
    sub.add_parser("saves", help="show who was playing at each checkpoint on disk").set_defaults(func=cmd_saves)
    live = sub.add_parser("live", help="show the active character as the running game reports it")
    live.add_argument("--serve", metavar="PID", help=argparse.SUPPRESS)      # how the engine runs its game reader
    live.set_defaults(func=cmd_live)
    sub.add_parser("selftest", help="test the virtual controllers without the game").set_defaults(func=cmd_selftest)
    sub.add_parser("unhide", help="restore HidHide after a crash").set_defaults(func=cmd_unhide)
    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
