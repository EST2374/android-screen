#!/usr/bin/env python3
"""A live view of an Android emulator or phone in a web page, made for the browser pane of the
Claude desktop app: you watch what Claude opens, taps and types while it tests your app, and
you can tap and type there yourself. Also an MCP server with tools to drive the device.

    python3 screen_view.py                     # serves http://localhost:7350
    python3 screen_view.py --emulator          # starts the first emulator (no window) if none runs
    python3 screen_view.py --emulator Pixel_8  # ... this one
    python3 screen_view.py --serial R3CX80FJNNJ
    python3 screen_view.py mcp                 # the MCP server (the plugin starts it)

While the view runs, input sent through it shows on the page: an agent's as green rings labelled
as an AI's ("Claude · AI", or "AI agent"), the user's as blue ones.

    python3 screen_view.py tap 540 1200                 # device pixels
    python3 screen_view.py tap --text "Send"            # the element showing this text
    python3 screen_view.py swipe 540 1800 540 600 300   # from, to, milliseconds
    python3 screen_view.py text "Hello"                 # ASCII, through `input text`
    python3 screen_view.py key BACK                     # BACK, HOME, ENTER, DEL, ... or a key code
    python3 screen_view.py note "Opening the chat"      # a caption over the screen; "" clears it
    python3 screen_view.py ui                           # the screen's elements
    python3 screen_view.py screenshot -o shot.png
    python3 screen_view.py logcat --package com.example.app --level W
    python3 screen_view.py emu sms --number 5551234 --text "Hi"

The server listens on 127.0.0.1 only: a phone's screen shows its owner's messages.

Python 3.10 standard library only; needs adb (found on the path or in the Android SDK), and
ffmpeg for the smooth picture.
"""

import argparse
import json
import os
import sys
import urllib.error
import urllib.request

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from android_screen import adb, device_tools, mcp, view  # noqa: E402


def serve(args):
    serial = adb.pick_serial(args.serial, args.emulator)
    shown = view.View(args.port, video=not args.screencap)
    state = shown.show(serial)
    d = state.device
    print(f"Showing {d.model} ({serial}, {d.width}x{d.height}) on {shown.url}", flush=True)
    try:
        shown.server.serve_forever()
    except KeyboardInterrupt:
        pass


def running_view(args):
    """The /state of the view on args.port, or None when none runs there."""
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{args.port}/state", timeout=3) as r:
            return json.loads(r.read())
    except (OSError, ValueError):
        return None


def send(args, request):
    """Input to the running view, so that it shows there."""
    data = json.dumps(dict(request, agent=args.agent)).encode()
    req = urllib.request.Request(f"http://127.0.0.1:{args.port}/input", data=data,
                                 headers={"Content-Type": "application/json"})
    try:
        urllib.request.urlopen(req, timeout=40).read()
    except urllib.error.HTTPError as e:
        sys.exit(json.loads(e.read() or b"{}").get("error", str(e)))
    except OSError as e:
        sys.exit(f"The screen view does not answer on port {args.port} ({e}); start it first")


def serial_for(args):
    """The device of the running view, else the one adb would pick."""
    state = running_view(args)
    return args.serial or (state or {}).get("serial") or adb.pick_serial()


def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0],
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--port", type=int, default=view.PORT)
    parser.add_argument("--serial", help="the device (default: a running emulator, or the only device)")
    parser.add_argument("--emulator", metavar="AVD", nargs="?", const="",
                        help="start this emulator (alone: the first one) without a window when none runs")
    parser.add_argument("--screencap", action="store_true", help="still pictures instead of the screen recording")
    parser.add_argument("--agent", default="AI agent",
                        help="who sends the input, as the page shows it (marked as an AI's)")
    commands = parser.add_subparsers(dest="command")
    commands.add_parser("mcp", help="run as an MCP server on stdin and stdout")
    tap = commands.add_parser("tap", help="tap at device pixels, or the element showing --text")
    tap.add_argument("x", type=float, nargs="?")
    tap.add_argument("y", type=float, nargs="?")
    tap.add_argument("--text", help="the element's text or description")
    swipe = commands.add_parser("swipe", help="swipe between two points in device pixels")
    for name in ("x", "y", "x2", "y2"):
        swipe.add_argument(name, type=float)
    swipe.add_argument("ms", type=int, nargs="?", default=300)
    commands.add_parser("text", help="type ASCII text").add_argument("text")
    commands.add_parser("key", help="press a key: BACK, HOME, ENTER, DEL, ... or a key code").add_argument("key")
    commands.add_parser("note", help="show a caption over the screen ('' clears it)").add_argument("text")
    commands.add_parser("ui", help="list the screen's elements")
    shot = commands.add_parser("screenshot", help="save the screen as a PNG")
    shot.add_argument("-o", "--output", default="screen.png")
    log = commands.add_parser("logcat", help="print the newest log lines")
    log.add_argument("--lines", type=int, default=200)
    log.add_argument("--package", default="")
    log.add_argument("--level", default="")
    log.add_argument("--contains", default="")
    emu = commands.add_parser("emu", help="an emulator action: " + ", ".join(device_tools.EMULATOR_ACTIONS))
    emu.add_argument("action", choices=list(device_tools.EMULATOR_ACTIONS))
    for name in ("number", "text", "finger", "longitude", "latitude", "level", "state", "name"):
        emu.add_argument("--" + name)
    args = parser.parse_args()

    try:
        if args.command is None:
            serve(args)
        elif args.command == "mcp":
            mcp.serve(args.port, video=not args.screencap)
        elif args.command == "tap":
            if args.text:
                serial = serial_for(args)
                element = device_tools.find(device_tools.dump_ui(serial), args.text)
                if element is None:
                    sys.exit(f"Nothing on the screen shows {args.text!r}")
                x, y = element.center
            elif args.x is not None and args.y is not None:
                x, y = args.x, args.y
            else:
                sys.exit("Give x and y, or --text")
            send(args, {"kind": "tap", "x": x, "y": y})
        elif args.command == "swipe":
            send(args, {"kind": "swipe", "x": args.x, "y": args.y, "x2": args.x2, "y2": args.y2, "ms": args.ms})
        elif args.command in ("text", "key", "note"):
            field = "key" if args.command == "key" else "text"
            send(args, {"kind": args.command, field: getattr(args, field)})
        elif args.command == "ui":
            serial = serial_for(args)
            print(device_tools.describe_ui(serial, device_tools.dump_ui(serial)))
        elif args.command == "screenshot":
            data = adb.run(serial_for(args), "exec-out", "screencap", "-p", timeout=20).stdout
            with open(args.output, "wb") as f:
                f.write(data)
            print(args.output)
        elif args.command == "logcat":
            print(device_tools.logcat(serial_for(args), args.lines, args.package, args.level, args.contains))
        elif args.command == "emu":
            values = {k: getattr(args, k) for k in ("number", "text", "finger", "longitude", "latitude",
                                                    "level", "state", "name")}
            print(device_tools.emulator_action(serial_for(args), args.action, **values))
    except adb.AdbError as e:
        sys.exit(str(e))


if __name__ == "__main__":
    main()
