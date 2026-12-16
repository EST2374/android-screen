"""adb and the emulator: where they are, which device to use, and starting an emulator."""

import json
import os
import shutil
import subprocess
import time


class AdbError(Exception):
    """Something the user can fix: no adb, no device, several devices, a failed command."""


def sdk_dirs():
    """Where the Android SDK may be: ANDROID_HOME, then where Android Studio puts it."""
    return [d for d in (
        os.environ.get("ANDROID_HOME"),
        os.environ.get("ANDROID_SDK_ROOT"),
        os.path.expanduser("~/Android/Sdk"),                               # Linux
        os.path.expanduser("~/Library/Android/sdk"),                       # macOS
        os.path.join(os.environ.get("LOCALAPPDATA", ""), "Android", "Sdk"),  # Windows
    ) if d]


def _sdk_program(folder, name):
    for sdk in sdk_dirs():
        for candidate in (name, name + ".exe"):
            path = os.path.join(sdk, folder, candidate)
            if os.path.isfile(path):
                return path
    return None


def adb_command():
    """
    The command that runs adb, as a list: ANDROID_SCREEN_ADB (a path, or a JSON list such as
    ["python", "fake_adb.py"] for tests), adb on the path, or the SDK's platform-tools, so that
    adb works on Windows and macOS where the SDK is rarely on the path.
    """
    configured = os.environ.get("ANDROID_SCREEN_ADB")
    if configured:
        return json.loads(configured) if configured.lstrip().startswith("[") else [configured]
    found = shutil.which("adb") or _sdk_program("platform-tools", "adb")
    if not found:
        raise AdbError("adb not found: install the Android SDK platform-tools, or set ANDROID_HOME")
    return [found]


def emulator_program():
    """The SDK's emulator program."""
    found = _sdk_program("emulator", "emulator") or shutil.which("emulator")
    if not found:
        raise AdbError("No Android emulator found: install it with Android Studio, or set ANDROID_HOME")
    return found


def run(serial, *args, timeout=30, text=False):
    """adb with the device chosen, as `adb -s <serial> ...`; serial None for adb itself."""
    command = adb_command() + (["-s", serial] if serial else []) + [str(a) for a in args]
    return subprocess.run(command, capture_output=True, timeout=timeout, text=text,
                          **({"encoding": "utf-8", "errors": "replace"} if text else {}))


def shell(serial, *args, timeout=30):
    """A command on the device, its output as text."""
    return run(serial, "shell", *args, timeout=timeout, text=True).stdout


def devices():
    """(serial, state, description) of every device adb knows, emulators first."""
    out = run(None, "devices", "-l", text=True).stdout
    found = []
    for line in out.splitlines()[1:]:
        parts = line.split()
        if len(parts) >= 2:
            found.append((parts[0], parts[1], " ".join(parts[2:])))
    return sorted(found, key=lambda d: not d[0].startswith("emulator-"))


def is_emulator(serial):
    return serial.startswith("emulator-")


def avds():
    """The emulators Android Studio has set up."""
    try:
        return subprocess.run([emulator_program(), "-list-avds"], capture_output=True, text=True,
                              timeout=30).stdout.split()
    except AdbError:
        return []


def start_emulator(avd="", timeout=240):
    """Starts an emulator without a window (the first one when avd is empty); its serial once booted."""
    if not avd:
        names = avds()
        if not names:
            raise AdbError("No emulator to start: make one in Android Studio's Device Manager")
        avd = names[0]
    before = {d[0] for d in devices()}
    detached = ({"creationflags": subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP}
                if os.name == "nt" else {"start_new_session": True})
    subprocess.Popen([emulator_program(), "-avd", avd, "-no-window", "-no-audio", "-no-boot-anim",
                      "-no-snapshot-save"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                     stdin=subprocess.DEVNULL, **detached)
    deadline = time.time() + timeout
    while time.time() < deadline:
        for serial, state, _ in devices():
            if is_emulator(serial) and state == "device" and serial not in before:
                if shell(serial, "getprop", "sys.boot_completed").strip() == "1":
                    return serial
        time.sleep(2)
    raise AdbError(f"The emulator {avd} did not boot within {timeout // 60} minutes")


def pick_serial(wanted=None, emulator=None):
    """
    The device to use: the one asked for (or ANDROID_SERIAL), a running emulator, an emulator
    started now when `emulator` is not None ("" for the first one), or the only device. A phone
    is never picked over a running emulator: its screen shows its owner's messages.
    """
    wanted = wanted or os.environ.get("ANDROID_SERIAL")
    if wanted:
        return wanted
    ready = [d[0] for d in devices() if d[1] == "device"]
    emulators = [s for s in ready if is_emulator(s)]
    if emulators:
        return emulators[0]
    if emulator is not None:
        return start_emulator(emulator)
    if len(ready) == 1:
        return ready[0]
    if not ready:
        raise AdbError("No device attached; start an emulator (--emulator, or open_screen with "
                       "emulator) or connect a phone with USB debugging on")
    raise AdbError(f"Several devices attached ({', '.join(ready)}); pick one with --serial")


def shell_quote(text):
    """Quotes text for the device's shell: adb joins its arguments into one command line there."""
    return "'" + text.replace("'", "'\\''") + "'"
