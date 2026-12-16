# Working on android-screen

A Claude Code plugin that shows an Android emulator's or phone's screen live in a web page, made
for the browser pane of the Claude desktop app. This file is the briefing for coding agents
(Claude Code, Codex, Cursor, ...) and for people who contribute.

## Layout

```
.claude-plugin/plugin.json       the plugin's manifest (name, version, description)
.claude-plugin/marketplace.json  this repository as its own marketplace, so that
                                 `/plugin marketplace add EST2374/android-screen` works
skills/android-screen/SKILL.md   what the plugin teaches Claude: open the view, test visibly
scripts/screen_view.py           the whole program: server, recording, input, and the page (PAGE)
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
| Send input while it runs | `python3 scripts/screen_view.py tap 540 1200` (also `swipe`, `text`, `key`, `note`) |
| Try the plugin from this checkout | `claude --plugin-dir .` |

In the Claude desktop app, `.claude/launch.json` has the configuration `android-screen-dev`:
`preview_start` with that name shows this checkout's view in the browser pane.

## Rules

- **Standard library only.** Users install nothing but the plugin; `adb` is required, ffmpeg
  optional (the page falls back to `screencap`). No pip packages, no build step, no bundler: the
  page is the `PAGE` string inside the script, plain HTML, CSS and JavaScript.
- **Python 3.10.** CI runs 3.10 (the oldest that GitHub's current Ubuntu runners still offer) and the newest Python; nothing newer than 3.10 (no `except*`, no `tomllib`).
- **Loopback only.** The server binds `127.0.0.1`. A phone's screen shows its owner's messages:
  never listen on other interfaces, never log or store pictures, and record nothing while no
  page watches (`Screen.watched`).
- **One adb call at a time for input.** `Device.submit` queues input so taps arrive in order;
  never call `adb shell input` from a request thread.
- **Positions:** the page sends fractions of the screen (`nx`, `ny`, `nx2`, `ny2`), the command
  line device pixels (`x`, `y`, `x2`, `y2`); `State.handle` turns both into pixels.
- **The picture:** `Screen.record` streams `screenrecord` through ffmpeg as JPEGs, but a
  recording is not always current: for a single change (a tap) an emulator's sends one lone,
  outdated frame. So `Screen.video_frame` shows video only while frames come in quick succession
  (`MOTION_GAP`), and `Screen.settle` follows every pause with `screencap` stills, which are
  always current, plus one every few seconds while the video is quiet. Chrome shows a part of a
  multipart stream only when the next boundary arrives: each picture ends with `--frame`. Keep
  all of this, or the page shows the screen behind or as it was before.
- **The skill** (`skills/android-screen/SKILL.md`) is read by Claude in other people's projects:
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
