"""
android-screen as an MCP server (JSON-RPC over stdin and stdout): tools to see and drive an
Android device, with the live view served in the same process. Input from the tools shows on
the page as rings labelled "Claude".
"""

import base64
import json
import sys
import traceback
import urllib.error
import urllib.request

from . import VERSION, adb, device_tools, view

INSTRUCTIONS = """\
android-screen shows an Android emulator or phone live in a web page and lets you drive it.
Start with open_screen; it returns the page's address. In the Claude desktop app, open that
address in the browser pane (preview_start with the url) so the user watches you test; elsewhere
tell the user to open it in a browser. Before each step, say what you are doing with note.
Prefer get_ui and tap by text or ref over coordinates; take a screenshot to check a result.
Use an emulator unless the user asks for their phone: its screen shows their messages.
Everything you do here is shown to the user as an AI agent's input, and fake SMS are marked as
from an AI agent. On a real phone, what you type goes out under the owner's name: never send a
message, call, post, buy or delete there without the user's yes in the chat."""


def schema(properties=None, required=()):
    return {"type": "object", "properties": properties or {}, "required": list(required)}


TARGET = {
    "x": {"type": "number", "description": "Device pixels from the left"},
    "y": {"type": "number", "description": "Device pixels from the top"},
    "ref": {"type": "integer", "description": "An element's number from the last get_ui"},
    "text": {"type": "string", "description": "Text or description of the element (as get_ui shows it)"},
}

TOOLS = [
    ("open_screen", "Shows the device live in a web page and returns its address. Picks a running "
     "emulator, or the only device; starts an emulator without a window when asked.",
     schema({"serial": {"type": "string", "description": "A device from list_devices"},
             "emulator": {"type": "string", "description": "Start this emulator (an AVD name; "
                          "'first' for the first one) when none runs"}})),
    ("list_devices", "Devices adb knows and the emulators that could be started.", schema()),
    ("screenshot", "The screen as an image. Positions for the other tools are in device pixels; "
     "the reply says how the image is scaled.", schema()),
    ("get_ui", "The screen's elements (text, id, position, state), numbered, and the app in front.",
     schema()),
    ("tap", "Taps an element (by text or ref) or a position.", schema(TARGET)),
    ("long_press", "Presses and holds an element or a position.",
     schema({**TARGET, "ms": {"type": "integer", "description": "How long, default 800"}})),
    ("swipe", "Swipes between two positions, or in a direction across the middle of the screen. "
     "Direction is the finger's: up scrolls a list further down.",
     schema({"x1": {"type": "number"}, "y1": {"type": "number"}, "x2": {"type": "number"},
             "y2": {"type": "number"},
             "direction": {"type": "string", "enum": ["up", "down", "left", "right"]},
             "ms": {"type": "integer", "description": "Duration, default 300"}})),
    ("type_text", "Types text into the focused field (ASCII; tap the field first).",
     schema({"text": {"type": "string"},
             "clear": {"type": "boolean", "description": "Delete what the field holds first"},
             "submit": {"type": "boolean", "description": "Press Enter afterwards"}}, ["text"])),
    ("press_key", "Presses a key: BACK, HOME, APP_SWITCH, ENTER, DEL, TAB, DPAD_*, VOLUME_*, POWER, "
     "WAKEUP, MENU, ... or a key code.", schema({"key": {"type": "string"}}, ["key"])),
    ("note", "Shows a caption over the screen in the user's view, saying what you are doing; "
     "an empty text hides it.", schema({"text": {"type": "string"}}, ["text"])),
    ("install_apk", "Installs or updates an APK, keeping the app's data.",
     schema({"path": {"type": "string", "description": "The APK on this computer"}}, ["path"])),
    ("launch_app", "Starts an app by package name, or package/activity.",
     schema({"app": {"type": "string"}}, ["app"])),
    ("stop_app", "Force-stops an app.", schema({"package": {"type": "string"}}, ["package"])),
    ("list_apps", "Installed apps beyond the system's.",
     schema({"contains": {"type": "string", "description": "Only packages containing this"}})),
    ("logcat", "The newest log lines.",
     schema({"lines": {"type": "integer", "description": "How many, default 200"},
             "package": {"type": "string", "description": "Only this running app's process"},
             "level": {"type": "string", "description": "Lowest level: V, D, I, W, E or F"},
             "contains": {"type": "string", "description": "Only lines containing this"}})),
    ("emulator_action", "Emulator only: " + "; ".join(
        f"{name} ({info[1]})" for name, info in device_tools.EMULATOR_ACTIONS.items()) + ".",
     schema({"action": {"type": "string", "enum": list(device_tools.EMULATOR_ACTIONS)},
             "number": {"type": "string"}, "text": {"type": "string"},
             "finger": {"type": "integer"}, "longitude": {"type": "number"},
             "latitude": {"type": "number"}, "level": {"type": "integer"},
             "state": {"type": "string", "enum": ["on", "off"]}, "name": {"type": "string"}},
            ["action"])),
]


class ToolError(Exception):
    pass


