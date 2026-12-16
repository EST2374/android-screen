"""Tests of android-screen against a fake adb (tests/fake_adb.py): no device or emulator needed.

    python3 -m unittest discover -s tests -v
"""

import http.client
import io
import json
import os
import subprocess
import sys
import tempfile
import threading
import time
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
SCRIPTS = os.path.join(HERE, "..", "scripts")
SCRIPT = os.path.join(SCRIPTS, "screen_view.py")
sys.path.insert(0, SCRIPTS)

from android_screen import adb, device_tools, mcp, view  # noqa: E402


class FakeAdb:
    """Makes tests/fake_adb.py the adb of this process and its children (ANDROID_SCREEN_ADB)."""

    KEYS = ("ANDROID_SCREEN_ADB", "FAKE_ADB_LOG", "FAKE_ADB_DEVICES", "FAKE_ADB_PNG_SIZE", "ANDROID_SERIAL")

    def __init__(self):
        handle, self.log = tempfile.mkstemp(prefix="fake-adb-", suffix=".jsonl")
        os.close(handle)
        self.saved = {k: os.environ.get(k) for k in self.KEYS}
        os.environ["ANDROID_SCREEN_ADB"] = json.dumps([sys.executable, os.path.join(HERE, "fake_adb.py")])
        os.environ["FAKE_ADB_LOG"] = self.log
        for key in ("FAKE_ADB_DEVICES", "FAKE_ADB_PNG_SIZE", "ANDROID_SERIAL"):
            os.environ.pop(key, None)

    def calls(self):
        with open(self.log) as f:
            return [json.loads(line) for line in f if line.strip()]

    def wait_for(self, predicate, timeout=10):
        """The first logged call that [predicate] accepts, waiting for the input thread."""
        deadline = time.time() + timeout
        while time.time() < deadline:
            for call in self.calls():
                if predicate(call):
                    return call
            time.sleep(0.05)
        raise AssertionError(f"no such adb call; calls were {self.calls()}")

    def input_call(self, *start):
        return self.wait_for(lambda c: c[2:4] == ["shell", "input"] and c[4:4 + len(start)] == list(start))

    def close(self):
        for key, value in self.saved.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value
        try:
            os.remove(self.log)
        except OSError:
            pass


class ServerTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.adb = FakeAdb()
        cls.view = view.View(port=0, video=False)
        cls.state = cls.view.show("emulator-5554")
        cls.port = cls.view.port

    @classmethod
    def tearDownClass(cls):
        cls.view.close()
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
        self.assertEqual(["input", "tap", "540", "600"], self.adb.input_call("tap", "540", "600")[3:])

    def test_input_from_outside_the_page_is_an_agents(self):
        self.post({"kind": "tap", "x": 108, "y": 240})
        self.adb.input_call("tap", "108", "240")
        events = json.loads(self.request("GET", "/state")[2])["events"]
        mark = [e for e in events if e["kind"] == "tap" and abs(e["x"] - 0.1) < 1e-6]
        self.assertEqual(("agent", "AI agent"), (mark[-1]["who"], mark[-1]["agent"]))
        self.assertAlmostEqual(0.1, mark[-1]["y"])

    def test_no_sender_can_pass_as_another_but_the_page(self):
        self.post({"kind": "tap", "x": 109, "y": 241, "who": "claude", "agent": "Codex"})
        self.adb.input_call("tap", "109", "241")
        events = json.loads(self.request("GET", "/state")[2])["events"]
        mark = [e for e in events if e["kind"] == "tap" and abs(e["x"] - 109 / 1080) < 1e-6]
        self.assertEqual(("agent", "Codex"), (mark[-1]["who"], mark[-1]["agent"]))

    def test_the_page_labels_agents_as_ai(self):
        page = self.request("GET", "/")[2].decode()
        self.assertIn("function agentLabel", page)
        self.assertIn("content: attr(data-agent)", page)
        self.assertNotIn("'Claude'", page)

    def test_swipe(self):
        self.post({"kind": "swipe", "x": 540, "y": 1800, "x2": 540, "y2": 600, "ms": 250})
        self.assertEqual(["input", "swipe", "540", "1800", "540", "600", "250"],
                         self.adb.input_call("swipe", "540", "1800")[3:])

    def test_swipe_from_the_page_in_fractions(self):
        self.post({"kind": "swipe", "nx": 0.1, "ny": 0.9, "nx2": 0.1, "ny2": 0.5, "ms": 120, "who": "you"})
        self.assertEqual(["input", "swipe", "108", "2160", "108", "1200", "120"],
                         self.adb.input_call("swipe", "108", "2160")[3:])

    def test_text_is_quoted_for_the_device_shell(self):
        self.post({"kind": "text", "text": "it's me"})
        # adb joins its arguments into one command line for the device's shell.
        self.assertEqual(["input", "text", "'it'\\''s%sme'"], self.adb.input_call("text")[3:])

    def test_text_beyond_ascii_is_refused(self):
        status, _, data = self.post({"kind": "text", "text": "Grüße"})
        self.assertEqual(400, status)
        self.assertIn("ASCII", json.loads(data)["error"])

    def test_keys_by_name_and_by_code(self):
        self.post({"kind": "key", "key": "back"})
        self.adb.input_call("keyevent", "4")
        self.post({"kind": "key", "key": "KEYCODE_ENTER"})
        self.adb.input_call("keyevent", "66")
        self.post({"kind": "key", "key": "82"})
        self.adb.input_call("keyevent", "82")

    def test_unknown_key_is_refused(self):
        status, _, data = self.post({"kind": "key", "key": "FLY"})
        self.assertEqual(400, status)
        self.assertIn("unknown key", json.loads(data)["error"])

    def test_note_shows_and_clears(self):
        self.post({"kind": "note", "text": "Opening the settings", "agent": "Claude"})
        state = json.loads(self.request("GET", "/state")[2])
        self.assertEqual(("Opening the settings", "Claude"), (state["note"], state["note_agent"]))
        self.post({"kind": "note", "text": ""})
        self.assertEqual("", json.loads(self.request("GET", "/state")[2])["note"])

    def test_unknown_input_is_refused(self):
        status, _, data = self.post({"kind": "dance"})
        self.assertEqual(400, status)
        self.assertIn("dance", json.loads(data)["error"])

    def test_command_line_sends_to_the_running_view(self):
        result = subprocess.run([sys.executable, SCRIPT, "--port", str(self.port), "tap", "10", "20"],
                                capture_output=True, text=True, timeout=30)
        self.assertEqual(0, result.returncode, result.stderr)
        self.adb.input_call("tap", "10", "20")

    def test_command_line_taps_by_text(self):
        result = subprocess.run([sys.executable, SCRIPT, "--port", str(self.port), "tap", "--text", "send"],
                                capture_output=True, text=True, timeout=30)
        self.assertEqual(0, result.returncode, result.stderr)
        self.adb.input_call("tap", "200", "300")

    def test_a_second_view_cannot_take_the_port(self):
        # Windows lets a second socket bind a listening port when SO_REUSEADDR is set.
        with self.assertRaises(OSError):
            view.View(port=self.port, video=False)

    def test_listens_on_loopback_only(self):
        self.assertEqual("127.0.0.1", self.view.server.server_address[0])


class TurnTest(unittest.TestCase):
    def setUp(self):
        self.adb = FakeAdb()

    def tearDown(self):
        self.adb.close()

    def test_a_turned_screen_swaps_the_size(self):
        device = view.Device("emulator-5554")
        screen = view.Screen(device, video=False)
        os.environ["FAKE_ADB_PNG_SIZE"] = "2400x1080"
        screen.capture()
        self.assertEqual((2400, 1080), (device.width, device.height))
        self.assertTrue(screen.turned)


class MotionTest(unittest.TestCase):
    """Video frames show only in motion; a lone frame (often outdated) waits for a still picture."""

    def setUp(self):
        self.adb = FakeAdb()
        self.screen = view.Screen(view.Device("emulator-5554"), video=False)

    def tearDown(self):
        self.adb.close()

    def test_a_lone_frame_is_not_shown(self):
        before = self.screen.number
        self.screen.video_frame(b"\xff\xd8a\xff\xd9", 100.0)
        self.assertEqual(before, self.screen.number)
        self.assertEqual(0, self.screen.settled)

    def test_frames_in_quick_succession_are_shown(self):
        self.screen.video_frame(b"\xff\xd8a\xff\xd9", 100.0)
        self.screen.video_frame(b"\xff\xd8b\xff\xd9", 100.0 + view.MOTION_GAP / 2)
        self.assertEqual((b"\xff\xd8b\xff\xd9", "image/jpeg"), (self.screen.frame, self.screen.frame_type))

    def test_a_pause_ends_the_motion(self):
        self.screen.video_frame(b"\xff\xd8a\xff\xd9", 100.0)
        self.screen.video_frame(b"\xff\xd8b\xff\xd9", 100.1)
        number = self.screen.number
        self.screen.video_frame(b"\xff\xd8c\xff\xd9", 100.1 + view.MOTION_GAP * 2)
        self.assertEqual(number, self.screen.number)


