@AGENTS.md

## Claude Code specifics

- `/verify` (`.claude/skills/verify/`) runs the tests and checks the view on an emulator in the
  browser pane.
- `.claude/agents/reviewer.md` reviews a branch against the rules above; use it when asked to
  review.
- `.claude/launch.json` has `android-screen-dev`, this checkout's view, for `preview_start`.
- When a change affects the page or the picture, look at it in the browser pane (screenshot)
  before saying it works.
