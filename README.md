# android-screen

Watch Claude test your Android app. This [Claude Code](https://claude.com/claude-code) plugin
shows the screen of an Android emulator or phone live in the browser pane of the Claude desktop
app, right beside the conversation:

- **Live picture.** The device's own screen recording, decoded by ffmpeg: smooth while things
  move, sharp once they rest.
- **See what Claude does.** Claude's taps and swipes show as green rings labelled "Claude", and
  a caption over the screen says which step it is on.
- **Join in.** Click, drag, scroll and type in the pane; it goes to the device (your taps show
  as blue rings).
- **No window needed.** With `--emulator` it boots an emulator without a window of its own; the
  pane is its screen.

It is one Python script with no dependencies beyond the standard library, `adb`, and ffmpeg
for the smooth picture (without ffmpeg it falls back to a few still pictures a second).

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
