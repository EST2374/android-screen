# android-screen

Watch Claude test your Android app. This [Claude Code](https://claude.com/claude-code) plugin
shows the screen of an Android emulator or phone live in the browser pane of the Claude desktop
app, right beside the conversation, and gives Claude the tools to drive it.

<p align="center">
  <img src="docs/demo.gif" width="480" alt="The browser pane shows an Android emulator. Through the MCP tools, Claude opens the kpui Gallery, reads the screen's elements, taps + three times, taps Light by its text, types a name, scrolls, fills in a form and fakes an SMS that arrives as [AI agent] from 555-0100; each tap shows as a green ring labelled Claude · AI, and a caption at the bottom names the step.">
</p>

- **See what Claude does.** Claude's taps and swipes show as green rings labelled
  "Claude · AI", and a caption over the screen says which step it is on.
- **Tools for the agent (MCP).** Screenshots, the screen's elements, tap by text, swipe, type,
  keys, install and start apps, logcat, and emulator events: fingerprint, incoming calls, SMS,
  rotation, location, battery and snapshots.
- **Always marked as AI.** Input from an agent is labelled as an AI's on the page, fake SMS
  start with `[AI agent]` and come from the fictional 555-0100, and on a real phone Claude is
  told to send nothing without your yes.
- **Live picture.** Smooth video while something moves, the exact screen once it rests.
- **Join in.** Click, drag, scroll and type in the pane; it goes to the device (your taps show
  as blue rings).
- **No window needed.** With `--emulator` it boots an emulator without a window of its own; the
  pane is its screen.
- **Nothing to set up.** Python, standard library only. It needs `adb` (found on the path or
  in the Android SDK), and ffmpeg for the video (without it, a few still pictures a second).
  Tested on Linux with an emulator; the tests run on Linux, macOS and Windows. Reports from
  macOS and Windows welcome.

## Install

In Claude Code (the desktop app's Code tab or the CLI), two commands, one after the other:

```
/plugin marketplace add EST2374/android-screen
```

```
/plugin install android-screen@android-screen
```

Where `/plugin` asks for a marketplace source, enter just `EST2374/android-screen`.

You need the Android SDK platform-tools (`adb`; found in Android Studio's SDK folder when it is
not on the path), Python 3.10 or newer as `python3`, and ideally `ffmpeg`. An emulator is any
AVD from Android Studio's Device Manager.

**Windows:** Python from the Microsoft Store provides `python3`. With the python.org installer
there is only `python` and `py`; add the MCP server by hand then:

```
claude mcp add android-screen -- py "C:\path\to\android-screen\scripts\screen_view.py" mcp
```

On Windows on ARM, use a phone over USB if no emulator runs there; adb itself works.

## Use

Ask Claude to test something on Android, or say "show me the emulator". Claude calls the
plugin's `open_screen` tool and opens the address it returns in the browser pane. From then on,
everything Claude does on the device shows there.

| Tool | What it does |
| --- | --- |
| `open_screen`, `list_devices` | show a device (or boot an emulator without a window), list devices and emulators |
| `screenshot`, `get_ui` | the screen as an image; its elements with text, id, position and state |
| `tap`, `long_press`, `swipe`, `type_text`, `press_key` | input, by element text, by ref from `get_ui`, or at a position |
| `note` | a caption over the screen saying what Claude is doing |
| `install_apk`, `launch_app`, `stop_app`, `list_apps` | apps (installs keep their data) |
| `logcat` | the newest log lines, by app, level and text |
| `emulator_action` | fingerprint, incoming call, SMS, rotate, location, battery, snapshots |

You can also open the view yourself with a `.claude/launch.json` entry; the MCP server then sends
its input through it:

```json
{
  "version": "0.0.1",
  "configurations": [
    {
      "name": "android-screen",
      "runtimeExecutable": "python3",
      "runtimeArgs": ["/path/to/android-screen/scripts/screen_view.py", "--emulator"],
      "port": 7350
    }
  ]
}
```

Without the desktop app, run the script and open <http://localhost:7350> in any browser:

```bash
python3 scripts/screen_view.py --emulator            # first AVD, no window, if none runs
python3 scripts/screen_view.py --serial R3CX80FJNNJ  # a particular phone
```

The same tools work from the shell, for other agents and scripts; input sent this way is
marked on the page as an AI agent's:

```bash
python3 scripts/screen_view.py tap 540 1200          # device pixels
python3 scripts/screen_view.py tap --text "Send"     # the element showing this text
python3 scripts/screen_view.py swipe 540 1800 540 600 300
python3 scripts/screen_view.py text "hello"
python3 scripts/screen_view.py key BACK
python3 scripts/screen_view.py note "Opening the settings"
python3 scripts/screen_view.py ui                    # the screen's elements
python3 scripts/screen_view.py logcat --package com.example.app --level E
python3 scripts/screen_view.py emu sms --text "Hi"   # arrives as "[AI agent] Hi"
```

Other MCP clients (Codex, Cursor, ...) can run the server too:
`python3 /path/to/android-screen/scripts/screen_view.py mcp`.

## Works with mobile-mcp

[mobile-mcp](https://github.com/mobile-next/mobile-mcp) drives Android and iOS devices too.
Both talk to the device through adb, so they run side by side; every change shows in the pane,
and the rings appear for input sent through android-screen itself.

## Compared with other tools

- **[scrcpy](https://github.com/Genymobile/scrcpy)** mirrors a device into a desktop window
  for you. android-screen lives inside Claude's pane, marks what the agent does and needs no
  install beyond `adb`.
- **mobile-mcp and Oh My Android** give agents tools for devices; android-screen has the same
  kind of tools and adds the live view in Claude's pane, with the agent's steps marked.
- **Other Claude plugins for Android screens** exist, mostly built on Node.js or Go, some for
  macOS only. android-screen needs nothing but Python's standard library, marks the agent's
  steps as an AI's, and comes with tests that run without a device on three systems.
- **The desktop app's own simulator panel** covers iOS. If Anthropic adds one for Android, use
  that; until then, this fills the gap.

## Privacy

The server listens on `127.0.0.1` only and records nothing while no page is open. A phone's
screen shows its owner's notifications and messages: Claude mirrors a phone only when you ask
for it, and prefers an emulator. On a phone, Claude is told never to send a message, call,
post, buy or delete without your yes in the chat; what it types there goes out under your
name.

## Limits

- Android only, for now. iOS simulators (`xcrun simctl io booted`) would fit the same page;
  contributions welcome.
- `text` types ASCII (it uses `adb shell input text`). Type other characters on the device's
  own keyboard in the pane.
- `get_ui` sees what apps tell Android's accessibility service. Apps that draw on a canvas
  without it show few elements; Claude falls back to screenshots and positions there.
- `emulator_action` needs an emulator: a phone has no console for fake calls or SMS.

## Contributing

Issues and pull requests are welcome, from people and from coding agents.
[AGENTS.md](AGENTS.md) is the briefing for both: how the script is built, how to test it
without a device, and how to check it on an emulator.

## License

Apache License 2.0, see [LICENSE](LICENSE).
