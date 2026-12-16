# Working on android-screen

A Claude Code plugin that shows an Android emulator's or phone's screen live in a web page, made
for the browser pane of the Claude desktop app, and an MCP server whose tools drive the device. This file is the briefing for coding agents
(Claude Code, Codex, Cursor, ...) and for people who contribute.

## Layout

```
.claude-plugin/plugin.json       the plugin's manifest (name, version, description)
.claude-plugin/marketplace.json  this repository as its own marketplace, so that
                                 `/plugin marketplace add EST2374/android-screen` works
.mcp.json                        starts the MCP server (`screen_view.py mcp`) with the plugin
skills/android-screen/SKILL.md   what the plugin teaches Claude: open the view, test visibly
scripts/screen_view.py           the entry point: the view, `mcp`, and the shell commands
scripts/android_screen/
  adb.py                         finds adb and the emulator (path, ANDROID_HOME, Android Studio's
                                 folders on Linux, macOS, Windows), picks and boots the device
  view.py                        the live view: Device (input queue), Screen (picture), State,
                                 View (the HTTP server)
  page.html                      the page: plain HTML, CSS and JavaScript
  device_tools.py                the screen's elements (uiautomator), screenshots, apps, logcat,
                                 emulator console actions
  mcp.py                         the MCP server (JSON-RPC on stdin/stdout) and its tools
tests/                           unit tests against tests/fake_adb.py, no device needed
.claude/                         the setup for agents working on this repository (not shipped
                                 to users: the plugin is the files listed above)
```

## Commands

| Goal | Command |
| --- | --- |
| Tests (no device) | `python3 -m unittest discover -s tests -v` |
| One test | `python3 -m unittest tests.test_screen_view.ServerTest.test_swipe` |
| Run the view on a running emulator or the only device | `python3 scripts/screen_view.py` |
| Start the first emulator without a window and show it | `python3 scripts/screen_view.py --emulator` |
| Send input while it runs | `python3 scripts/screen_view.py tap 540 1200` (also `tap --text`, `swipe`, `text`, `key`, `note`) |
| The other tools from the shell | `python3 scripts/screen_view.py ui` (also `screenshot`, `logcat`, `emu`) |
| The MCP server by hand (one JSON message per line) | `python3 scripts/screen_view.py mcp` |
| Try the plugin from this checkout | `claude --plugin-dir .` |

In the Claude desktop app, `.claude/launch.json` has the configuration `android-screen-dev`:
`preview_start` with that name shows this checkout's view in the browser pane.

## Rules

- **Standard library only.** Users install nothing but the plugin; `adb` is required, ffmpeg
  optional (the page falls back to `screencap`). No pip packages, no MCP SDK, no build step, no
  bundler: the page is `page.html`, plain HTML, CSS and JavaScript.
- **Every system.** CI runs the tests on Linux and Windows (`ci.yml`), and on macOS after merges and weekly (`macos.yml`). Run adb through
  `adb.run`/`adb.adb_command` (never a bare `"adb"`), start processes without a shell, and keep
  paths in `os.path`. The tests reach the fake adb through `ANDROID_SCREEN_ADB`, not a shell
  script on the path, so that they run on Windows too.
- **Python 3.10.** CI runs 3.10 (the oldest that GitHub's current Ubuntu runners still offer) and the newest Python; nothing newer than 3.10 (no `except*`, no `tomllib`).
- **Loopback only.** The server binds `127.0.0.1`. A phone's screen shows its owner's messages:
  never listen on other interfaces, never log or store pictures, and record nothing while no
  page watches (`Screen.watched`).
- **One adb call at a time for input.** `Device.submit` queues input so taps arrive in order;
  never call `adb shell input` from a request thread.
- **Positions:** the page sends fractions of the screen (`nx`, `ny`, `nx2`, `ny2`), the command
  line and the tools device pixels (`x`, `y`, `x2`, `y2`); `State.handle` turns both into
  pixels. The size follows the screen when it turns (`Screen.capture` reads it from each still).
- **An AI's input says so.** Only the page's own input is the user's (`who: "you"`); everything
  else is an agent's and shows labelled as an AI's (`agentLabel` in the page). Fake SMS always
  start with `AI_MARK` and fake calls and messages default to the fictional `TEST_NUMBER`. The
  MCP instructions and the skill tell agents never to send, call, post, buy or delete on a real
  phone without the user's yes. Keep all of it: nobody may take an agent's action for a person's.
- **Tool replies are for a model.** Short, plain text that says what happened and what to do
  when it failed; errors as `isError` results, never a dead server.
- **The picture:** `Screen.record` streams `screenrecord` through ffmpeg as JPEGs, but a
  recording is not always current: for a single change (a tap) an emulator's sends one lone,
  outdated frame. So `Screen.video_frame` shows video only while frames come in quick succession
  (`MOTION_GAP`), and `Screen.settle` follows every pause with `screencap` stills, which are
  always current, plus one every few seconds while the video is quiet. Chrome shows a part of a
  multipart stream only when the next boundary arrives: each picture ends with `--frame`. Keep
  all of this, or the page shows the screen behind or as it was before.
- **The skill** (`skills/android-screen/SKILL.md`) and the MCP `INSTRUCTIONS` are read by Claude
  in other people's projects:
  instructions there must work in any Android project, refer to files as
  `${CLAUDE_PLUGIN_ROOT}/...`, and keep the privacy rules (an emulator first, a phone only when
  the user asks).
- **Comments explain why.** Docstrings on classes and on functions whose purpose is not obvious.
  Code, comments and docs in English.

## Verifying a change

1. `python3 -m unittest discover -s tests -v`. Add a test for every behaviour change; the fake
   adb logs every call, so a test can check exactly what reached the device.
2. Anything that changes the picture, the page or input: check it on an emulator in a browser
   (the `/verify` skill walks through it). Look at the page; do not stop at the tests.
3. A change to the skill or the manifest: `claude --plugin-dir .` and ask for the emulator in a
   test project.

## Git

- Branch from `main` (`feat/...`, `fix/...`, `docs/...`); never commit to `main` directly.
- Conventional Commits: `feat(page): show the frame rate`, `fix(record): ...`.
- A pull request says how the change was verified (tests, and which device or emulator) and
  fills in the template. Bump `version` in `.claude-plugin/plugin.json` and add a line to
  `CHANGELOG.md` for anything users notice.
- Agents commit locally and leave pushing and pull requests to the person they work for,
  unless that person says otherwise.
