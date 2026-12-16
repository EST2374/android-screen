#!/usr/bin/env python3
"""A live view of an Android emulator or phone in a web page, made for the browser pane of the
Claude desktop app: you watch what Claude opens, taps and types while it tests your app, and
you can tap and type there yourself.

    python3 screen_view.py                     # serves http://localhost:7350
    python3 screen_view.py --emulator          # starts the first emulator (no window) if none runs
    python3 screen_view.py --emulator Pixel_8  # ... this one
    python3 screen_view.py --serial R3CX80FJNNJ

An emulator started with `-no-window` has no window of its own: the page is its screen.

The picture is the device's own screen recording (`screenrecord`, H.264) turned into a JPEG
stream by ffmpeg, so it moves smoothly; without ffmpeg, or where screenrecord fails (a phone
showing something secure), it falls back to `screencap` a few times a second. Nothing is
recorded while no page watches.

Input sent through the running server shows on the page: Claude's taps as green rings labelled
"Claude", yours as blue ones.

    python3 screen_view.py tap 540 1200                 # device pixels
    python3 screen_view.py swipe 540 1800 540 600 300   # from, to, milliseconds
    python3 screen_view.py text "Hello"                 # ASCII, through `input text`
    python3 screen_view.py key BACK                     # BACK, HOME, ENTER, DEL, ... or a key code
    python3 screen_view.py note "Opening the chat"      # a caption over the screen; "" clears it

adb commands run directly still show on the screen, just without a ring. The server listens on
127.0.0.1 only: a phone's screen shows its owner's messages and contacts.

Python standard library only; needs `adb` on the path, and ffmpeg for the smooth picture.
"""

import argparse
import json
import os
import shutil
import subprocess
import sys
import threading
import time
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

PORT = 7350
# How long the picture keeps coming after the last page stopped watching.
IDLE_SECONDS = 10
# Video frames closer together than this are motion and shown; a lone frame is not (see Screen).
MOTION_GAP = 0.25
# A still picture this long after the last video frame, and once more later for slow redraws.
SETTLE_SECONDS = (0.12, 1.0)
# With the video quiet, a still picture this often: a change the recording never sent shows too.
HEARTBEAT_SECONDS = 3.0
# How long a ring stays on the page.
EVENT_SECONDS = 2.0
# Keys a page or the command line may name, as Android's key codes.
KEYS = {
    "BACK": 4, "HOME": 3, "APP_SWITCH": 187, "POWER": 26, "WAKEUP": 224, "ENTER": 66, "DEL": 67,
    "FORWARD_DEL": 112, "TAB": 61, "ESCAPE": 111, "DPAD_UP": 19, "DPAD_DOWN": 20, "DPAD_LEFT": 21,
    "DPAD_RIGHT": 22, "MOVE_HOME": 122, "MOVE_END": 123, "VOLUME_UP": 24, "VOLUME_DOWN": 25,
}


def emulator_program():
    """The SDK's emulator: from ANDROID_HOME, where Android Studio puts the SDK, or the path."""
    sdks = [os.environ.get("ANDROID_HOME"), os.environ.get("ANDROID_SDK_ROOT"),
            os.path.expanduser("~/Android/Sdk"),                      # Linux
            os.path.expanduser("~/Library/Android/sdk"),              # macOS
            os.path.join(os.environ.get("LOCALAPPDATA", ""), "Android", "Sdk")]  # Windows
    for sdk in filter(None, sdks):
        for name in ("emulator", "emulator.exe"):
            program = os.path.join(sdk, "emulator", name)
            if os.path.isfile(program):
                return program
    found = shutil.which("emulator")
    if found:
        return found
    sys.exit("No Android emulator found: set ANDROID_HOME to the Android SDK")


def adb(serial, *args, timeout=30):
    return subprocess.run(["adb", "-s", serial, *args], capture_output=True, timeout=timeout)


def shell_quote(text):
    return "'" + text.replace("'", "'\\''") + "'"