class Session:
    """The device the tools act on, and the view that shows it (here, or in another process)."""

    def __init__(self, port=view.PORT, video=True):
        self.agent = view.DEFAULT_AGENT
        self.port = port
        self.video = video
        self.view = None
        self.remote = None
        self.serial = None
        self.elements = []

    # --- the device and the view

    def use(self, serial):
        if self.view is None and self.remote is None:
            self.start_view(serial)
        if self.remote and self.serial not in (None, serial):
            raise ToolError(f"Another android-screen view ({self.remote}) shows {self.serial}; "
                            "close it to show another device")
        self.serial = serial
        if self.view:
            self.view.show(serial)

    def start_view(self, serial):
        """Serves the page here, or uses a view another process already serves for this device."""
        ports = [self.port] + [self.port + n for n in range(1, 10)] if self.port else [0]
        for port in ports:
            # Asked first, not only when binding fails: a port can be bindable while another
            # view listens there (SO_REUSEADDR on Windows).
            other = self.probe(port) if port else None
            if other is not None:
                if other.get("serial") == serial:
                    self.remote = f"http://localhost:{port}"
                    return
                continue
            try:
                self.view = view.View(port, self.video)
                return
            except OSError:
                continue
        raise ToolError(f"No free port for the view between {ports[0]} and {ports[-1]}")

    @staticmethod
    def probe(port):
        try:
            with urllib.request.urlopen(f"http://127.0.0.1:{port}/state", timeout=2) as r:
                return json.loads(r.read())
        except (OSError, ValueError):
            return None

    def device(self):
        if self.serial is None:
            self.use(adb.pick_serial())
        return self.serial

    @property
    def url(self):
        return self.remote or self.view.url

    def send(self, request):
        """Input through the view, so that it shows as a ring; returns once the device did it."""
        self.device()
        request = dict(request, wait=True, who="agent", agent=self.agent)
        if self.view:
            try:
                self.view.state.handle(request)
            except ValueError as e:
                raise ToolError(str(e)) from None
            return
        data = json.dumps(request).encode()
        req = urllib.request.Request(self.remote + "/input", data=data, headers={"Content-Type": "application/json"})
        try:
            urllib.request.urlopen(req, timeout=40).read()
        except urllib.error.HTTPError as e:
            raise ToolError(json.loads(e.read() or b"{}").get("error", str(e))) from None

    def size(self):
        self.device()
        if self.view:
            d = self.view.state.device
            return d.width, d.height
        state = self.probe(int(self.remote.rsplit(":", 1)[1]))
        return state["width"], state["height"]

    def target(self, args, fresh=True):
        """The position a tool means: x and y, an element by ref, or an element by text."""
        if args.get("x") is not None and args.get("y") is not None:
            return round(args["x"]), round(args["y"]), f"({round(args['x'])},{round(args['y'])})"
        if args.get("ref") is not None:
            matches = [e for e in self.elements if e.ref == args["ref"]]
            if not matches:
                raise ToolError("No such ref; call get_ui first (refs change with the screen)")
            e = matches[0]
            return (*e.center, f"[{e.ref}] {e.label!r}")
        if args.get("text"):
            elements = device_tools.dump_ui(self.device()) if fresh else self.elements
            e = device_tools.find(elements, args["text"])
            if e is None:
                raise ToolError(f"Nothing on the screen shows {args['text']!r}; get_ui lists what is there")
            return (*e.center, repr(e.label or e.id))
        raise ToolError("Give x and y, a ref, or a text")

    # --- the tools

    def open_screen(self, serial=None, emulator=None):
        chosen = adb.pick_serial(serial, None if emulator is None else ("" if emulator in ("", "first") else emulator))
        self.use(chosen)
        w, h = self.size()
        model = (self.view.state.device.model if self.view
                 else (self.probe(int(self.remote.rsplit(":", 1)[1])) or {}).get("model", chosen))
        return (f"Showing {model} ({chosen}, {w}x{h} pixels) at {self.url}\n"
                "In the Claude desktop app, open it with preview_start and this url; elsewhere "
                "ask the user to open it in a browser. They can tap and type there too.")

    def list_devices(self):
        lines = [f"{s}  {state}  {desc}" for s, state, desc in adb.devices()] or ["(no device attached)"]
        avds = adb.avds()
        lines.append("Emulators that can be started: " + (", ".join(avds) if avds else "none found"))
        return "\n".join(lines)

    def screenshot(self):
        data, mime, scale = device_tools.screenshot(self.device())
        w, h = self.size()
        note = f"Device {w}x{h} pixels" + (f"; image scaled by {scale:.3f}: divide image positions "
                                           f"by {scale:.3f} for device pixels" if scale != 1 else "")
        return [{"type": "image", "data": base64.b64encode(data).decode(), "mimeType": mime},
                {"type": "text", "text": note}]

    def get_ui(self):
        self.elements = device_tools.dump_ui(self.device())
        return device_tools.describe_ui(self.serial, self.elements)

    def tap(self, **args):
        x, y, what = self.target(args)
        self.send({"kind": "tap", "x": x, "y": y})
        return f"Tapped {what} at ({x},{y})"

    def long_press(self, ms=800, **args):
        x, y, what = self.target(args)
        self.send({"kind": "swipe", "x": x, "y": y, "x2": x, "y2": y, "ms": int(ms)})
        return f"Pressed {what} at ({x},{y}) for {int(ms)} ms"

    def swipe(self, x1=None, y1=None, x2=None, y2=None, direction=None, ms=300):
        if direction:
            w, h = self.size()
            cx, cy = w // 2, h // 2
            dx, dy = {"up": (0, -1), "down": (0, 1), "left": (-1, 0), "right": (1, 0)}[direction]
            x1, y1 = cx - dx * w * 0.3, cy - dy * h * 0.25
            x2, y2 = cx + dx * w * 0.3, cy + dy * h * 0.25
        if None in (x1, y1, x2, y2):
            raise ToolError("Give x1, y1, x2 and y2, or a direction")
        self.send({"kind": "swipe", "x": x1, "y": y1, "x2": x2, "y2": y2, "ms": int(ms)})
        return f"Swiped from ({round(x1)},{round(y1)}) to ({round(x2)},{round(y2)})"

    def type_text(self, text, clear=False, submit=False):
        if clear:
            self.device()
            # To the end, then more deletions than any field here holds.
            adb.shell(self.serial, "input", "keyevent", "123", *(["67"] * 120))
        self.send({"kind": "text", "text": text})
        if submit:
            self.send({"kind": "key", "key": "ENTER"})
        done = f"Typed {text!r}" + (" and pressed Enter" if submit else "")
        if not adb.is_emulator(self.serial):
            done += (". This is a real phone: text sent from here goes out under its owner's name; "
                     "do not send it without the user's yes in the chat")
        return done

    def press_key(self, key):
        self.send({"kind": "key", "key": key})
        return f"Pressed {key}"

    def note(self, text):
        self.send({"kind": "note", "text": text})
        return "Caption shown" if text else "Caption hidden"

    def install_apk(self, path):
        return device_tools.install(self.device(), path)

    def launch_app(self, app):
        return device_tools.launch(self.device(), app)

    def stop_app(self, package):
        return device_tools.stop(self.device(), package)

    def list_apps(self, contains=""):
        return "\n".join(device_tools.apps(self.device(), contains)) or "(none)"

    def logcat(self, lines=200, package="", level="", contains=""):
        return device_tools.logcat(self.device(), lines, package, level, contains)

    def emulator_action(self, action, **values):
        return device_tools.emulator_action(self.device(), action, **values)

    def call(self, name, args):
        if name not in {t[0] for t in TOOLS}:
            raise ToolError(f"Unknown tool {name}")
        result = getattr(self, name)(**args)
        return result if isinstance(result, list) else [{"type": "text", "text": str(result)}]


