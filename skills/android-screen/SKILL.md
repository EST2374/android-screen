---
name: android-screen
description: Show the screen of an Android emulator or phone live in the Claude desktop app's browser pane and drive it - screenshots, the screen's elements, tap by text, swipe, type, keys, install and start apps, logcat, and emulator events (fingerprint, calls, SMS, rotation, snapshots) - so the user watches while you test an Android app. Use before testing on an Android device or emulator, when the user wants to see or watch the emulator or phone, or asks for an emulator beside the chat.
---

# A live Android screen beside the chat

The plugin's MCP server `android-screen` (`${CLAUDE_PLUGIN_ROOT}/scripts/screen_view.py mcp`,
Python standard library; needs `adb`, and `ffmpeg` for a smooth picture) drives the device and
serves its screen live as a web page. Everything you do through it shows there, marked as an AI
agent's input, so the user can tell what you did from what they did.

## Open it

1. **Pick the device.** `list_devices` shows what adb knows and the emulators that could be
   started. Prefer an emulator: a phone's screen shows its owner's messages, so use a phone only
   when the user asks for it.
2. **`open_screen`** (with `serial`, or `emulator` to start one without a window when none
   runs; `"first"` for the first one). It returns the page's address, normally
   `http://localhost:7350`.
3. **Show it.** In the Claude desktop app, call `preview_start` with that `url`: the browser pane
   shows the screen. Elsewhere tell the user to open the address in a browser. Tell them they
   can tap, drag, scroll and type there too.

## Test so the user can follow

- Before each step, say what you are doing in one short line with `note`; clear it with an empty
  text when done. It shows over the screen as "Claude · AI".
- Find what to tap with `get_ui` (the elements with text, id, position and state, numbered) and
  tap by `text` or `ref` rather than by position. Apps that draw on a canvas (games, some custom
  toolkits) show few elements: take a `screenshot` and tap at positions (device pixels; the
  screenshot says how it is scaled).
- `type_text` types ASCII into the focused field (`clear`, `submit`); `press_key` presses BACK,
  HOME, ENTER, ...; `swipe` with a `direction` scrolls (the finger's direction: `up` scrolls
  down a list); `long_press` holds.
- `install_apk` keeps the app's data (never uninstall or clear data unless asked); `launch_app`
  takes a package; `logcat` with `package` and `level: "E"` shows the crash after a failure.
- On an emulator, `emulator_action` fakes the world: `fingerprint`, `call`, `sms`, `rotate`,
  `location`, `battery`, and `snapshot_save` / `snapshot_load` to go back to a known state.
  Fake calls and SMS come from 555-0100 (a fictional number) and every fake SMS starts with
  `[AI agent]`, so no one takes it for a real message.
- The user may tap at the same time (blue rings). Take a fresh look before each step, and stop
  and ask when the screen shows something you did not expect.

## A real phone

What you type and send on a phone goes out under its owner's name. Never send a message, call,
post, buy, or delete anything there without the user's yes in the chat; filling in a field to
test it is fine, pressing Send is not.

## Without MCP

The same script works from the shell; input sent this way shows on the page too, as the
`--agent` named there ("AI agent" when not given).

```bash
python3 "${CLAUDE_PLUGIN_ROOT}/scripts/screen_view.py" --emulator &   # the view on port 7350
python3 "${CLAUDE_PLUGIN_ROOT}/scripts/screen_view.py" --agent Claude note "Opening the settings"
python3 "${CLAUDE_PLUGIN_ROOT}/scripts/screen_view.py" --agent Claude tap --text "Settings"
python3 "${CLAUDE_PLUGIN_ROOT}/scripts/screen_view.py" ui
python3 "${CLAUDE_PLUGIN_ROOT}/scripts/screen_view.py" screenshot -o shot.png
python3 "${CLAUDE_PLUGIN_ROOT}/scripts/screen_view.py" logcat --package com.example.app --level E
python3 "${CLAUDE_PLUGIN_ROOT}/scripts/screen_view.py" emu sms --text "Hello"
```

For the desktop app's pane, a `.claude/launch.json` configuration can start the view instead:
`"runtimeExecutable": "python3"`, `"runtimeArgs": ["<plugin path>/scripts/screen_view.py",
"--emulator"]`, `"port": 7350`. The MCP server then sends its input through that view.

## When it goes wrong

- "adb not found": install the SDK platform-tools, or set `ANDROID_HOME`;
  `ANDROID_SCREEN_ADB` can name adb directly.
- "Several devices attached": pass `serial`.
- `screencap` in the page's header instead of `video`: ffmpeg is missing, so the picture
  comes a few times a second. A black screen: the device sleeps; `press_key WAKEUP`.
- On Windows the plugin runs `python3`. Python from the Microsoft Store provides it; the
  python.org installer provides only `python` and `py`, and `python3` then opens the Store
  instead. There, add the server by hand:
  `claude mcp add android-screen -- py "<plugin path>\scripts\screen_view.py" mcp`.
- Port 7350 taken by something else: the view takes the next free port; use the address
  `open_screen` returns.