class Device:
    """The device: its size, and input that is replayed in order, one adb call after the other."""

    def __init__(self, serial):
        self.serial = serial
        self.model = adb(serial, "shell", "getprop", "ro.product.model").stdout.decode().strip() or serial
        self.width, self.height = self.size()
        self.queue = []
        self.wake = threading.Condition()
        threading.Thread(target=self.run_input, daemon=True).start()

    def size(self):
        out = adb(self.serial, "shell", "wm", "size").stdout.decode()
        # "Physical size: 1080x2400", and "Override size: ..." when one is set: the last counts.
        sizes = [line.split(":")[1].strip() for line in out.splitlines() if "size:" in line]
        w, h = sizes[-1].split("x")
        return int(w), int(h)

    def submit(self, args):
        with self.wake:
            self.queue.append(args)
            self.wake.notify()

    def run_input(self):
        while True:
            with self.wake:
                while not self.queue:
                    self.wake.wait()
                args = self.queue.pop(0)
            try:
                adb(self.serial, "shell", *args)
            except subprocess.TimeoutExpired:
                pass


class Screen:
    """
    The latest picture of the screen, and the programs that make it while someone watches.

    Two sources: the device's screen recording, decoded by ffmpeg, which is smooth but not always
    current (an emulator's recording sends a lone, outdated frame for a single change such as a
    tap), and `screencap`, which is always current but takes a few hundred milliseconds. So video
    frames are shown only while they come in quick succession (something moves); every pause in
    the video is followed by a still picture, which shows the screen as it really is.
    """

    def __init__(self, device, video):
        self.device = device
        self.video = video and shutil.which("ffmpeg") is not None
        self.mode = "video" if self.video else "screencap"
        self.frame = None
        self.frame_type = "image/jpeg"
        self.number = 0
        self.changed = threading.Condition()
        self.watched_until = 0.0
        self.times = []
        self.video_at = 0.0
        self.captured_at = 0.0
        self.settled = len(SETTLE_SECONDS)
        threading.Thread(target=self.run, daemon=True).start()

    def watch(self):
        self.watched_until = time.time() + IDLE_SECONDS

    def watched(self):
        return time.time() < self.watched_until

    def publish(self, data, kind):
        with self.changed:
            self.frame, self.frame_type = data, kind
            self.number += 1
            now = time.time()
            self.times = [t for t in self.times if now - t < 2] + [now]
            self.changed.notify_all()

    def fps(self):
        now = time.time()
        return round(len([t for t in self.times if now - t < 2]) / 2, 1)

    def run(self):
        threading.Thread(target=self.settle, daemon=True).start()
        while True:
            if not self.watched():
                time.sleep(0.2)
                continue
            if self.video and self.record():
                continue
            # The fallback, also between two recordings that failed.
            self.mode = "screencap"
            self.capture()
            time.sleep(0.15)

    def capture(self):
        """One still picture of the whole screen."""
        self.captured_at = time.time()
        try:
            data = adb(self.device.serial, "exec-out", "screencap", "-p", timeout=10).stdout
            if data.startswith(b"\x89PNG"):
                self.publish(data, "image/png")
        except subprocess.TimeoutExpired:
            pass

    def settle(self):
        """Still pictures after the video pauses, and now and then while it is quiet."""
        while True:
            time.sleep(0.05)
            if not self.watched() or self.mode != "video":
                continue
            quiet = time.time() - self.video_at
            if self.settled < len(SETTLE_SECONDS) and quiet > SETTLE_SECONDS[self.settled]:
                self.settled += 1
                self.capture()
            elif self.settled == len(SETTLE_SECONDS) and time.time() - self.captured_at > HEARTBEAT_SECONDS:
                self.capture()

    def video_frame(self, jpeg, now):
        """Shows a decoded frame if it is part of a motion, and has still pictures follow it."""
        if now - self.video_at < MOTION_GAP:
            self.publish(jpeg, "image/jpeg")
        self.video_at = now
        self.settled = 0

    def record(self):
        """Streams one recording until it ends or nobody watches; false when it gave no picture."""
        d = self.device
        # Half the device's size, in whole multiples of 16 as encoders want: enough for the pane.
        scale = min(1.0, 1280 / max(d.width, d.height))
        w, h = int(d.width * scale) // 16 * 16, int(d.height * scale) // 16 * 16
        recorder = subprocess.Popen(
            ["adb", "-s", d.serial, "exec-out", "screenrecord", "--output-format=h264",
             f"--size={w}x{h}", "--bit-rate=6M", "--time-limit=0", "-"],
            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
        decoder = subprocess.Popen(
            # low_delay and one thread: each frame comes out as it goes in. Not -fflags nobuffer:
            # with it ffmpeg 9.1 puts out nothing from a pipe.
            ["ffmpeg", "-loglevel", "error", "-flags", "low_delay", "-threads", "1", "-probesize", "32",
             "-analyzeduration", "0", "-f", "h264", "-i", "pipe:0",
             "-pix_fmt", "yuvj420p", "-f", "image2pipe", "-vcodec", "mjpeg", "-q:v", "4", "pipe:1"],
            stdin=recorder.stdout, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
        recorder.stdout.close()

        def stop_when_unwatched():
            while decoder.poll() is None:
                if not self.watched():
                    decoder.kill()
                time.sleep(0.5)

        threading.Thread(target=stop_when_unwatched, daemon=True).start()
        # The screen as it is now: the video starts only with the next change.
        self.capture()
        self.mode = "video"
        frames = 0
        buffer = b""
        try:
            while True:
                chunk = decoder.stdout.read1(1 << 16)
                if not chunk:
                    break
                buffer += chunk
                # ffmpeg writes whole JPEGs one after the other; FF D9 ends one (inside the
                # compressed data a 0xFF is always followed by 0x00, so it cannot appear there).
                while True:
                    end = buffer.find(b"\xff\xd9")
                    if end < 0:
                        break
                    start = buffer.find(b"\xff\xd8")
                    if 0 <= start < end:
                        self.video_frame(buffer[start:end + 2], time.time())
                        frames += 1
                    buffer = buffer[end + 2:]
        finally:
            for process in (decoder, recorder):
                process.kill()
                process.wait()
        if frames == 0:
            time.sleep(1)
        return frames > 0


class State:
    def __init__(self, device, screen):
        self.device = device
        self.screen = screen
        self.events = []
        self.note = ""
        self.lock = threading.Lock()

    def add_event(self, event):
        event["t"] = time.time()
        with self.lock:
            self.events = [e for e in self.events if event["t"] - e["t"] < EVENT_SECONDS] + [event]

    def snapshot(self):
        now = time.time()
        with self.lock:
            events = [dict(e, age=now - e["t"]) for e in self.events if now - e["t"] < EVENT_SECONDS]
        d = self.device
        return {"serial": d.serial, "model": d.model, "width": d.width, "height": d.height,
                "mode": self.screen.mode, "fps": self.screen.fps(), "note": self.note,
                "events": events, "now": now}

    def handle(self, request):
        """Carries out one input request; positions in device pixels (x, y; x2, y2) or fractions (nx, ny; nx2, ny2)."""
        d = self.device
        kind = request.get("kind")
        who = request.get("who", "claude")

        def point(suffix=""):
            if f"nx{suffix}" in request:
                return round(request[f"nx{suffix}"] * d.width), round(request[f"ny{suffix}"] * d.height)
            return round(request[f"x{suffix}"]), round(request[f"y{suffix}"])

        if kind == "tap":
            x, y = point()
            d.submit(["input", "tap", str(x), str(y)])
            self.add_event({"kind": "tap", "who": who, "x": x / d.width, "y": y / d.height})
        elif kind == "swipe":
            x, y = point()
            x2, y2 = point("2")
            ms = int(request.get("ms", 300))
            d.submit(["input", "swipe", str(x), str(y), str(x2), str(y2), str(ms)])
            self.add_event({"kind": "swipe", "who": who, "x": x / d.width, "y": y / d.height,
                            "x2": x2 / d.width, "y2": y2 / d.height})
        elif kind == "key":
            name = str(request["key"]).upper().removeprefix("KEYCODE_")
            code = KEYS.get(name, name)
            d.submit(["input", "keyevent", str(code)])
            self.add_event({"kind": "key", "who": who, "label": name})
        elif kind == "text":
            text = str(request["text"])
            # `input text` takes %s for a space and only ASCII.
            d.submit(["input", "text", shell_quote(text.replace(" ", "%s"))])
            self.add_event({"kind": "text", "who": who, "label": text})
        elif kind == "note":
            self.note = str(request.get("text", ""))[:200]
        else:
            raise ValueError(f"unknown kind {kind!r}")


def make_handler(state):
    page = PAGE.encode()

    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, *args):
            pass

        def send(self, code, body, kind):
            self.send_response(code)
            self.send_header("Content-Type", kind)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            path = self.path.split("?")[0]
            if path == "/":
                self.send(200, page, "text/html; charset=utf-8")
            elif path == "/state":
                state.screen.watch()
                self.send(200, json.dumps(state.snapshot()).encode(), "application/json")
            elif path == "/frame":
                self.send_frame()
            elif path == "/stream":
                self.stream()
            else:
                self.send(404, b"not found", "text/plain")

        def send_frame(self):
            """The newest picture, waiting up to three seconds for the first."""
            screen = state.screen
            screen.watch()
            with screen.changed:
                if screen.frame is None:
                    screen.changed.wait(3)
                frame, kind = screen.frame, screen.frame_type
            if frame is None:
                self.send(503, b"no picture yet", "text/plain")
            else:
                self.send(200, frame, kind)

        def stream(self):
            """Pictures as they come, as multipart/x-mixed-replace, which an <img> shows as video."""
            screen = state.screen
            self.send_response(200)
            self.send_header("Content-Type", "multipart/x-mixed-replace; boundary=frame")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Connection", "close")
            self.end_headers()
            seen = -1
            try:
                # Each picture ends with the next boundary: Chrome shows a part only once that comes.
                self.wfile.write(b"--frame\r\n")
                while True:
                    screen.watch()
                    with screen.changed:
                        if screen.number == seen:
                            screen.changed.wait(1)
                        if screen.number == seen or screen.frame is None:
                            continue
                        frame, kind, seen = screen.frame, screen.frame_type, screen.number
                    self.wfile.write(b"Content-Type: " + kind.encode() +
                                     b"\r\nContent-Length: " + str(len(frame)).encode() + b"\r\n\r\n")
                    self.wfile.write(frame)
                    self.wfile.write(b"\r\n--frame\r\n")
                    self.wfile.flush()
            except (BrokenPipeError, ConnectionResetError):
                pass
            self.close_connection = True

        def do_POST(self):
            length = int(self.headers.get("Content-Length", 0))
            try:
                state.handle(json.loads(self.rfile.read(length) or b"{}"))
                self.send(200, b"{}", "application/json")
            except (ValueError, KeyError, TypeError) as e:
                self.send(400, json.dumps({"error": str(e)}).encode(), "application/json")

    return Handler


def pick_serial(wanted, emulator):
    """The serial to show: the one asked for, a running emulator, a started one, or the only device."""
    if wanted:
        return wanted
    out = subprocess.run(["adb", "devices"], capture_output=True, text=True).stdout
    devices = [line.split()[0] for line in out.splitlines()[1:] if line.endswith("\tdevice")]
    emulators = [d for d in devices if d.startswith("emulator-")]
    if emulators:
        return emulators[0]
    if emulator is not None:
        if not emulator:
            avds = subprocess.run([emulator_program(), "-list-avds"],
                                  capture_output=True, text=True).stdout.split()
            if not avds:
                sys.exit("No emulator to start: make one in Android Studio's Device Manager")
            emulator = avds[0]
        print(f"Starting the emulator {emulator} without a window ...", flush=True)
        subprocess.Popen([emulator_program(), "-avd", emulator, "-no-window",
                          "-no-audio", "-no-boot-anim", "-no-snapshot-save"],
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
        deadline = time.time() + 180
        while time.time() < deadline:
            out = subprocess.run(["adb", "devices"], capture_output=True, text=True).stdout
            for line in out.splitlines()[1:]:
                serial = line.split("\t")[0]
                if serial.startswith("emulator-") and line.endswith("\tdevice"):
                    booted = adb(serial, "shell", "getprop", "sys.boot_completed").stdout.decode().strip()
                    if booted == "1":
                        return serial
            time.sleep(2)
        sys.exit("The emulator did not boot within three minutes")
    if len(devices) == 1:
        return devices[0]
    if not devices:
        sys.exit("No device attached; pass --emulator <avd> to start one (emulator -list-avds)")
    sys.exit(f"Several devices attached ({', '.join(devices)}); pick one with --serial")


def serve(args):
    serial = pick_serial(args.serial or os.environ.get("ANDROID_SERIAL"), args.emulator)
    device = Device(serial)
    state = State(device, Screen(device, video=not args.screencap))
    server = ThreadingHTTPServer(("127.0.0.1", args.port), make_handler(state))
    server.daemon_threads = True
    print(f"Showing {device.model} ({serial}, {device.width}x{device.height}) on http://localhost:{args.port}",
          flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass


def send(args, request):
    data = json.dumps(request).encode()
    req = urllib.request.Request(f"http://127.0.0.1:{args.port}/input", data=data,
                                 headers={"Content-Type": "application/json"})
    try:
        urllib.request.urlopen(req, timeout=5).read()
    except OSError as e:
        sys.exit(f"The screen view does not answer on port {args.port} ({e}); start it first")


def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0],
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--port", type=int, default=PORT)
    parser.add_argument("--serial", help="the device to show (default: a running emulator, or the only device)")
    parser.add_argument("--emulator", metavar="AVD", nargs="?", const="",
                        help="start this emulator (alone: the first one) without a window when none runs")
    parser.add_argument("--screencap", action="store_true", help="still pictures instead of the screen recording")
    commands = parser.add_subparsers(dest="command")
    tap = commands.add_parser("tap", help="tap at device pixels")
    tap.add_argument("x", type=float)
    tap.add_argument("y", type=float)
    swipe = commands.add_parser("swipe", help="swipe between two points in device pixels")
    for name in ("x", "y", "x2", "y2"):
        swipe.add_argument(name, type=float)
    swipe.add_argument("ms", type=int, nargs="?", default=300)
    commands.add_parser("text", help="type ASCII text").add_argument("text")
    commands.add_parser("key", help="press a key: BACK, HOME, ENTER, DEL, ... or a key code").add_argument("key")
    commands.add_parser("note", help="show a caption over the screen ('' clears it)").add_argument("text")
    args = parser.parse_args()
    if args.command is None:
        serve(args)
    elif args.command in ("tap", "swipe"):
        request = {"kind": args.command, "x": args.x, "y": args.y}
        if args.command == "swipe":
            request.update(x2=args.x2, y2=args.y2, ms=args.ms)
        send(args, request)
    else:
        send(args, {"kind": args.command, args.command if args.command != "note" else "text":
                    getattr(args, "key" if args.command == "key" else "text")})


PAGE = r"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Android screen</title>
<style>
  :root { color-scheme: light dark; --bg: #f3f4f3; --fg: #1f2421; --muted: #6b726d; --bar: #ffffffcc;
          --line: #d9ddda; --accent: #2f8f5b; --you: #3b6fd4; }
  @media (prefers-color-scheme: dark) {
    :root { --bg: #161917; --fg: #e6e9e7; --muted: #8f9792; --bar: #1f2321cc; --line: #2e3330; }
  }
  * { box-sizing: border-box; }
  html, body { margin: 0; height: 100%; background: var(--bg); color: var(--fg);
               font: 300 13px/1.4 system-ui, sans-serif; overflow: hidden; }
  header { height: 44px; display: flex; align-items: center; gap: 10px; padding: 0 12px;
           border-bottom: 1px solid var(--line); background: var(--bar); }
  /* A narrow pane keeps one line: the name and the details shorten, the buttons stay. */
  header .name { font-weight: 500; white-space: nowrap; overflow: hidden; text-overflow: ellipsis;
                 flex: 0 1 auto; min-width: 3em; }
  header .info { color: var(--muted); font-variant-numeric: tabular-nums; white-space: nowrap;
                 overflow: hidden; text-overflow: ellipsis; flex: 1 1 0; min-width: 0; }
  header button { flex: none; }
  button { font: inherit; color: var(--fg); background: transparent; border: 1px solid var(--line);
           border-radius: 8px 2px 8px 8px; height: 28px; min-width: 32px; padding: 0 8px; cursor: pointer; }
  button:hover { border-color: var(--accent); }
  main { position: absolute; top: 44px; bottom: 0; left: 0; right: 0; display: flex;
         align-items: center; justify-content: center; padding: 14px; }
  #frame { position: relative; height: 100%; max-width: 100%; border-radius: 22px; overflow: hidden;
           box-shadow: 0 0 0 1px var(--line), 0 8px 30px #0003; background: #000; touch-action: none; }
  #screen, #marks { display: block; height: 100%; width: 100%; user-select: none; -webkit-user-drag: none; }
  #marks { position: absolute; inset: 0; pointer-events: none; }
  #note { position: absolute; left: 50%; bottom: 22px; transform: translateX(-50%); max-width: calc(100% - 28px);
          padding: 8px 14px; border-radius: 14px 4px 14px 14px; background: #101411e6; color: #f1f4f2;
          font-size: 13px; pointer-events: none; display: none; box-shadow: 0 4px 16px #0005; }
  #note::before { content: "Claude"; color: #7fd1a3; font-weight: 500; margin-right: 8px; }
  #wait { position: absolute; inset: 0; display: flex; align-items: center; justify-content: center;
          color: var(--muted); }
</style>
</head>
<body>
<header>
  <span class="name" id="name">Android</span>
  <span class="info" id="info"></span>
  <button title="Back" data-key="BACK">&#9665;</button>
  <button title="Home" data-key="HOME">&#9675;</button>
  <button title="Recent apps" data-key="APP_SWITCH">&#9634;</button>
  <button title="Wake the screen" data-key="WAKEUP">&#9728;</button>
</header>
<main>
  <div id="wait">Waiting for the screen ...</div>
  <div id="frame" tabindex="0">
    <img id="screen" alt="">
    <canvas id="marks"></canvas>
    <div id="note"></div>
  </div>
</main>
<script>
const frame = document.getElementById('frame');
const screen = document.getElementById('screen');
const marks = document.getElementById('marks');
const note = document.getElementById('note');
let state = null;

function fit() {
  if (!state) return;
  const main = document.querySelector('main');
  const h = main.clientHeight - 28, w = main.clientWidth - 28;
  const ratio = state.width / state.height;
  const height = Math.min(h, w / ratio);
  frame.style.height = height + 'px';
  frame.style.width = height * ratio + 'px';
  marks.width = Math.round(height * ratio * devicePixelRatio);
  marks.height = Math.round(height * devicePixelRatio);
}
addEventListener('resize', fit);

function connect() {
  screen.src = 'stream?' + Date.now();
}
screen.addEventListener('load', () => document.getElementById('wait').style.display = 'none');
screen.addEventListener('error', () => setTimeout(connect, 1000));

async function poll() {
  try {
    const first = !state;
    const next = await (await fetch('state')).json();
    const resized = !state || state.width !== next.width || state.height !== next.height;
    state = next;
    if (resized) fit();
    if (first) connect();
    document.getElementById('name').textContent = state.model;
    // What changes first, so that a narrow pane cuts the serial rather than the frame rate.
    document.getElementById('info').textContent =
      `${state.mode} · ${state.fps} fps · ${state.width}×${state.height} · ${state.serial}`;
    document.getElementById('info').title = `${state.serial}, ${state.width}×${state.height} pixels`;
    note.textContent = state.note;
    note.style.display = state.note ? 'block' : 'none';
    lastEvents = state.events.map(e => Object.assign(e, { seen: performance.now() / 1000 - e.age }));
  } catch (e) {
    document.getElementById('info').textContent = 'not connected';
  }
  setTimeout(poll, 200);
}
let lastEvents = [];

function draw() {
  const g = marks.getContext('2d');
  g.clearRect(0, 0, marks.width, marks.height);
  const now = performance.now() / 1000;
  const s = devicePixelRatio;
  for (const e of lastEvents) {
    const age = now - e.seen;
    if (age > 2) continue;
    const alpha = Math.max(0, 1 - age / 2);
    const color = e.who === 'you' ? '59,111,212' : '47,143,91';
    g.strokeStyle = g.fillStyle = `rgba(${color},${alpha})`;
    g.lineWidth = 3 * s;
    if (e.kind === 'tap' || e.kind === 'swipe') {
      const x = e.x * marks.width, y = e.y * marks.height;
      g.beginPath(); g.arc(x, y, (14 + age * 22) * s, 0, Math.PI * 2); g.stroke();
      g.beginPath(); g.arc(x, y, 6 * s, 0, Math.PI * 2); g.fill();
      if (e.kind === 'swipe') {
        g.beginPath(); g.moveTo(x, y); g.lineTo(e.x2 * marks.width, e.y2 * marks.height); g.stroke();
        g.beginPath(); g.arc(e.x2 * marks.width, e.y2 * marks.height, 6 * s, 0, Math.PI * 2); g.fill();
      }
      if (e.who !== 'you') label(g, 'Claude', x + 18 * s, y - 18 * s, alpha);
    } else {
      label(g, (e.kind === 'key' ? 'key ' : '') + e.label, 14 * s, 26 * s, alpha);
    }
  }
  requestAnimationFrame(draw);
}
function label(g, text, x, y, alpha) {
  const s = devicePixelRatio;
  g.font = `500 ${12 * s}px system-ui, sans-serif`;
  const w = g.measureText(text).width + 14 * s;
  g.fillStyle = `rgba(16,20,17,${0.85 * alpha})`;
  g.beginPath(); g.roundRect(x, y - 15 * s, w, 22 * s, 6 * s); g.fill();
  g.fillStyle = `rgba(241,244,242,${alpha})`;
  g.fillText(text, x + 7 * s, y);
}

function send(request) {
  request.who = 'you';
  fetch('input', { method: 'POST', body: JSON.stringify(request) });
}
function at(event) {
  const r = frame.getBoundingClientRect();
  return { nx: Math.min(1, Math.max(0, (event.clientX - r.left) / r.width)),
           ny: Math.min(1, Math.max(0, (event.clientY - r.top) / r.height)) };
}

// A press: a tap when short and still, a long press when still, a swipe when it moved.
let down = null;
frame.addEventListener('pointerdown', e => {
  frame.focus();
  frame.setPointerCapture(e.pointerId);
  down = { p: at(e), t: performance.now(), x: e.clientX, y: e.clientY };
  e.preventDefault();
});
frame.addEventListener('pointerup', e => {
  if (!down) return;
  const p = at(e), ms = performance.now() - down.t;
  const moved = Math.hypot(e.clientX - down.x, e.clientY - down.y) > 8;
  if (!moved && ms < 400) send({ kind: 'tap', ...down.p });
  else send({ kind: 'swipe', nx: down.p.nx, ny: down.p.ny, nx2: moved ? p.nx : down.p.nx,
              ny2: moved ? p.ny : down.p.ny, ms: Math.round(Math.min(2000, Math.max(80, ms))) });
  down = null;
});

// The wheel scrolls: one swipe per burst of wheel events.
let wheel = 0, wheelAt = null, wheelTimer = 0;
frame.addEventListener('wheel', e => {
  e.preventDefault();
  wheel += e.deltaY;
  wheelAt = wheelAt || at(e);
  clearTimeout(wheelTimer);
  wheelTimer = setTimeout(() => {
    const dy = Math.max(-0.45, Math.min(0.45, -wheel / 1500));
    const y = Math.min(0.85, Math.max(0.15, wheelAt.ny));
    send({ kind: 'swipe', nx: wheelAt.nx, ny: y, nx2: wheelAt.nx, ny2: Math.min(0.95, Math.max(0.05, y + dy)), ms: 180 });
    wheel = 0; wheelAt = null;
  }, 80);
}, { passive: false });

// Keys: letters gathered into one `input text`, the rest as key events.
const named = { Enter: 'ENTER', Backspace: 'DEL', Delete: 'FORWARD_DEL', Tab: 'TAB', Escape: 'BACK',
  ArrowUp: 'DPAD_UP', ArrowDown: 'DPAD_DOWN', ArrowLeft: 'DPAD_LEFT', ArrowRight: 'DPAD_RIGHT',
  Home: 'MOVE_HOME', End: 'MOVE_END' };
let typed = '', typeTimer = 0;
function flush() { if (typed) send({ kind: 'text', text: typed }); typed = ''; }
frame.addEventListener('keydown', e => {
  if (e.ctrlKey || e.metaKey || e.altKey) return;
  if (named[e.key]) { flush(); send({ kind: 'key', key: named[e.key] }); }
  else if (e.key.length === 1 && e.key.charCodeAt(0) < 127) {
    typed += e.key; clearTimeout(typeTimer); typeTimer = setTimeout(flush, 250);
  } else return;
  e.preventDefault();
});
for (const b of document.querySelectorAll('button[data-key]'))
  b.addEventListener('click', () => send({ kind: 'key', key: b.dataset.key }));

poll();
draw();
</script>
</body>
</html>
"""

if __name__ == "__main__":
    main()
