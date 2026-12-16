"""The live view: the device's picture, input in order, and the page that shows both."""

import json
import os
import shutil
import socket
import struct
import subprocess
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from . import adb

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
# Who input comes from when the sender does not say: everything but the page's own input is an
# agent's, and the page says so.
DEFAULT_AGENT = "AI agent"
# Keys by name, as Android's key codes.
KEYS = {
    "BACK": 4, "HOME": 3, "APP_SWITCH": 187, "RECENTS": 187, "POWER": 26, "WAKEUP": 224,
    "SLEEP": 223, "ENTER": 66, "DEL": 67, "BACKSPACE": 67, "FORWARD_DEL": 112, "DELETE": 112,
    "TAB": 61, "ESCAPE": 111, "SPACE": 62, "DPAD_UP": 19, "DPAD_DOWN": 20, "DPAD_LEFT": 21,
    "DPAD_RIGHT": 22, "DPAD_CENTER": 23, "MOVE_HOME": 122, "MOVE_END": 123, "PAGE_UP": 92,
    "PAGE_DOWN": 93, "VOLUME_UP": 24, "VOLUME_DOWN": 25, "VOLUME_MUTE": 164, "MENU": 82,
    "SEARCH": 84, "CAMERA": 27, "NOTIFICATION": 83,
}
PAGE_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "page.html")


class Server(ThreadingHTTPServer):
    """
    The HTTP server, owning its port alone. Python's servers set SO_REUSEADDR, which on Windows
    lets a second server bind a port another one listens on; then two views would share 7350
    and requests would go to either.
    """

    allow_reuse_address = os.name != "nt"
    daemon_threads = True

    def server_bind(self):
        if os.name == "nt" and hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        super().server_bind()


def png_size(data):
    """Width and height of a PNG, from its header."""
    if data[:8] == b"\x89PNG\r\n\x1a\n" and len(data) >= 24:
        return struct.unpack(">II", data[16:24])
    return None


