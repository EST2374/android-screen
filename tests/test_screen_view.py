"""Tests of screen_view.py against a fake adb (tests/fake_adb.py): no device or emulator needed.

    python3 -m unittest discover -s tests -v
"""

import http.client
import json
import os
import shutil
import stat
import subprocess
import sys
import tempfile
import threading
import time
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
SCRIPT = os.path.join(HERE, "..", "scripts", "screen_view.py")
sys.path.insert(0, os.path.join(HERE, "..", "scripts"))

import screen_view  # noqa: E402


class FakeAdb:
    """Puts tests/fake_adb.py first on the PATH as `adb`, for this process and its children."""

    def __init__(self):
        self.dir = tempfile.mkdtemp(prefix="fake-adb-")
        self.log = os.path.join(self.dir, "calls.jsonl")
        open(self.log, "w").close()
        adb = os.path.join(self.dir, "adb")
        with open(adb, "w") as f:
            f.write(f"#!/bin/sh\nexec {sys.executable} {os.path.join(HERE, 'fake_adb.py')} \"$@\"\n")
        os.chmod(adb, os.stat(adb).st_mode | stat.S_IEXEC)
        self.saved = {k: os.environ.get(k) for k in ("PATH", "FAKE_ADB_LOG", "FAKE_ADB_DEVICES", "ANDROID_SERIAL")}
        os.environ["PATH"] = self.dir + os.pathsep + os.environ["PATH"]
        os.environ["FAKE_ADB_LOG"] = self.log
        os.environ.pop("ANDROID_SERIAL", None)

    def calls(self):
        with open(self.log) as f:
            return [json.loads(line) for line in f if line.strip()]

    def wait_for(self, predicate, timeout=5):
        """The first logged call that [predicate] accepts, waiting for the input thread."""
        deadline = time.time() + timeout
        while time.time() < deadline:
            for call in self.calls():
                if predicate(call):
                    return call
            time.sleep(0.05)
        raise AssertionError(f"no such adb call; calls were {self.calls()}")

    def close(self):
        for key, value in self.saved.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value
        shutil.rmtree(self.dir, ignore_errors=True)


class ServerTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.adb = FakeAdb()
        device = screen_view.Device("emulator-5554")
        cls.state = screen_view.State(device, screen_view.Screen(device, video=False))
        cls.server = screen_view.ThreadingHTTPServer(("127.0.0.1", 0), screen_view.make_handler(cls.state))
        cls.server.daemon_threads = True
        cls.port = cls.server.server_address[1]
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()
        cls.adb.close()

    def request(self, method, path, body=None):
        connection = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        connection.request(method, path, body=json.dumps(body) if body is not None else None)
        response = connection.getresponse()
        data = response.read()
        connection.close()
        return response.status, response.getheader("Content-Type"), data

    def post(self, body):
        return self.request("POST", "/input", body)

    def input_call(self, *start):
        return self.adb.wait_for(lambda call: call[2:4] == ["shell", "input"] and call[4:4 + len(start)] == list(start))

    def test_page_is_served(self):
        status, kind, data = self.request("GET", "/")
        self.assertEqual(200, status)
        self.assertIn("text/html", kind)
        self.assertIn(b"<canvas id=\"marks\">", data)

    def test_state_describes_the_device(self):
        status, _, data = self.request("GET", "/state")
        state = json.loads(data)
        self.assertEqual(200, status)
        self.assertEqual(("emulator-5554", "Fake Phone", 1080, 2400),
                         (state["serial"], state["model"], state["width"], state["height"]))
        self.assertEqual("screencap", state["mode"])

    def test_frame_is_the_screencap(self):
        status, kind, data = self.request("GET", "/frame")
        self.assertEqual(200, status)
        self.assertEqual("image/png", kind)
        self.assertTrue(data.startswith(b"\x89PNG"))

    def test_stream_sends_parts_that_end_with_the_boundary(self):
        connection = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        connection.request("GET", "/stream")
        response = connection.getresponse()
        self.assertIn("multipart/x-mixed-replace; boundary=frame", response.getheader("Content-Type"))
        head = b""
        while head.count(b"--frame") < 2:
            head += response.read1(4096)
        connection.close()
        first, rest = head.split(b"--frame\r\n", 1)
        self.assertEqual(b"", first)
        self.assertTrue(rest.startswith(b"Content-Type: image/png\r\nContent-Length: "))
        # Chrome shows a part only once the next boundary has come: it must follow each picture.
        self.assertIn(b"\r\n--frame\r\n", rest)

    def test_tap_at_fractions_becomes_device_pixels(self):
        status, _, _ = self.post({"kind": "tap", "nx": 0.5, "ny": 0.25, "who": "you"})
        self.assertEqual(200, status)
        self.assertEqual(["input", "tap", "540", "600"], self.input_call("tap", "540", "600")[3:])

    def test_tap_in_pixels_is_marked_as_claude(self):
        self.post({"kind": "tap", "x": 108, "y": 240})
        self.input_call("tap", "108", "240")
        events = json.loads(self.request("GET", "/state")[2])["events"]
        mark = [e for e in events if e["kind"] == "tap" and abs(e["x"] - 0.1) < 1e-6]
        self.assertEqual("claude", mark[-1]["who"])
        self.assertAlmostEqual(0.1, mark[-1]["y"])

    def test_swipe(self):
        self.post({"kind": "swipe", "x": 540, "y": 1800, "x2": 540, "y2": 600, "ms": 250})
        self.assertEqual(["input", "swipe", "540", "1800", "540", "600", "250"],
                         self.input_call("swipe", "540", "1800")[3:])

    def test_swipe_from_the_page_in_fractions(self):
        self.post({"kind": "swipe", "nx": 0.1, "ny": 0.9, "nx2": 0.1, "ny2": 0.5, "ms": 120, "who": "you"})
        self.assertEqual(["input", "swipe", "108", "2160", "108", "1200", "120"],
                         self.input_call("swipe", "108", "2160")[3:])

    def test_text_is_quoted_for_the_device_shell(self):
        self.post({"kind": "text", "text": "it's me"})
        # adb joins its arguments into one command line for the device's shell.
        self.assertEqual(["input", "text", "'it'\\''s%sme'"], self.input_call("text")[3:])

    def test_keys_by_name_and_by_code(self):
        self.post({"kind": "key", "key": "back"})
        self.input_call("keyevent", "4")
        self.post({"kind": "key", "key": "KEYCODE_ENTER"})
        self.input_call("keyevent", "66")
        self.post({"kind": "key", "key": "82"})
        self.input_call("keyevent", "82")

    def test_note_shows_and_clears(self):
        self.post({"kind": "note", "text": "Opening the settings"})
        self.assertEqual("Opening the settings", json.loads(self.request("GET", "/state")[2])["note"])
        self.post({"kind": "note", "text": ""})
        self.assertEqual("", json.loads(self.request("GET", "/state")[2])["note"])

    def test_unknown_input_is_refused(self):
        status, _, data = self.post({"kind": "dance"})
        self.assertEqual(400, status)
        self.assertIn("dance", json.loads(data)["error"])

    def test_command_line_sends_to_the_running_server(self):
        result = subprocess.run([sys.executable, SCRIPT, "--port", str(self.port), "tap", "10", "20"],
                                capture_output=True, text=True, timeout=20)
        self.assertEqual(0, result.returncode, result.stderr)
        self.input_call("tap", "10", "20")

    def test_listens_on_loopback_only(self):
        self.assertEqual("127.0.0.1", self.server.server_address[0])


