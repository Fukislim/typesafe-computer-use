# Changelog

Every release and what changed in it. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/); versions follow SemVer, with the
deprecation rules in [CONTRIBUTING.md](CONTRIBUTING.md#versions-and-deprecation).

## [Unreleased]

### Added

- `SecondOpinion` and `CLICKER_SECOND_OPINION=<model>`: two decision models asked at once, and
  the loop stops where they pick differently. Gemini Decision 1 with GPT-6 Luna Decision as the
  second acts on 91% of dataset v0's decisions and is wrong on 1.2% of them on test, against 4.6%
  alone, for twice the price and 42 of 50 loop tasks instead of 47.
- `CLICKER_DECIDER=opencode`: Jev 1.14, Gemini Decision 1 and GPT-6 Luna Decision on an OpenCode
  Go plan, with `OPENCODE_API_KEY`. `SystemOne` sends a `typesafe-computer-use/<version>`
  User-Agent; OpenCode's Cloudflare refuses urllib's default.
- Training inputs (`make train-data`): 3,054 decisions from new screens and public pages, never
  dataset v0, for `clicker-eval --data evals/datasets/train0 run ... --split train`.
- `clicker-eval teachers`: several models' predictions on one split merged into one row per
  record, with every model's distributions and a soft target per gold question, the input for
  distilling a small model.
- `clicker-eval report` shows each model's mean input tokens per decision and, from a
  `model.json` price next to its results, the list price of a thousand decisions. docs/evals.md
  says how to add a model or a new version so it lands in the same table.
- `Chat` and `CLICKER_DECIDER=chat`: a decision model from any chat model the writer reaches,
  through a JSON schema of each question's labels. Its confidence is the model's own opinion, so
  `min_confidence` starts at 0.7 until the decision evals fit one.
- The engine as a library: `Session` and `Result`, a typed event stream (`Message`, `Decided`,
  `Acted`, `HandedOff`, `Stopped`) instead of printing, lazy exports, `py.typed`, and
  docs/library.md with three examples.
- `Policy`: the apps and sites a run may touch, refused action kinds, step and time budgets, a
  confirm callback, and a `stop` callable on `Session.run`. `Policy()` allows nothing.
  docs/security.md holds the threat model; SECURITY.md says how to report a vulnerability.
  `browser.run_goal` takes the same policy.
- `CLICKER_WRITER_API=claude-code`: the writer through the signed-in `claude` command, with
  every tool, MCP server, skill and settings file off.
- `clicker-listen`: hold a key, say a goal, and a run carries it out under a policy, with the
  answer spoken. Speech is recognised on the device only; the `voice` extra adds its frameworks.
- Linux on X11: an adapter over xdotool, xprop, RapidOCR and AT-SPI (docs/linux.md).
- `clicker-mcp`: `run_task`, `inspect_screen` and `stop` over MCP, under a policy, with the
  `mcp` extra.
- The decision model seam: `Decider`, `SystemOne` for any `/v1/systemone` server (jev, Liquid
  AI's d1, Kev, Laya), `Letters` for an open LLM on llama.cpp, and `CLICKER_DECIDER` to pick one.
- `Knockout`: a question with more options than a model takes is asked in rounds.
- The `clicker.deciders` entry-point group, and `testing.conformance` for a third-party
  decision model.
- Decision evals (`clicker-eval run`, `report`): dataset v0 with 1,022 labelled decisions,
  fitted thresholds, AURC, calibration, a cluster bootstrap and the gate a model must pass.
- The loop eval (`clicker-eval loop`): 50 simulated tasks through the real loop, with recorded
  replies replayed in CI.
- `--ocr rapidocr` for `clicker` and `clicker-inspect`.
- Windows: the `switch_app` action and Store-app controls in the accessibility walk.
- A window on a second display is captured and read on that display.
- Six actions, each offered only when it has a target this step: `open_app` (macOS), `press_menu`
  (macOS), `focus_window` (macOS), `press_key`, `double_click_item` and `right_click_item`. Each
  goes through `Policy`; `open_app` is judged by the app it opens. Paste is never offered into a
  credential field, and the Apple menu, destructive, AutoFill and password commands never from a
  menu. Decision set v0 is regenerated, since every request now carries them.
- `ty` type checking in `make check` and CI, over every module including the macOS, voice and
  Windows adapters (their frameworks through stubs in `typings/`); a Makefile as the single entry
  point.
- `name_icons` on `Session` and `Context`, and `clicker --name-icons`: controls with no label and
  no text are boxed on a crop of the screen and named by one writer request per layout, with a
  writer that reads images. Off by default. `Desktop.actionable_elements` takes `nameless`.
- No run acts while a macOS security prompt is on screen (password, keychain, Touch ID, privacy
  permission, Gatekeeper, login window); it stops with the outcome `security prompt`.
- `Policy(expires=...)` and `--expires-in HOURS` on `clicker-mcp` and `clicker-listen`: from then
  on no run takes another step.

### Changed

- The kind question lists the stop kinds (`done`, `none`) first, since small models lean toward
  the last option, and asks one `click_item` kind with a separate `click` question (single,
  double, right) instead of three click kinds. `Decision` and the actions are unchanged; a
  decider that answers no `click` question still gets a single click. Dataset v0's records and
  gold follow the new request: d1-2B's dev accuracy rose from 0.520 to 0.692.
- `CLICKER_DECIDER=opencode` starts each model at the confidence threshold the decision evals
  fitted for it: Gemini Decision 1 0.28, GPT-6 Luna Decision 0.24, Jev 1.14 0.36; others at 0.4.
- `Decider.system_one` takes `state` as `Mapping[str, Any]`; the desktop loop's state is a typed
  `decide.State`. A decider annotated `state: dict` still runs, and type-checks once it takes a
  `Mapping`.
- `step-NNN-payload.txt` renders the request that was sent, every question with its instructions,
  so window, key, menu and app questions show up too; `clicker-inspect` writes the same view.
- `anthropic` and `openai` are optional extras; the core installs neither.
- `Writer` is a Protocol: any client with `messages.create` the Anthropic way.
- The library reads no environment. `WriterSettings` holds the writer's API, endpoint, models,
  vision and reasoning; `make_writer(settings, api_key=)` builds a writer from it. The commands
  read `CLICKER_WRITER_*` through `writer_from_env()`; a host that called `make_writer()` for
  that calls `writer_from_env()` instead.
- The simulated computer and the machine guard moved from `tests/` to
  `typesafe_computer_use.testing`.
- The simulated computer names a brought-forward app: `activate:<app>`, where it said `activate`.
- On macOS an app is brought forward with `open -a`, its name an argument rather than part of an
  AppleScript string.
- The browser loop's `verbose` flag is replaced by `on_event`.
- A macOS step reads the screen about a quarter faster (0.74 s to 0.54 s for capture and
  perception, measured on one app): independent reads run at once, OCR runs beside the
  accessibility walk, the capture is an uncompressed TIFF, and step images are written in the
  background. Every adapter states `reads_in_parallel()`; only macOS says yes.
- The repository is an independent fork of awlevin/typesafe-computer-use.

### Fixed

- `clicker-eval run` saves every answer as it arrives and stops sending requests when it dies, so
  a run killed halfway keeps its answers and the next run asks only for the rest.
- The browser loop without a writer stops where its stop rule says. A low-confidence or stuck
  step whose action changed the page went on to the next step, up to the step limit.
- Typed text and pressed keys on macOS carry only their own modifiers. A key event posted without
  flags took on whatever the user held, so holding Option (to stop a run) could turn a typed "1"
  into a window manager's Option-1.
- The browser's address is read only while the browser is in front: before, every step asked
  the browser through AppleScript, which could start it, and the policy judged a click in another
  app against the browser's page.
- The menu read skips the Apple menu and Services before its limit, so a big app keeps View,
  Window and Help.
- A capped or refused accessibility walk is marked on the step's timing line.
- `clicker-mcp`'s `inspect_screen` is refused while a run is in progress.
- A macOS screenshot leaves no temporary file; two runs in one second get separate folders.
- macOS opens a URL with `open -a`, the URL an argument rather than text inside AppleScript.
- The credential guard matches its hints as whole words: "Free Shipping" no longer counts as a
  PIN field, and paste and typing are no longer withheld there.
- A build from source failed: the pinned hatchling 1.32.1 was yanked.
- The desktop loop no longer types into a real macOS password field.
- `fill_field` no longer types into a field it did not capture.
- A Command shortcut no longer leaves Command held down.
- Two links to one page are offered as one item; links that ignore AXPress are clicked where
  they are drawn.
- An open menu is walked, and a wrapper whose twin is any ancestor is walked.
- A small bright change in a tile, or one changing display line, is no longer averaged away.
- The menu bar strip and a low window are read apart by OCR.
- `go_back` leaves the action list when a Back button is on screen.
- Browser perception retries while a navigation swaps the page, and a stopped browser run gets
  a final writer answer.
- Reading the browser's URL on macOS gives up after three seconds instead of AppleScript's two
  minutes.
- A writer reply wrapped in a copy of its schema, or with a null string, is read instead of
  failing the step; seen with gemma3:4b on Ollama through the Anthropic API.
- Date hints count from the same day as the state, so a frozen clock freezes both.

## [0.2.0] - 2026-09-22

### Added

- A browser backend that reads the DOM over Chrome DevTools: no screenshots, no OCR, no
  password values.
- Windows support, experimental, behind one desktop adapter.
- The writer on any Anthropic-compatible endpoint, or on OpenAI's Chat Completions API.
- The writer hands a stopped run back to the classifier with a focus, or asks the user.

### Changed

- A corner abort stops every input, and a failed check never empties another field.
- A writer failure refuses its step instead of ending the run.
- Tests and agents stay off the machine they run on.

## [0.1.0] - 2026-09-18

The first release: deterministic screen state from the accessibility tree and OCR, one
closed-list decision per step on TypeSafe's jev, and a writer model for free text only.

[Unreleased]: https://github.com/Fukislim/typesafe-computer-use/compare/v0.2.0...HEAD
[0.2.0]: https://github.com/Fukislim/typesafe-computer-use/compare/v0.1.0...v0.2.0
[0.1.0]: https://github.com/Fukislim/typesafe-computer-use/releases/tag/v0.1.0
