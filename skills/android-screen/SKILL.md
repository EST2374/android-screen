---
name: android-screen
description: Show the screen of an Android emulator or phone live in the Claude desktop app's browser pane, so the user watches while you install, open, tap and type to test an Android app, and tap there themselves. Use before testing on an Android device or emulator with adb, when the user wants to see or watch the emulator or phone, or asks for an emulator beside the chat.
---

# A live Android screen beside the chat

The server is `${CLAUDE_PLUGIN_ROOT}/scripts/screen_view.py` (Python standard library; needs
`adb`, and `ffmpeg` for a smooth picture). It serves the device's screen at
`http://localhost:7350`, sends clicks, drags, the wheel and keys from the page to the device,
and marks the input you send through it, so the user sees what you do.

## Open it

1. **Pick the device.** `adb devices -l`. The server takes, in order: `--serial`, then
   `ANDROID_SERIAL`, then a running emulator, then the only device. With `--emulator` it starts
   the first AVD without a window when none runs (`--emulator <name>` for another;
   `emulator -list-avds` lists them); the pane is then that emulator's only screen. Prefer an
   emulator: a phone's screen shows its owner's messages, so mirror a phone only when the user
   asks for it, and pass its `--serial`.

2. **In the Claude desktop app** (a `preview_start` tool is available): make sure the project's
   `.claude/launch.json` has this configuration, adding it to the `configurations` that are
   there (create the file with `"version": "0.0.1"` when it is missing). Write the plugin's
   path out in full: `${CLAUDE_PLUGIN_ROOT}` as given here.

   ```json
   {
     "name": "android-screen",
     "runtimeExecutable": "python3",
     "runtimeArgs": ["${CLAUDE_PLUGIN_ROOT}/scripts/screen_view.py", "--emulator"],
     "port": 7350
   }
   ```

   Add `"--serial", "<serial>"` to `runtimeArgs` for a particular device. Then call
   `preview_start` with the name `android-screen`. The pane shows the screen; tell the user
   they can tap, drag, scroll and type in it.

   **Elsewhere** (the CLI, an IDE): run
   `python3 "${CLAUDE_PLUGIN_ROOT}/scripts/screen_view.py" --emulator` in the background and
   tell the user to open `http://localhost:7350` in a browser.

## Test so the user can follow

- Send taps, swipes, text and keys through the server, so they show as green rings labelled
  "Claude" (positions in device pixels, as in `adb shell input`):

  ```bash
  python3 "${CLAUDE_PLUGIN_ROOT}/scripts/screen_view.py" tap 540 1200
  python3 "${CLAUDE_PLUGIN_ROOT}/scripts/screen_view.py" swipe 540 1800 540 600 300
  python3 "${CLAUDE_PLUGIN_ROOT}/scripts/screen_view.py" text "hello"
  python3 "${CLAUDE_PLUGIN_ROOT}/scripts/screen_view.py" key BACK
  ```

  Plain `adb` commands (`install -r`, `am start`, `uiautomator dump`) work as before; their
  effect shows on the screen, without a ring.
- Say what you are doing in a caption over the screen, one short line per step, and clear it
  when done:

  ```bash
  python3 "${CLAUDE_PLUGIN_ROOT}/scripts/screen_view.py" note "Opening the settings"
  python3 "${CLAUDE_PLUGIN_ROOT}/scripts/screen_view.py" note ""
  ```

- `curl -s localhost:7350/frame -o shot.png` saves the current picture (PNG or JPEG) for you to
  look at; `curl -s localhost:7350/state` gives the device, its size in pixels and the frame
  rate. Taking positions from a picture, scale them to the device size from `state`.
- The user may tap in the pane at the same time (blue rings). Take a fresh picture before each
  tap of yours, and stop and ask when the screen shows something you did not expect.

## When it goes wrong

- "Several devices attached": pass `--serial`.
- `video` in the header needs ffmpeg; without it the page shows `screencap`, a few pictures a
  second. A screen that stays black: the device sleeps; press the sun button or send
  `key WAKEUP`.
- Port 7350 taken: `--port` and the same port in `launch.json`.
- `preview_stop` ends the server; an emulator it started keeps running (`adb -s <serial> emu kill`
  ends it).
