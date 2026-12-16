# Changelog

## 0.2.0

- An MCP server comes with the plugin: `open_screen`, `list_devices`, `screenshot`, `get_ui`
  (the screen's elements), `tap` and `long_press` by text, ref or position, `swipe` (also by
  direction), `type_text`, `press_key`, `note`, `install_apk`, `launch_app`, `stop_app`,
  `list_apps`, `logcat`, and `emulator_action` (fingerprint, incoming call, SMS, rotate,
  location, battery, snapshots). The live view runs in the same process; an already running
  view is used instead.
- Everything an agent does is marked as an AI's: rings and caption read "Claude · AI" (or "AI
  agent"), fake SMS start with `[AI agent]` and come from the fictional 555-0100, and on a real
  phone agents are told to send nothing without the user's yes.
- The same tools from the shell: `tap --text`, `ui`, `screenshot`, `logcat`, `emu`, `--agent`.
- adb is found in the Android SDK when it is not on the path (`ANDROID_SCREEN_ADB` overrides);
  emulators start detached on Windows too.
- The view follows the screen when it turns.
- CI runs the tests on Linux and Windows for every pull request, and on macOS after each merge and weekly.

## 0.1.1

- The picture is always current: video shows only while something moves, and a still
  picture follows every pause. Before, an emulator's recording could show the screen as it
  was one or two taps earlier.
- The header keeps one line in a narrow pane.
- `--emulator` finds the Android SDK where Android Studio puts it on macOS and Windows too.
- Needs Python 3.10 or newer (CI cannot run 3.9 any more).

## 0.1.0

- First version: the screen of an Android emulator or phone live in the Claude desktop app's
  browser pane (screen recording through ffmpeg, `screencap` without it), input from the page,
  Claude's taps marked, a caption for the current step, and `--emulator` to boot one without a
  window.
