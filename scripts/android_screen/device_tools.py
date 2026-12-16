"""What an agent needs besides the picture: the screen's elements, apps, logs and the emulator."""

import os
import re
import shutil
import subprocess
import xml.etree.ElementTree as ET

from . import adb


class Element:
    """One element of the screen, from the accessibility tree that uiautomator dumps."""

    def __init__(self, ref, node):
        self.ref = ref
        self.text = node.get("text", "")
        self.desc = node.get("content-desc", "")
        self.id = node.get("resource-id", "").split(":id/")[-1]
        self.cls = node.get("class", "").rsplit(".", 1)[-1]
        self.package = node.get("package", "")
        numbers = [int(n) for n in re.findall(r"-?\d+", node.get("bounds", ""))]
        self.bounds = tuple(numbers) if len(numbers) == 4 else (0, 0, 0, 0)
        self.flags = [name for name in ("clickable", "long-clickable", "scrollable", "checkable",
                                        "checked", "focused", "selected") if node.get(name) == "true"]
        if node.get("enabled") == "false":
            self.flags.append("disabled")
        if node.get("password") == "true":
            self.flags.append("password")
        self.editable = self.cls in ("EditText", "AutoCompleteTextView") or "Edit" in self.cls

    @property
    def center(self):
        x1, y1, x2, y2 = self.bounds
        return (x1 + x2) // 2, (y1 + y2) // 2

    @property
    def label(self):
        return self.text or self.desc

    def worth_listing(self):
        x1, y1, x2, y2 = self.bounds
        if x2 <= x1 or y2 <= y1:
            return False
        return bool(self.label or self.editable or set(self.flags) & {"clickable", "scrollable", "checkable"})

    def line(self):
        parts = [f"[{self.ref}]", self.cls or "View"]
        if self.label:
            parts.append(repr(self.label[:80]))
        if self.desc and self.text and self.desc != self.text:
            parts.append(f"desc={self.desc[:60]!r}")
        if self.id:
            parts.append(f"id={self.id}")
        x, y = self.center
        parts.append(f"at ({x},{y})")
        if self.editable:
            parts.append("editable")
        parts += self.flags
        return " ".join(parts)


def dump_ui(serial):
    """The screen's elements now, every node of the tree, numbered in document order."""
    out = adb.run(serial, "exec-out", "uiautomator", "dump", "/dev/tty", timeout=30, text=True).stdout
    start, end = out.find("<?xml"), out.rfind("</hierarchy>")
    if start < 0 or end < 0:
        # Some devices cannot write to /dev/tty: through a file instead.
        adb.shell(serial, "uiautomator", "dump", "/sdcard/android-screen-ui.xml")
        out = adb.run(serial, "exec-out", "cat", "/sdcard/android-screen-ui.xml", text=True).stdout
        adb.shell(serial, "rm", "-f", "/sdcard/android-screen-ui.xml")
        start, end = out.find("<?xml"), out.rfind("</hierarchy>")
        if start < 0 or end < 0:
            raise adb.AdbError("uiautomator returned no tree (the screen may be secure, or an "
                               "animation was still running); try again")
    root = ET.fromstring(out[start:end + len("</hierarchy>")])
    return [Element(n, node) for n, node in enumerate(root.iter("node"))]


def foreground(serial):
    """The activity in front, as package/activity."""
    out = adb.shell(serial, "dumpsys", "activity", "activities")
    for line in out.splitlines():
        if "topResumedActivity" in line or "mResumedActivity" in line:
            match = re.search(r"\s([\w.]+/[\w.$]+)", line)
            if match:
                return match.group(1)
    return "unknown"


def describe_ui(serial, elements):
    """The elements worth acting on, one line each, under the app in front."""
    shown = [e for e in elements if e.worth_listing()]
    lines = [f"Foreground: {foreground(serial)}. {len(shown)} elements; tap one by ref, by text "
             "or at its position (device pixels)."]
    lines += [e.line() for e in shown]
    if len(shown) < 3:
        lines.append("Few elements: the app may draw on a canvas without telling the accessibility "
                     "service what is there (games, Flutter without semantics, some custom UI "
                     "toolkits). Take a screenshot and tap at positions instead.")
    return "\n".join(lines)


def find(elements, text):
    """
    The element a person would mean by `text`: equal text or description first, then one that
    contains it, then its id; among several, an actionable one, then the first.
    """
    wanted = text.strip().lower()
    visible = [e for e in elements if e.bounds[2] > e.bounds[0] and e.bounds[3] > e.bounds[1]]
    for match in (lambda e: e.text.lower() == wanted or e.desc.lower() == wanted,
                  lambda e: wanted in e.text.lower() or wanted in e.desc.lower(),
                  lambda e: e.id.lower() == wanted):
        found = [e for e in visible if match(e)]
        if found:
            actionable = [e for e in found if "clickable" in e.flags or e.editable]
            return (actionable or found)[0]
    return None


def screenshot(serial, max_width=720):
    """
    The screen as an image for an agent: a JPEG at most max_width wide when ffmpeg is there (a
    full-size PNG is megabytes), else the PNG. Returns (data, mime type, scale from device pixels).
    """
    png = adb.run(serial, "exec-out", "screencap", "-p", timeout=20).stdout
    if not png.startswith(b"\x89PNG"):
        raise adb.AdbError("screencap returned no picture (a secure screen shows black or nothing)")
    width = int.from_bytes(png[16:20], "big")
    if shutil.which("ffmpeg") and width > max_width:
        scaled = subprocess.run(
            ["ffmpeg", "-loglevel", "error", "-i", "pipe:0", "-vf", f"scale={max_width}:-2",
             "-f", "image2pipe", "-vcodec", "mjpeg", "-q:v", "5", "pipe:1"],
            input=png, capture_output=True, timeout=20).stdout
        if scaled.startswith(b"\xff\xd8"):
            return scaled, "image/jpeg", max_width / width
    return png, "image/png", 1.0