class Device:
    """
    The device: its model and its screen's size as shown now (it swaps when the screen turns),
    and input replayed in order, one adb call after the other.
    """

    def __init__(self, serial):
        self.serial = serial
        self.model = adb.shell(serial, "getprop", "ro.product.model").strip() or serial
        self.width, self.height = self.size()
        self.queue = []
        self.wake = threading.Condition()
        threading.Thread(target=self.run_input, daemon=True).start()

    def size(self):
        out = adb.shell(self.serial, "wm", "size")
        # "Physical size: 1080x2400", and "Override size: ..." when one is set: the last counts.
        sizes = [line.split(":")[1].strip() for line in out.splitlines() if "size:" in line]
        if not sizes:
            raise adb.AdbError(f"{self.serial} did not tell its screen size: is it unlocked and booted?")
        w, h = sizes[-1].split("x")
        return int(w), int(h)

    def submit(self, args, wait=False):
        """Queues `adb shell <args>`; with wait, returns once it has run."""
        done = threading.Event()
        with self.wake:
            self.queue.append((args, done))
            self.wake.notify()
        if wait:
            done.wait(30)

    def run_input(self):
        while True:
            with self.wake:
                while not self.queue:
                    self.wake.wait()
                args, done = self.queue.pop(0)
            try:
                adb.run(self.serial, "shell", *args)
            except (subprocess.TimeoutExpired, adb.AdbError):
                pass
            done.set()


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
        self.turned = False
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
        """One still picture of the whole screen; it also tells when the screen has turned."""
        self.captured_at = time.time()
        try:
            data = adb.run(self.device.serial, "exec-out", "screencap", "-p", timeout=10).stdout
        except (subprocess.TimeoutExpired, adb.AdbError):
            return
        size = png_size(data)
        if size is None:
            return
        d = self.device
        if size != (d.width, d.height) and size == (d.height, d.width):
            # Turned: positions are taken in the screen as shown, and the recording keeps the
            # shape it started with, so it starts again.
            d.width, d.height = size
            self.turned = True
        self.publish(data, "image/png")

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
        # At most 1280 pixels long, in whole multiples of 16 as encoders want: enough for the pane.
        scale = min(1.0, 1280 / max(d.width, d.height))
        w, h = int(d.width * scale) // 16 * 16, int(d.height * scale) // 16 * 16
        try:
            recorder = subprocess.Popen(
                adb.adb_command() + ["-s", d.serial, "exec-out", "screenrecord", "--output-format=h264",
                                     f"--size={w}x{h}", "--bit-rate=6M", "--time-limit=0", "-"],
                stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
        except adb.AdbError:
            return False
        decoder = subprocess.Popen(
            # low_delay and one thread: each frame comes out as it goes in. Not -fflags nobuffer:
            # with it ffmpeg 9.1 puts out nothing from a pipe.
            ["ffmpeg", "-loglevel", "error", "-flags", "low_delay", "-threads", "1", "-probesize", "32",
             "-analyzeduration", "0", "-f", "h264", "-i", "pipe:0",
             "-pix_fmt", "yuvj420p", "-f", "image2pipe", "-vcodec", "mjpeg", "-q:v", "4", "pipe:1"],
            stdin=recorder.stdout, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
        recorder.stdout.close()

        def stop_when_unwatched_or_turned():
            while decoder.poll() is None:
                if not self.watched() or self.turned:
                    decoder.kill()
                time.sleep(0.3)

        threading.Thread(target=stop_when_unwatched_or_turned, daemon=True).start()
        self.turned = False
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
        if frames == 0 and not self.turned:
            time.sleep(1)
        return frames > 0 or self.turned


class State:
    """What the page shows besides the picture: the device, the rings, the caption; and input."""

    def __init__(self, device, screen):
        self.device = device
        self.screen = screen
        self.events = []
        self.note = ""
        self.note_agent = DEFAULT_AGENT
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
                "note_agent": self.note_agent, "events": events, "now": now}

    def handle(self, request):
        """
        Carries out one input request; positions in device pixels (x, y; x2, y2) or fractions of
        the screen (nx, ny; nx2, ny2). With "wait", returns once the device has done it.
        "who" is "you" for the page's own input; anything else comes from an agent, named by
        "agent", and the page marks it as an AI's.
        """
        d = self.device
        kind = request.get("kind")
        who = "you" if request.get("who") == "you" else "agent"
        agent = str(request.get("agent") or DEFAULT_AGENT)[:40]
        wait = bool(request.get("wait"))
        mark = {"who": who, "agent": agent}

        def point(suffix=""):
            if f"nx{suffix}" in request:
                return round(request[f"nx{suffix}"] * d.width), round(request[f"ny{suffix}"] * d.height)
            return round(request[f"x{suffix}"]), round(request[f"y{suffix}"])

        if kind == "tap":
            x, y = point()
            self.add_event({"kind": "tap", **mark, "x": x / d.width, "y": y / d.height})
            d.submit(["input", "tap", str(x), str(y)], wait)
        elif kind == "swipe":
            x, y = point()
            x2, y2 = point("2")
            ms = int(request.get("ms", 300))
            self.add_event({"kind": "swipe", **mark, "x": x / d.width, "y": y / d.height,
                            "x2": x2 / d.width, "y2": y2 / d.height})
            d.submit(["input", "swipe", str(x), str(y), str(x2), str(y2), str(ms)], wait)
        elif kind == "key":
            name = str(request["key"]).upper().replace("KEYCODE_", "", 1)
            code = KEYS.get(name, name)
            if not str(code).isdigit():
                raise ValueError(f"unknown key {request['key']!r}; known: {', '.join(sorted(KEYS))}")
            self.add_event({"kind": "key", **mark, "label": name})
            d.submit(["input", "keyevent", str(code)], wait)
        elif kind == "text":
            text = str(request["text"])
            if not text.isascii():
                raise ValueError("adb can type ASCII only; type other characters on the device's keyboard")
            self.add_event({"kind": "text", **mark, "label": text})
            # `input text` takes %s for a space.
            d.submit(["input", "text", adb.shell_quote(text.replace(" ", "%s"))], wait)
        elif kind == "note":
            self.note = str(request.get("text", ""))[:200]
            self.note_agent = agent
        else:
            raise ValueError(f"unknown kind {kind!r}")


class View:
    """The page's server, for one device at a time: `show` can switch to another."""

    def __init__(self, port=PORT, video=True):
        self.video = video
        self.state = None
        self.server = Server(("127.0.0.1", port), make_handler(self))
        self.port = self.server.server_address[1]
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    @property
    def url(self):
        return f"http://localhost:{self.port}"

    def show(self, serial):
        if self.state is None or self.state.device.serial != serial:
            device = Device(serial)
            self.state = State(device, Screen(device, video=self.video))
        return self.state

    def close(self):
        self.server.shutdown()
        self.server.server_close()


def make_handler(view):
    """The HTTP handler of `view`, whose `state` is the device shown (None before one is)."""
    with open(PAGE_FILE, "rb") as f:
        page = f.read()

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

        def state(self):
            if view.state is None:
                self.send(503, b'{"error": "no device shown yet"}', "application/json")
            return view.state

        def do_GET(self):
            path = self.path.split("?")[0]
            if path == "/":
                self.send(200, page, "text/html; charset=utf-8")
            elif path == "/state":
                state = self.state()
                if state:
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
            state = self.state()
            if not state:
                return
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
            state = self.state()
            if not state:
                return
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
                while view.state is state:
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
            except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
                pass
            self.close_connection = True

        def do_POST(self):
            length = int(self.headers.get("Content-Length", 0))
            state = self.state()
            if not state:
                return
            try:
                state.handle(json.loads(self.rfile.read(length) or b"{}"))
                self.send(200, b"{}", "application/json")
            except (ValueError, KeyError, TypeError) as e:
                self.send(400, json.dumps({"error": str(e)}).encode(), "application/json")

    return Handler