class PickSerialTest(unittest.TestCase):
    def setUp(self):
        self.adb = FakeAdb()

    def tearDown(self):
        self.adb.close()

    def test_asked_for_serial_wins(self):
        self.assertEqual("R3CX", adb.pick_serial("R3CX"))

    def test_android_serial_counts_as_asked(self):
        os.environ["ANDROID_SERIAL"] = "ABCD"
        self.assertEqual("ABCD", adb.pick_serial())

    def test_running_emulator_comes_before_a_phone(self):
        os.environ["FAKE_ADB_DEVICES"] = "R3CX,emulator-5556"
        self.assertEqual("emulator-5556", adb.pick_serial())

    def test_the_only_device(self):
        os.environ["FAKE_ADB_DEVICES"] = "R3CX"
        self.assertEqual("R3CX", adb.pick_serial())

    def test_two_phones_need_a_choice(self):
        os.environ["FAKE_ADB_DEVICES"] = "R3CX,ABCD"
        with self.assertRaises(adb.AdbError) as raised:
            adb.pick_serial()
        self.assertIn("--serial", str(raised.exception))

    def test_adb_from_the_environment(self):
        self.assertEqual(sys.executable, adb.adb_command()[0])


class DeviceToolsTest(unittest.TestCase):
    def setUp(self):
        self.adb = FakeAdb()
        self.elements = device_tools.dump_ui("emulator-5554")

    def tearDown(self):
        self.adb.close()

    def test_dump_reads_every_node(self):
        self.assertEqual(5, len(self.elements))
        send = self.elements[1]
        self.assertEqual(("Send", "send", "Button", (200, 300)), (send.text, send.id, send.cls, send.center))
        self.assertIn("clickable", send.flags)

    def test_describe_lists_what_can_be_acted_on(self):
        text = device_tools.describe_ui("emulator-5554", self.elements)
        self.assertIn("Foreground: com.example/.MainActivity", text)
        self.assertIn("[1] Button 'Send' id=send at (200,300) clickable", text)
        self.assertIn("EditText id=name at (540,550) editable clickable focused", text)
        self.assertNotIn("FrameLayout", text)

    def test_find_prefers_an_exact_match(self):
        self.assertEqual("Send", device_tools.find(self.elements, "send").text)
        self.assertEqual("Send later", device_tools.find(self.elements, "later").desc)
        self.assertEqual("name", device_tools.find(self.elements, "name").id)
        self.assertIsNone(device_tools.find(self.elements, "nowhere"))

    def test_logcat_of_one_app_from_a_level(self):
        out = device_tools.logcat("emulator-5554", 50, "com.example", "warn", "boom")
        self.assertEqual("12-16 13:00:01.000 E/Example( 1234): boom", out)
        self.adb.wait_for(lambda c: c[2:3] == ["logcat"] and "--pid=1234" in c and "*:W" in c and "50" in c)

    def test_logcat_of_an_app_that_does_not_run(self):
        with self.assertRaises(adb.AdbError):
            device_tools.logcat("emulator-5554", package="org.sleeping")

    def test_launch_finds_the_launcher_activity(self):
        self.assertEqual("Started com.example/.MainActivity", device_tools.launch("emulator-5554", "com.example"))
        self.adb.wait_for(lambda c: c[2:5] == ["shell", "am", "start"] and c[-1] == "com.example/.MainActivity")
        with self.assertRaises(adb.AdbError):
            device_tools.launch("emulator-5554", "org.missing")

    def test_install(self):
        with tempfile.NamedTemporaryFile(suffix=".apk", delete=False) as apk:
            path = apk.name
        try:
            self.assertIn("Success", device_tools.install("emulator-5554", path))
        finally:
            os.remove(path)
        with self.assertRaises(adb.AdbError):
            device_tools.install("emulator-5554", path)

    def test_apps(self):
        self.assertEqual(["com.example"], device_tools.apps("emulator-5554", "example"))

    def test_sms_keeps_its_text_together_and_says_it_is_an_ais(self):
        result = device_tools.emulator_action("emulator-5554", "sms", number="5551234", text="Hi there")
        self.adb.wait_for(lambda c: c[2:] == ["emu", "sms", "send", "5551234", "[AI agent] Hi there"])
        self.assertIn("[AI agent] Hi there", result)
        # Marked once, not twice.
        device_tools.emulator_action("emulator-5554", "sms", number="5551234", text="[AI agent] again")
        self.adb.wait_for(lambda c: c[2:] == ["emu", "sms", "send", "5551234", "[AI agent] again"])

    def test_fake_calls_and_messages_come_from_a_fictional_number(self):
        self.assertIn("5550100", device_tools.emulator_action("emulator-5554", "call"))
        device_tools.emulator_action("emulator-5554", "sms", text="hi")
        self.adb.wait_for(lambda c: c[2:] == ["emu", "sms", "send", "5550100", "[AI agent] hi"])

    def test_emulator_actions_need_their_values_and_an_emulator(self):
        with self.assertRaises(adb.AdbError) as raised:
            device_tools.emulator_action("emulator-5554", "sms")
        self.assertIn("text", str(raised.exception))
        with self.assertRaises(adb.AdbError):
            device_tools.emulator_action("R3CX", "rotate")
        self.assertEqual("Done", device_tools.emulator_action("emulator-5554", "fingerprint"))
        self.adb.wait_for(lambda c: c[2:] == ["emu", "finger", "touch", "1"])