def install(serial, path):
    if not os.path.isfile(path):
        raise adb.AdbError(f"No such file: {path}")
    result = adb.run(serial, "install", "-r", path, timeout=600, text=True)
    output = (result.stdout + result.stderr).strip()
    if "Success" not in output:
        raise adb.AdbError(f"Install failed: {output[-500:]}")
    return output


def launch(serial, app):
    """Starts an app by package (its launcher activity) or by package/activity."""
    component = app
    if "/" not in app:
        out = adb.shell(serial, "cmd", "package", "resolve-activity", "--brief",
                        "-a", "android.intent.action.MAIN", "-c", "android.intent.category.LAUNCHER", app)
        lines = [line.strip() for line in out.splitlines() if "/" in line]
        if not lines:
            raise adb.AdbError(f"{app} has no launcher activity, or is not installed")
        component = lines[-1]
    out = adb.shell(serial, "am", "start", "-W", "-n", component)
    if "Error" in out:
        raise adb.AdbError(out.strip())
    return f"Started {component}"


def stop(serial, package):
    adb.shell(serial, "am", "force-stop", package)
    return f"Stopped {package}"


def apps(serial, contains=""):
    """Installed packages beyond the system's, optionally those containing a text."""
    out = adb.shell(serial, "pm", "list", "packages", "-3")
    names = sorted(line.split(":", 1)[1].strip() for line in out.splitlines() if ":" in line)
    return [n for n in names if contains.lower() in n.lower()]


LEVELS = {"V", "D", "I", "W", "E", "F"}


def logcat(serial, lines=200, package="", level="", contains=""):
    """The newest log lines, optionally of one app's process, from a level up, or containing a text."""
    args = ["logcat", "-d", "-v", "time", "-t", str(max(1, min(int(lines), 5000)))]
    if package:
        pid = adb.shell(serial, "pidof", "-s", package).strip()
        if not pid:
            raise adb.AdbError(f"{package} is not running; start it first, or leave out the package")
        args.append(f"--pid={pid}")
    if level:
        level = level.upper()[:1]
        if level not in LEVELS:
            raise adb.AdbError("level is one of V, D, I, W, E, F")
        args.append(f"*:{level}")
    out = adb.run(serial, *args, timeout=30, text=True).stdout
    if contains:
        out = "\n".join(line for line in out.splitlines() if contains.lower() in line.lower())
    return out.strip() or "(no log lines)"


# Fake calls and messages come from this number unless one is given: 555-01xx is reserved for
# fiction in North America, so it never belongs to a real person.
TEST_NUMBER = "5550100"
# Put before every fake SMS, so nobody takes an agent's test message for a real one.
AI_MARK = "[AI agent] "

# Emulator actions, as `adb emu` console commands; each names what it needs.
EMULATOR_ACTIONS = {
    "fingerprint": ("finger touch {finger}", "touches the fingerprint sensor (finger 1-10, as enrolled)"),
    "call": ("gsm call {number}", "an incoming call from number"),
    "accept_call": ("gsm accept {number}", "the call from number is answered"),
    "end_call": ("gsm cancel {number}", "the call from number ends"),
    "sms": ("sms send {number} {text}", "an SMS from number with text, marked as from an AI agent"),
    "rotate": ("rotate", "turns the screen by 90 degrees"),
    "location": ("geo fix {longitude} {latitude}", "sets the GPS position"),
    "battery": ("power capacity {level}", "sets the battery level (0-100)"),
    "charger": ("power ac {state}", "plugs the charger in or out (state on or off)"),
    "snapshot_save": ("avd snapshot save {name}", "saves the emulator's state under name"),
    "snapshot_load": ("avd snapshot load {name}", "goes back to a saved state"),
    "snapshot_list": ("avd snapshot list", "lists the saved states"),
    "snapshot_delete": ("avd snapshot delete {name}", "deletes a saved state"),
}


def emulator_action(serial, action, **values):
    """Runs one of EMULATOR_ACTIONS on an emulator; phones have no console."""
    if not adb.is_emulator(serial):
        raise adb.AdbError(f"{serial} is not an emulator: these actions need the emulator's console")
    if action not in EMULATOR_ACTIONS:
        raise adb.AdbError(f"Unknown action {action!r}; one of {', '.join(EMULATOR_ACTIONS)}")
    template = EMULATOR_ACTIONS[action][0]
    defaults = {"finger": 1, "state": "on", "number": TEST_NUMBER}
    try:
        command = template.format(**{**defaults, **{k: v for k, v in values.items() if v not in (None, "")}})
    except KeyError as missing:
        raise adb.AdbError(f"{action} needs {missing.args[0]}") from None
    words = command.split(" ")
    if action == "sms":
        # The text stays one argument, spaces and all, and always says it is an agent's.
        text = str(values["text"])
        words = words[:3] + [text if text.startswith(AI_MARK) else AI_MARK + text]
    out = adb.run(serial, "emu", *words, timeout=60, text=True)
    text = (out.stdout + out.stderr).strip()
    if text.startswith("KO") or "unknown command" in text.lower():
        raise adb.AdbError(text)
    result = text.replace("OK", "").strip() or "Done"
    if action == "sms":
        result += f" (sent from {words[2]} as {words[3]!r})"
    elif action == "call":
        result += f" (incoming call from {words[2]})"
    return result
