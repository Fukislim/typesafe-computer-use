# Plan

The full plan for this repository, with every step and the reason for each decision. An item is
removed once it has landed. Each phase lands as one or several pull requests.

## Goal

Turn this into the computer-use engine other projects build on:

1. **No single vendor.** Every decision can come from any decision model, hosted or local. Today
   every decision goes to TypeSafe's hosted jev, which is closed and in early access.
2. **Measured, not assumed.** A public eval suite scores every decision model on the same data.
   A model is only called "supported" when it passes the gate in [Gate](#gate).
3. **Embeddable.** A stable Python API, an MCP server for agents in any language, and extension
   points for third-party decision models, platforms, OCR engines and writers.
4. **Safe by default.** A host project states what the engine may touch. The engine refuses the
   rest.

[VISION.md](VISION.md) still decides conflicts: accuracy first, structure before pixels, hand off
to an LLM instead of guessing.

## What is true today (checked 2026-12-08)

- The repository is detached from the fork network and public. CI runs lint, `ty` and the tests
  on macOS and Linux for every pull request; changes reach `main` only through pull requests.
- Every decision goes through `decider.Decider` (`docs/decision-models.md`). Backends: `SystemOne`
  over HTTP (jev, hosted d1, any local `/v1/systemone` server), `Letters` (llama.cpp answer-letter
  probabilities), `Knockout` for models with fewer options than a question, and any package on
  the `clicker.deciders` entry point. Every step writes `step-NNN-request.json`, so run folders
  replay against any model.
- One request holds up to five Choice questions (kind, site, item, offscreen, app). The item
  question holds up to 255 options (`config.MAX_OPTIONS`). A run stops when confidence falls
  below 0.4 (`DEFAULT_MIN_CONFIDENCE`), a value tuned for jev.
- The engine is a library (`Session`, typed events, `Policy`, `WriterSettings`) that reads no
  environment; `clicker`, `clicker-inspect` and `clicker-mcp` are its front doors. Desktop
  adapters: macOS, Windows (experimental) and Linux on X11. The writer speaks the Anthropic and
  OpenAI APIs, or runs through the `claude` command.
- `typesafe_computer_use.testing` holds the simulated computer, the machine guard and the
  conformance suite for decision models.
- `anthropic`, `openai`, `mcp` and `rapidocr` are optional extras.
- This Mac: Apple M5, 32 GB, `llama-server` and `ollama` installed. No `TYPESAFE_API_KEY`.
- `typesafe-computer-use` is not on PyPI yet; the publish workflow waits for the maintainer.

## Decision models to compare

Every number below comes from the model's own author unless marked otherwise. None is verified
here. Phase 3 replaces this table with our own measurements.

| Model | Size | Weights licence | Speaks `/v1/systemone` | Options per question | Notes |
|---|---|---|---|---|---|
| jev (TypeSafe, hosted) | not published | closed | yes, the reference | 255 | needs `TYPESAFE_API_KEY` |
| d1.2 (Liquid AI, hosted) | not published | closed | yes | not stated | needs a Liquid API key |
| d1-2B (Liquid AI) | 1.92B | LFM Open License v1.0 | yes, through `llama serve` (llama.cpp 0.8.0 or later) | not stated | MLX 4-bit, 8-bit and GGUF Q8_0 builds |
| d1-omni-600M (Liquid AI) | 587M | LFM Open License v1.0 | yes, through llama.cpp | not stated | early research release, 16K context |
| JevK5 4B and 9B | 4B, 9B | Apache-2.0 | yes, `jevk5-serve` | 16 per pass, more through extra passes | Q8_0 files 4.48 GB and 9.53 GB. Closest published result to jev: 62.04 against 63.29 on JevBench v1.4, measured by JevBench |
| Kev 0.8B and 4B | 0.8B, 4B | Apache-2.0 | claimed | not stated | MLX. One request at a time |
| Laya | 421M | Apache-2.0 | claimed | accuracy drops past 20 to 50 | encoder, not an LLM. Zero-shot accuracy about 0.36 against jev's 0.727 on one benchmark |
| Plain open LLM, option-letter logits | any | the base model's | no, needs an adapter | 26 | the `open-alternative-jev` method. A 27B model matched jev, a 4B model did not |

Three facts shape the plan:

- **The option count is the real risk.** This tool sends up to 255 options in one question. No
  open model documents that many. JevK5 handles 16 per pass and Laya degrades past 20 to 50.
  Phase 3 measures accuracy by option count, and Phase 4 exists for the case where no open model
  holds up.
- **d1 is not freely usable by everyone.** The LFM Open License allows commercial use only below
  10 million USD annual revenue, counted per company, and a downstream user is not covered by
  ours. d1 is a supported option, with that warning in the docs. The documented default open
  model must carry Apache-2.0 or MIT weights.
- **Two client shapes cover every candidate.** `/v1/systemone` over HTTP serves jev, hosted d1.2,
  local d1 and Laya through llama.cpp, and Kev through `kev.serve`. JevK5 and plain open LLMs are
  read from llama.cpp's answer-letter log-probabilities.

This repository never ships weights. A backend is an endpoint the user starts or pays for.

## Architecture target

```
host project ──► clicker (Python API)  or  clicker-mcp (MCP server)
                    │
                    ├── Policy      what may be opened, clicked, typed; kill switch
                    ├── Desktop     macOS, Windows, OSWorld; later Linux
                    ├── Perception  accessibility tree, DOM, OCR engine
                    ├── Decider     typesafe | systemone-http | third-party
                    ├── Writer      anthropic | openai-compatible
                    └── Events      typed stream: step, decision, action, handoff, stop
```

Rules for every phase:

- The library never reads the environment and never prints. Only the CLI does. A host passes a
  config object and subscribes to events.
- No SDK type crosses a seam. The package owns its `Answer` types.
- Each backend carries a profile: `max_options`, `temperature` for calibration, `min_confidence`.
  The 0.4 threshold is jev's. Another model needs its own, fitted in Phase 3.
- `tests/conftest.py` keeps refusing every call that reaches the machine. A new backend's
  network call is faked in tests. CI stays offline and never calls a paid API.

## Phases

Order matters. Phase 3 answers the question everything else depends on: is an open model good
enough? The decision evals it runs on are in docs/evals.md. Phases 5 to 8 can then run in parallel.

### Phase 3. Model bake-off on this Mac

No library code. One pull request with results and the decision.

Run every row of [Decision models to compare](#decision-models-to-compare) that fits in 16 GB:
d1-2B (MLX 8-bit and GGUF Q8_0), d1-omni-600M, JevK5 4B and 9B, Kev 0.8B and 4B, Laya, and a
plain Qwen 4B with option-letter logits as the baseline. CUA-S1-4B-0.2 (trycua/cua, a LoRA on Qwen3.5-4B, Apache-2.0)
runs after them through llama.cpp with the adapter as a GGUF LoRA: under PyTorch on MPS it took
18 GB and minutes per record. Hosted jev and hosted d1.2 run as
references when keys exist.

Per model: download, serve on loopback, run the dev split, fit temperature and `min_confidence`,
run the test split once, run the loop eval (`make eval-loop`), record the profile. Record the
default model's loop replies (`RECORD=1`) so CI gates on them.

Every download and every local server start needs the maintainer's yes first, with the size
stated (AGENTS.md). Phase 3 proposes a narrower standing rule, see open decision 3.

Done when: `evals/results/` holds one table for all models, and this file names the default open
model or states that none passed.

Result (2026-12-09, `evals/results/README.md`): no open model passed the gate, so there is no
default open model and jev stays the reference. The best is `jevk5-9b-knockout`: test accuracy
0.768 against jev-1.14's 0.907, error when acting 0.127 against 0.091 at 0.749 coverage against
0.989, 30 of 50 loop tasks against 41, and 14 s per decision at p50 on an L40S because Knockout
takes many passes over 16 options each. `jevk5-4b-knockout` (0.632, 62.9 s p50 on this Mac) and
the plain Qwen3.5-4B letters baseline (0.694, 6 false dones) follow; d1-2b is 0.458. jevk5-9b,
qwen3.5-4b and kev-4b ran on Modal L40S GPUs for 4.81 USD of credit; the secret and volume are
deleted. Prompts with 255 items and dates need 32k context per server slot.

Left in Phase 3:

- Jev 1.13 Free (OpenCode, free tier): dev 0.913; test, shuffled test and loop rerun once the
  free limit allows, from the `jev-113` worktree, then join the table.
- Shuffled test for the three Knockout models, so the `shuffled` column is filled for them.
- CUA-S1-4B-0.2 through llama.cpp with its GGUF LoRA, and d1-2B MLX 8-bit next to the GGUF row.

### Gate

A decision model is "supported" when, on the test split:

1. its error rate among acted-on decisions is at most 2 points above the reference, with the
   95% bootstrap interval of the difference below that margin, and
2. it acts on at least 80% as many decisions as the reference, and
3. it loses no task in the loop eval (docs/evals.md) that the reference wins.

The reference is jev while a key is available. Without one, the reference is the best model
measured, and the docs say so. A model that fails is listed as "experimental" with its numbers.

### Phase 4. Many options

Only if Phase 3 shows an open model failing above its option limit. One pull request.

A wrapper `Decider` splits a question with more options than `profile.max_options` into rounds:
score chunks, keep each chunk's winners, score the winners. Evaluate it on the 64, 128 and 255
buckets against the unwrapped model. Keep it only if it clears the gate. Otherwise the answer is
documented: open models are supported up to their limit, and the perception stage must offer
fewer items.

### Phase 8. Extension points

The `clicker.deciders` entry-point group and `testing.conformance` for decision models are done.

- `clicker.desktops`, `clicker.ocr` and `clicker.writers` groups, each once a second real
  implementation of that seam exists outside this repository. Until then the seam's Protocol is
  the extension point.

### Phase 9. Release engineering

`CHANGELOG.md`, the deprecation policy and release steps (CONTRIBUTING.md), `SECURITY.md` with
GitHub's private vulnerability reporting (enabled), and the tag-triggered trusted-publishing
workflow are done. Left:

- Rename, see open decision 1, before the first PyPI release: a published name cannot be taken
  back. On 2026-12-08 PyPI had no project named `typesafe-computer-use`, `clicker-agent`,
  `closedlist` or `screenpick`; `clicker` is taken. A trademark check is still needed.
- The maintainer creates the `pypi` environment and the PyPI trusted publisher (TEARDOWN.md),
  then tags `v0.3.0` on `main`.
- The eval page is `evals/results/README.md`, written by `clicker-eval report` and linked from the
  README.
- 1.0 when: the public API has gone one minor release without a breaking change, one open model
  is "supported", and the manual checks below have passed.

### Phase 10. Reach

The Linux X11 adapter (`linux.py`, docs/linux.md) is done, and the sandbox image reads AT-SPI with it.

- Run it on a real Linux desktop session.
- Windows: run the manual checks on a real machine and drop "experimental".
- Unmerged branches, revisited against the new seams (2026-12-08):
  - `jev-no-wait`, `jev-wait-pick`, `jev-action-outcome`: rejected. Each lost to the 2 s wait
    on OSWorld (see below); nothing to port.
  - `pr/63`: ported for Claude Code only (`CLICKER_WRITER_API=claude-code`, every tool and MCP
    server off). Codex and OpenCode stay out until each can run with nothing to act with.
  - `pr/64`: ported as `clicker-listen` on `Session` and the policy flags, speech on the device
    only. Left out: the open and quit shortcuts (they bypassed the policy), OpenAI transcription
    (audio would leave the Mac), notifications and the saved audio clip.
  - `pr/18`: done. Ported: the six actions (#102), the chat classifier as the `chat` decider,
    and icon naming as `name_icons`. Not ported, by decision (2026-12-08):
    - the GUI window, its dictation and `LiveGoal`: a host app belongs on top of the library, and
      `clicker-listen` is the voice front door;
    - the providers catalog: `WriterSettings` and `CLICKER_WRITER_API` cover every endpoint;
    - clipboard sharing: it sends what may be a copied password to the decision model, and
      nothing needs it yet.
    Open: try `name_icons` on a real app with unlabelled icons (Spotify) against a run without
    it, and measure the six actions on OSWorld against the run before them, since every request
    now carries `press_key` and its key question (about 1.2 KB, some 300 tokens) and double and
    right clicks whenever there are items; drop or gate whichever splits the vote.

### Phase 11. macOS first

From the code review and the study of trycua/cua on 2026-12-08: the engine must be excellent on
macOS, and the cheapest gains are bugs, step latency and the kind question. Each step is one pull
request with tests. Steps that change what a request holds (marked *request*) regenerate the eval
records, so they land after the Phase 3 bake-off and each reruns `clicker-eval run` for d1-2b and
the best local model as proof, against the bake-off numbers.

1. Settle on a stable screen instead of the fixed 2 s wait: poll the thumbnail diff, at least
   0.3 s, at most 2 s. OSWorld A/B against the 2 s wait before it becomes the default, since the
   no-wait branches lost there.
2. *request* The kind question. d1-2b picks the last option, `none`, in 205 of 512 generated test
   records in the given order and 8 when shuffled (kind accuracy 0.39 against 0.77). Put the stop
   kinds first or ask "done?" as its own Noul question; ask double and right click only after
   `click_item` wins; send the screen items once instead of in both the state and the item
   question (a median 53% of request bytes). Fit `min_confidence` per model from the dev split.
3. *request* Eval coverage for `press_menu`, `focus_window` and `open_app`: scenarios with a menu
   bar, windows and apps in dataset v0.
4. Evals in a macOS VM: Lume (MIT) with a golden image whose TCC grants are seeded the way cua's
   `seed-tcc.sh` does, telemetry off, reset per task; then the loop eval and cua-bench-basic
   tasks (MIT) run on real macOS without touching this Mac.
5. Background input: an optional desktop adapter over `cua-driver mcp` (MIT), so actions land
   without moving the pointer or taking focus. Measure it against the native adapter on the VM
   before porting any of its private SkyLight calls.

Not borrowed from cua: OmniParser perception (AGPL, and weaker than `name_icons`).

Measured and left out of step latency (2026-12-08): batching a node's AX attributes in one call
gave the same nodes 20-30% faster, 10-15 ms a walk, which the walk now spends in OCR's shadow.
Caching menu, windows and apps per pid would offer commands whose enabled state changed after an
action, and those reads now overlap the rest. `NSWorkspace.frontmostApplication` is no faster
substitute for the System Events lookup: without a run loop it was stale in 363 of 582 polls.

Safety (2026-12-08): a policy expiry, not an idle timeout. A run already has `max_seconds`, and a
host left running needs one moment after which nothing acts; an idle clock would restart with
every call. The security-prompt guard still needs one look at a real prompt (manual check 9).

Chromium and Electron enablement (`AXManualAccessibility`, cua's `ax/enablement.rs`) dropped on
2026-12-08: T3 Code (Electron) exposed 81 web controls and Chrome its `AXWebArea` with the flag
off, since current Chromium turns its tree on when an AX client asks. Setting it on Notion and
Slack in the background changed nothing; Spotify and Chrome refuse the attribute. Revisit only
when an app in front shows an empty web area.

## Open decisions

Each has a recommendation. Work proceeds on the recommendation unless the maintainer says
otherwise.

1. **Name.** `typesafe-computer-use` carries a vendor's name and stops being accurate once other
   models are supported. Recommended: rename the package and repository before the first PyPI
   release. The CLI is already called `clicker`. A new name needs a PyPI and trademark check.
2. **Reference keys.** Hosted jev runs through an OpenCode Go key (`CLICKER_DECIDER=opencode`),
   at 0.042 USD per million input tokens per OpenCode's docs, and is the gate's reference in
   evals/results. A `TYPESAFE_API_KEY` is still needed to measure `jev-latest` on TypeSafe's own
   API; a Liquid key for hosted d1.2 is optional.
3. **Gate margin.** Recommended: 2 points, as written in [Gate](#gate).
4. **Order of embedding work.** Recommended: Python API, then MCP server, then entry points.
5. **Default open model licence.** Recommended: Apache-2.0 or MIT weights only. d1 is documented
   as an option with its revenue limit.
6. **Default hosted decision model.** Recommended: name Gemini Decision 1 through
   `CLICKER_DECIDER=opencode CLICKER_DECIDER_MODEL=gemini-decision-1` as the recommended hosted
   model (docs/decision-models.md, measured 2026-12-09); the default stays `typesafe` until the
   maintainer decides, since changing it changes which key a new user needs.
7. **Distilling a hosted model into d1-2B.** System One replies carry every option's probability,
   which suits distillation, but Google's and OpenAI's API terms have barred using outputs to
   build competing models. Recommended: the maintainer checks the Gemini Decision and OpenCode Go
   terms first, and Anthropic's for the training inputs (`evals/train/`, 3,061 decisions written
   by Claude agents, built on 2026-12-09); then fix the kind question (Phase 11 step 2), and only
   then a pilot with a LoRA on this Mac or the maintainer's RTX 5060 Ti 16 GB, kept only if
   d1-2B's accuracy moves clearly from 0.458 toward 0.7 on captured test as well as generated
   test, since the generated training screens come from the same generator. Teacher answers
   collected before the kind fix still map onto it by kind name; review the training records
   where Jev and Gemini disagree with the gold before training. `clicker-eval teachers` builds
   the rows. Measured on v0 test (2026-12-09): in 179
   of d1-2B's 343 misses it answers kind `none` where `click_item` is right, which the kind fix
   may cure without training; on the 9 records all three hosted models miss, d1-2B misses too, so
   its own answers add no labels; Gemini returns full-precision probabilities while Luna and Jev
   round to 0.01, so Gemini is the better soft teacher. Self-training on d1-2B's own answers that
   match gold needs no provider's permission.
   Collection on train0, 2026-12-09, in the main checkout only (results are gitignored): Gemini
   answered all 3,061 (0 errors, 0.904 agreement with gold, $1.34 list, about 13% of a Go month)
   in `evals/results/gemini-decision-1/train.jsonl`. Jev 1.14's first run reached about 2,775
   when the Go 5-hour window ran out and was then killed before it saved anything, so it starts
   over (about $0.75, 7% of a Go month); `clicker-eval run` now saves every answer as it arrives,
   so a rerun after a crash asks only the missing ones. Run it from the main checkout after the
   window resets, in a terminal or under `nohup`, not under an agent's time-limited background
   shell:
   `CLICKER_DECIDER=opencode CLICKER_DECIDER_MODEL=jev-1.14 uv run clicker-eval --data evals/datasets/train0 run jev-1.14 --split train --workers 4`
   (`make train-data` first if `evals/datasets/train0/` is gone). Then `clicker-eval --data
   evals/datasets/train0 teachers gemini-decision-1 jev-1.14 --split train --out
   evals/teachers/train0.jsonl` and review the records both teachers get wrong. Jev 1.13 on v0
   test and the loop is still open: it is not on Go, and the OpenCode API balance was empty; its
   dev answers (free tier) are in `evals/results/jev-1.13-free/dev.jsonl`.

## Risks

- **No open model may pass at 255 options.** Then the project stays on a hosted default with a
  documented open fallback for small screens, and Phase 4 or a stricter perception stage
  becomes the main work.
- **Benchmarks built here can flatter the code built here.** Dataset v0 is mostly generated.
  Hand-labelled public captures and OSWorld keep it honest, and the datasheet states the mix.
- **Calibration does not transfer.** A temperature fitted on our data may be wrong on a user's
  apps. Profiles are versioned with the dataset they were fitted on.
- **One maintainer.** "The world depends on it" needs a second person with merge rights, a
  security contact and a release process that does not live on one laptop. Phase 9 covers the
  process, not the people.
- **Safety scales with adoption.** An MCP server that drives a real computer is a target. The
  policy defaults to allowing nothing, and docs/security.md holds the threat model.
- **Upstream is gone.** jev's API can change or close. The hard dependency is gone. The
  recorded loop-eval replies keep the tests meaningful if the endpoint disappears.

## Manual checks still open

Checks 1, 3, 4 and 5 passed on 2026-12-08. Checks 3 to 5 ran in the simulated computer with a
real Ollama `gemma3:4b` writer; they found the schema-echo and null-string replies, now fixed.
The rest need a person at this Mac and get the maintainer's approval first (AGENTS.md).

2. A long Chrome page scrolled to the middle, Chrome in front: `uv run clicker-inspect "test"
   --no-open` shows no giant shell item, keeps the on-screen links, and reports `offscreen=`
   above zero. Chrome did not answer AppleEvents on 2026-12-08; allow the terminal under System
   Settings > Privacy & Security > Automation > Google Chrome first.
6. The default path with only `ANTHROPIC_API_KEY`.
7. Moving the mouse into the top-left corner mid-click and mid-typing stops the run, with no key
   or button left held.
8. `uv run clicker-listen --allow-app TextEdit`: the Speech Recognition prompt appears once;
   holding right Option and saying "type hello in the open document" types it, and pressing
   right Option during a run stops it. Speech Recognition was not yet allowed on 2026-12-08.
9. A password prompt on screen is seen: run `osascript -e 'do shell script "true" with administrator
   privileges' &`, then within ten seconds `uv run python -c "from typesafe_computer_use import
   macos; print(macos.security_prompt())"` prints `a password or keychain prompt`. Cancel the
   prompt; the same command then prints `None`.
10. Under AeroSpace (tiling, with JankyBorders): a run that uses `focus_window` on a window parked
    on another workspace brings that workspace up, and the next capture reads the tiled window,
    not the bottom-right corner where AeroSpace parks hidden ones. And holding Option while a
    run types "123" into TextEdit types 123 and switches no workspace (AeroSpace binds Option-1
    to 9).

Windows (click, type non-ASCII, scroll, back, open URL; a missed cursor is refused) needs a
Windows machine.

## Unmerged branches

Kept on `origin` for reuse; each needs the change named before it can land.

- `pr/63`: a writer through agent CLIs. A web page's text reaches the prompt and the reply is
  typed, so `opencode run` (shell tool on) and Codex `read-only` (reads local files) allow prompt
  injection. Needs every tool off for every CLI. Claude Code with `--tools ""` is fine.
- `jev-no-wait` (#53): no wait after an action solved 3 of 12 OSWorld tasks against 6 of 6 at 2 s.
- `jev-wait-pick` (#54): builds on `jev-no-wait`; 4, 5 and 5 of 6 against 6 of 6.
- `jev-action-outcome` (#55): at the 2 s wait, 4, 5 and 4 of 6 against 6 of 6; task 9f935cce
  failed in all three batches.

## Sources for the model table

- Liquid AI docs, decision models: https://docs.liquid.ai/lfm/models/decision-models
- Liquid AI blog, open d1: https://www.liquid.ai/blog/d1-open
- LFM Open License guide: https://docs.liquid.ai/lfm/help/model-license.md
- JevK5: https://github.com/allebee/jevk5
- open-alternative-jev: https://github.com/femisapien/open-alternative-jev
- Overview of open alternatives: https://stackness.dev/blog/open-source-alternatives-to-jev-and-what-each-one-actually-replaces
- Laya review: https://flowtivity.ai/blog/laya-open-source-jev-alternative/