class MotionTest(unittest.TestCase):
    """Video frames show only in motion; a lone frame (often outdated) waits for a still picture."""

    def setUp(self):
        self.adb = FakeAdb()
        self.screen = screen_view.Screen(screen_view.Device("emulator-5554"), video=False)

    def tearDown(self):
        self.adb.close()

    def test_a_lone_frame_is_not_shown(self):
        before = self.screen.number
        self.screen.video_frame(b"\xff\xd8a\xff\xd9", 100.0)
        self.assertEqual(before, self.screen.number)
        self.assertEqual(0, self.screen.settled)

    def test_frames_in_quick_succession_are_shown(self):
        self.screen.video_frame(b"\xff\xd8a\xff\xd9", 100.0)
        self.screen.video_frame(b"\xff\xd8b\xff\xd9", 100.0 + screen_view.MOTION_GAP / 2)
        self.assertEqual((b"\xff\xd8b\xff\xd9", "image/jpeg"), (self.screen.frame, self.screen.frame_type))

    def test_a_pause_ends_the_motion(self):
        self.screen.video_frame(b"\xff\xd8a\xff\xd9", 100.0)
        self.screen.video_frame(b"\xff\xd8b\xff\xd9", 100.1)
        number = self.screen.number
        self.screen.video_frame(b"\xff\xd8c\xff\xd9", 100.1 + screen_view.MOTION_GAP * 2)
        self.assertEqual(number, self.screen.number)


class PickSerialTest(unittest.TestCase):
    def setUp(self):
        self.adb = FakeAdb()

    def tearDown(self):
        self.adb.close()

    def test_asked_for_serial_wins(self):
        self.assertEqual("R3CX", screen_view.pick_serial("R3CX", None))

    def test_running_emulator_comes_before_a_phone(self):
        os.environ["FAKE_ADB_DEVICES"] = "R3CX,emulator-5556"
        self.assertEqual("emulator-5556", screen_view.pick_serial(None, None))

    def test_the_only_device(self):
        os.environ["FAKE_ADB_DEVICES"] = "R3CX"
        self.assertEqual("R3CX", screen_view.pick_serial(None, None))

    def test_two_phones_need_a_choice(self):
        os.environ["FAKE_ADB_DEVICES"] = "R3CX,ABCD"
        with self.assertRaises(SystemExit) as raised:
            screen_view.pick_serial(None, None)
        self.assertIn("--serial", str(raised.exception))


class HelpersTest(unittest.TestCase):
    def test_shell_quote(self):
        self.assertEqual("'a b'", screen_view.shell_quote("a b"))
        self.assertEqual("'it'\\''s'", screen_view.shell_quote("it's"))


if __name__ == "__main__":
    unittest.main()