def agent_name(client):
    """The name the page shows for this client's input: Claude for Claude's apps."""
    name = str(client.get("title") or client.get("name") or "")
    return "Claude" if "claude" in name.lower() else view.DEFAULT_AGENT


def serve(port=view.PORT, video=True, stdin=None, stdout=None):
    """Answers MCP requests, one JSON message per line, until stdin ends."""
    stdin = stdin or sys.stdin.buffer
    stdout = stdout or sys.stdout.buffer
    session = Session(port, video)

    def reply(message):
        stdout.write(json.dumps(message, ensure_ascii=False).encode() + b"\n")
        stdout.flush()

    for line in stdin:
        if not line.strip():
            continue
        try:
            message = json.loads(line)
        except ValueError:
            reply({"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": "Parse error"}})
            continue
        method, ident, params = message.get("method"), message.get("id"), message.get("params") or {}
        if ident is None:
            continue  # a notification: initialized, cancelled, ...
        if method == "initialize":
            session.agent = agent_name(params.get("clientInfo") or {})
            result = {"protocolVersion": params.get("protocolVersion", "2025-06-18"),
                      "capabilities": {"tools": {}},
                      "serverInfo": {"name": "android-screen", "version": VERSION},
                      "instructions": INSTRUCTIONS}
        elif method == "ping":
            result = {}
        elif method == "tools/list":
            result = {"tools": [{"name": n, "description": d, "inputSchema": s} for n, d, s in TOOLS]}
        elif method == "tools/call":
            try:
                content = session.call(params.get("name"), params.get("arguments") or {})
                result = {"content": content}
            except (ToolError, adb.AdbError) as e:
                result = {"content": [{"type": "text", "text": str(e)}], "isError": True}
            except Exception as e:  # a bug here must not end the server
                traceback.print_exc(file=sys.stderr)
                result = {"content": [{"type": "text", "text": f"{type(e).__name__}: {e}"}], "isError": True}
        else:
            reply({"jsonrpc": "2.0", "id": ident, "error": {"code": -32601, "message": f"Unknown method {method}"}})
            continue
        reply({"jsonrpc": "2.0", "id": ident, "result": result})
