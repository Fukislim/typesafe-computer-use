# Plan

Open work for this fork. Leaving GitHub's fork network deletes the issues and pull requests copied
from upstream, so what they still teach is kept here.

## Leave the fork network

Settings → Danger Zone → Leave fork network, by hand: permanent, keeps git history and every
branch, deletes all issues and pull requests. Afterwards, enable Actions once in the Actions tab
if the CI badge stays empty.

## Manual checks (upstream #15, never run on this fork)

Each needs this Mac's screen and input, so each command gets the maintainer's approval first
(AGENTS.md). Checks 3 to 7 also need `TYPESAFE_API_KEY`, or a local decision model.

1. `uv run clicker-bench perception --fixture --no-ocr --n 2` leaves no Chrome process and no
   temporary profile behind.
2. A long Chrome page scrolled to the middle: `uv run clicker-inspect "test" --no-open` shows no
   giant shell item, keeps the on-screen links, and reports `offscreen=` above zero.
3. Writer on Ollama `gemma3:4b` through the Anthropic API shape (`CLICKER_WRITER_BASE_URL`,
   `CLICKER_WRITER_MODEL`, `CLICKER_ANSWER_MODEL`): typed text and the final answer come back.
4. The same through the OpenAI shape (`CLICKER_WRITER_API=openai`, `/v1` in the URL).
5. The same with `CLICKER_WRITER_VISION=false`.
6. The default path with only `ANTHROPIC_API_KEY`.
7. Moving the mouse into the top-left corner mid-click and mid-typing stops the run, with no key
   or button left held.

Windows (click, type non-ASCII, scroll, back, open URL; a missed cursor is refused) needs a
Windows machine.

## Local decision model (undecided)

Every decision goes to TypeSafe's hosted jev. A local backend would score the same multi-Choice
request with an open model, reading option probabilities from its logits, and would have to match
jev's accuracy and calibration on replayed captures before it is offered.

## Unmerged branches

Kept on `origin` for reuse; each needs the change named before it can land.

- `pr/18`: providers, a macOS window with dictation, six new actions. 7,648 lines in one change on
  a September base; split into rebased pull requests. Multi-display landed as #65.
- `pr/63`: a writer through agent CLIs. A web page's text reaches the prompt and the reply is
  typed, so `opencode run` (shell tool on) and Codex `read-only` (reads local files) allow prompt
  injection. Needs every tool off for every CLI. Claude Code with `--tools ""` is fine.
- `pr/64`: `clicker-listen` voice front door. Its keyboard tap, microphone, saved audio,
  notifications, `afplay` and AppleScript quit are missing from the `tests/conftest.py` guard,
  and `pyobjc-framework-Speech` and AVFoundation should be an optional extra.
- `jev-no-wait` (#53): no wait after an action solved 3 of 12 OSWorld tasks against 6 of 6 at 2 s.
- `jev-wait-pick` (#54): builds on `jev-no-wait`; 4, 5 and 5 of 6 against 6 of 6.
- `jev-action-outcome` (#55): at the 2 s wait, 4, 5 and 4 of 6 against 6 of 6; task 9f935cce
  failed in all three batches.
