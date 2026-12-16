# android-screen

Watch Claude test your Android app. This [Claude Code](https://claude.com/claude-code) plugin
shows the screen of an Android emulator or phone live in the browser pane of the Claude desktop
app, right beside the conversation.

<p align="center">
  <img src="docs/demo.gif" width="480" alt="The browser pane shows an Android emulator. Claude taps a counter three times, switches the theme, types a name and scrolls; each tap shows as a green ring labelled Claude, and a caption at the bottom names the step.">
</p>

- **See what Claude does.** Claude's taps and swipes show as green rings labelled "Claude", and
  a caption over the screen says which step it is on.
- **Live picture.** Smooth video while something moves, the exact screen once it rests.
- **Join in.** Click, drag, scroll and type in the pane; it goes to the device (your taps show
  as blue rings).
- **No window needed.** With `--emulator` it boots an emulator without a window of its own; the
  pane is its screen.
- **Nothing to set up.** One Python script, standard library only. It needs `adb`, and
  ffmpeg for the video (without it, a few still pictures a second). Tested on Linux; macOS
  and Windows should work, reports welcome.

## Install

In Claude Code (the desktop app's Code tab or the CLI), two commands, one after the other:

```
/plugin marketplace add EST2374/android-screen
```

```
/plugin install android-screen@android-screen
```

Where `/plugin` asks for a marketplace source, enter just `EST2374/android-screen`.

You need `adb` on the path (Android SDK platform-tools), Python 3.10 or newer, and ideally
`ffmpeg`. An emulator is any AVD from Android Studio's Device Manager.

## Use

Ask Claude to test something on Android, or say "show me the emulator". The plugin's skill
tells Claude to add an `android-screen` entry to your project's `.claude/launch.json` and open
it in the browser pane. You can also add it yourself:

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

While it runs, input sent through it is marked on the page:

```bash
python3 scripts/screen_view.py tap 540 1200          # device pixels
python3 scripts/screen_view.py swipe 540 1800 540 600 300
python3 scripts/screen_view.py text "hello"
python3 scripts/screen_view.py key BACK
python3 scripts/screen_view.py note "Opening the settings"
```

## Works with mobile-mcp

[mobile-mcp](https://github.com/mobile-next/mobile-mcp) gives Claude tools to drive Android
and iOS devices (find elements, tap, swipe, launch apps). It has no live view for you; this
plugin is that view. Both talk to the device through adb, so they run side by side:

```bash
claude mcp add mobile-mcp -- npx -y @mobilenext/mobile-mcp@latest
```

Then ask Claude to open the Android screen and test with mobile-mcp. Every change shows in the
pane; the rings appear for input sent through android-screen itself.

## Compared with other tools

- **[scrcpy](https://github.com/Genymobile/scrcpy)** mirrors a device into a desktop window
  for you. android-screen lives inside Claude's pane, marks what the agent does and needs no
  install beyond `adb`.
- **Other Claude plugins for Android screens** exist, mostly built on Node.js or Go, some for
  macOS only. android-screen is a single dependency-free script, shows the agent's steps as
  rings and captions, and comes with tests that run without a device.
- **The desktop app's own simulator panel** covers iOS. If Anthropic adds one for Android, use
  that; until then, this fills the gap.

## Privacy

The server listens on `127.0.0.1` only and records nothing while no page is open. A phone's
screen shows its owner's notifications and messages: Claude mirrors a phone only when you ask
for it, and prefers an emulator.

## Limits

- Android only, for now. iOS simulators (`xcrun simctl io booted`) would fit the same page;
  contributions welcome.
- `text` types ASCII (it uses `adb shell input text`). Type other characters on the device's
  own keyboard in the pane.
- Rotation: the video keeps the size it started with; reload the page after rotating.

## Contributing

Issues and pull requests are welcome, from people and from coding agents.
[AGENTS.md](AGENTS.md) is the briefing for both: how the script is built, how to test it
without a device, and how to check it on an emulator.

## License

Apache License 2.0, see [LICENSE](LICENSE).
