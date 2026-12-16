# Changelog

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