class McpTest(unittest.TestCase):
    """The MCP server as Claude Code runs it: a process speaking JSON-RPC on stdin and stdout."""

    def setUp(self):
        self.adb = FakeAdb()
        self.process = subprocess.Popen([sys.executable, SCRIPT, "--port", "0", "--screencap", "mcp"],
                                        stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        self.next_id = 0

    def tearDown(self):
        self.process.stdin.close()
        self.process.wait(10)
        self.process.stdout.close()
        self.process.stderr.close()
        self.adb.close()

    def call(self, method, params=None):
        self.next_id += 1
        message = {"jsonrpc": "2.0", "id": self.next_id, "method": method, "params": params or {}}
        self.process.stdin.write(json.dumps(message).encode() + b"\n")
        self.process.stdin.flush()
        answer = json.loads(self.process.stdout.readline())
        self.assertEqual(self.next_id, answer["id"])
        return answer

    def tool(self, name, **arguments):
        return self.call("tools/call", {"name": name, "arguments": arguments})["result"]

    def text(self, result):
        return "\n".join(c["text"] for c in result["content"] if c["type"] == "text")

    def test_handshake_and_tools(self):
        init = self.call("initialize", {"protocolVersion": "2025-06-18", "capabilities": {},
                                        "clientInfo": {"name": "test", "version": "1"}})["result"]
        self.assertEqual("2025-06-18", init["protocolVersion"])
        self.assertIn("open_screen", init["instructions"])
        self.assertIn("never send a\nmessage", init["instructions"])
        # A notification gets no answer; the next request's answer must be the next line.
        self.process.stdin.write(b'{"jsonrpc": "2.0", "method": "notifications/initialized"}\n')
        names = {t["name"] for t in self.call("tools/list")["result"]["tools"]}
        self.assertTrue({"open_screen", "screenshot", "get_ui", "tap", "swipe", "type_text", "press_key",
                         "note", "install_apk", "launch_app", "logcat", "emulator_action"} <= names)
        self.assertIn("error", self.call("resources/list"))

    def test_open_screen_serves_the_view(self):
        text = self.text(self.tool("open_screen"))
        self.assertIn("Fake Phone (emulator-5554, 1080x2400 pixels) at http://localhost:", text)
        port = int(text.split("http://localhost:")[1].split()[0])
        connection = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
        connection.request("GET", "/state")
        self.assertEqual("emulator-5554", json.loads(connection.getresponse().read())["serial"])
        connection.close()

    def test_tap_by_text_waits_until_done(self):
        self.assertEqual("Tapped 'Send' at (200,300)", self.text(self.tool("tap", text="Send")))
        # The answer came after the tap: it is in the log already.
        self.assertIn(["-s", "emulator-5554", "shell", "input", "tap", "200", "300"], self.adb.calls())

    def test_tap_by_ref_after_get_ui(self):
        self.assertIn("[4] ImageButton 'Send later'", self.text(self.tool("get_ui")))
        self.assertIn("(450,250)", self.text(self.tool("tap", ref=4)))
        self.assertTrue(self.tool("tap", ref=99)["isError"])

    def test_claude_is_named_on_the_page(self):
        self.call("initialize", {"protocolVersion": "2025-06-18", "capabilities": {},
                                 "clientInfo": {"name": "claude-code", "version": "2"}})
        port = int(self.text(self.tool("open_screen")).split("http://localhost:")[1].split()[0])
        self.tool("tap", x=5, y=6)
        connection = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
        connection.request("GET", "/state")
        events = json.loads(connection.getresponse().read())["events"]
        connection.close()
        self.assertEqual(("agent", "Claude"), (events[-1]["who"], events[-1]["agent"]))

    def test_typing_on_a_phone_warns_about_sending(self):
        os.environ["FAKE_ADB_DEVICES"] = "R3CX"
        self.tool("open_screen", serial="R3CX")
        self.assertIn("real phone", self.text(self.tool("type_text", text="hi")))

    def test_screenshot_is_an_image(self):
        content = self.tool("screenshot")["content"]
        self.assertEqual("image", content[0]["type"])
        self.assertIn("1080x2400", content[1]["text"])

    def test_swipe_up_scrolls(self):
        self.tool("swipe", direction="up")
        call = self.adb.input_call("swipe")
        self.assertGreater(int(call[6]), int(call[8]))  # the finger moves up

    def test_type_clear_and_submit(self):
        self.tool("type_text", text="hi", clear=True, submit=True)
        calls = self.adb.calls()
        clear = calls.index(next(c for c in calls if c[4:6] == ["keyevent", "123"]))
        typed = calls.index(["-s", "emulator-5554", "shell", "input", "text", "'hi'"])
        enter = calls.index(["-s", "emulator-5554", "shell", "input", "keyevent", "66"])
        self.assertLess(clear, typed)
        self.assertLess(typed, enter)

    def test_errors_are_tool_errors(self):
        result = self.tool("type_text", text="Grüße")
        self.assertTrue(result["isError"])
        self.assertIn("ASCII", self.text(result))
        self.assertTrue(self.tool("tap", text="nowhere")["isError"])
        self.assertTrue(self.tool("emulator_action", action="sms")["isError"])

    def test_app_and_log_tools(self):
        self.assertIn("com.example", self.text(self.tool("list_apps")))
        self.assertIn("Started com.example/.MainActivity", self.text(self.tool("launch_app", app="com.example")))
        self.assertIn("boom", self.text(self.tool("logcat", package="com.example", level="E")))
        self.assertIn("Done", self.text(self.tool("emulator_action", action="sms", number="1", text="hi")))


class RemoteViewTest(unittest.TestCase):
    """With a view already serving the device, the MCP session sends its input there."""

    def setUp(self):
        self.adb = FakeAdb()
        self.view = view.View(port=0, video=False)
        self.view.show("emulator-5554")

    def tearDown(self):
        self.view.close()
        self.adb.close()

    def test_input_goes_to_the_running_view(self):
        session = mcp.Session(port=self.view.port, video=False)
        text = session.open_screen()
        self.assertIn(f"http://localhost:{self.view.port}", text)
        self.assertIsNone(session.view)
        session.tap(x=7, y=9)
        self.assertIn(["-s", "emulator-5554", "shell", "input", "tap", "7", "9"], self.adb.calls())
        events = self.view.state.snapshot()["events"]
        self.assertEqual("agent", events[-1]["who"])


class McpFramingTest(unittest.TestCase):
    def test_garbage_gets_a_parse_error(self):
        out = io.BytesIO()
        mcp.serve(port=0, video=False, stdin=io.BytesIO(b"not json\n\n"), stdout=out)
        self.assertEqual(-32700, json.loads(out.getvalue())["error"]["code"])


if __name__ == "__main__":
    unittest.main()
