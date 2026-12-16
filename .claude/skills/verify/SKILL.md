---
name: verify
description: Verify a change to android-screen end to end - run the unit tests, then run the view against an emulator in the browser pane, drive it through the shell commands and the MCP server, and look at the result. Use after changing anything under scripts/, and before committing.
---

# Verify a change

1. **Tests.** `python3 -m unittest discover -s tests -v`. All must pass. A new behaviour gets a
   test in `tests/test_screen_view.py` (the fake adb in `tests/fake_adb.py` logs each call).

2. **A device.** `adb devices -l`. Use an emulator; if none runs, the view starts one with
   `--emulator`. Mirror a phone only when the person you work for says so.

3. **Open the view.** In the Claude desktop app: `preview_start` with `android-screen-dev`
   (`.claude/launch.json`). Elsewhere run `python3 scripts/screen_view.py --emulator` in the
   background and open `http://localhost:7350` in a browser you can drive.
   If an older server still holds port 7350, stop it first (`preview_stop`, or end that process).

4. **Drive it and look**, taking a screenshot of the pane after each step:
   - `python3 scripts/screen_view.py key WAKEUP`, then `adb -s <serial> shell wm dismiss-keyguard`:
     the home screen shows, the header says `video` (or `screencap` without ffmpeg).
   - `python3 scripts/screen_view.py note "Verifying"`: the caption shows at the bottom.
   - `python3 scripts/screen_view.py tap <x> <y>` on an app icon (take the position from
     `curl -s localhost:7350/frame -o shot.png`, scaled to the size in `/state`): a green ring
     labelled "AI agent" at that place (`--agent Claude`: "Claude · AI"), and the app opens
     within about a second.
   - Click in the pane: a blue ring, and the device reacts. Drag to scroll a list. Type into a
     text field after clicking it.
   - After the screen stops moving, the pane shows the final state (not one change behind).
   - `python3 scripts/screen_view.py note ""` clears the caption.
   - The MCP server: send it `initialize`, `tools/list` and a few `tools/call`s, one JSON line
     each, on stdin (`python3 scripts/screen_view.py mcp`); `open_screen`, `get_ui` in the
     Settings app, `tap` by text, `screenshot`, `emulator_action` with `sms`: the SMS arrives
     from 555-0100 and starts with `[AI agent]`.
   - `emulator_action rotate`: the page turns with the screen.

5. **Clean up.** `preview_stop` (or end the server), and `adb -s <serial> emu kill` for an
   emulator you started. Say in the pull request which device, Android version and browser you
   checked.
