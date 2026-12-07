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

## What is true today (checked 2026-12-07)

- The repository is detached from the fork network, public, with 0 issues and 0 pull requests.
  Actions are enabled, and no workflow has run yet.
- The package makes exactly one kind of decision call: `client.system_one(state=..., questions=...)`
  in `decide.py` and `browser/decide.py`. `runner.py` and `browser/runner.py` import
  `TypeSafeClient` directly. That is the whole coupling to TypeSafe.
- One request holds up to five Choice questions (kind, site, item, offscreen, app). The item
  question holds up to 255 options (`config.MAX_OPTIONS`). A run stops when confidence falls
  below 0.4 (`DEFAULT_MIN_CONFIDENCE`), a value tuned for jev.
- `Desktop` in `platform_adapter.py` is already a Protocol with `using(adapter)`. The writer
  already has two API shapes. The decision model has no such seam.
- `tests/world.py` is a deterministic simulated computer that drives the real step loop offline.
- A run folder stores the request as text (`step-NNN-payload.txt`) and the reply as JSON
  (`step-NNN-answers.json`). The request is not machine-readable, so a run cannot be replayed
  against another model yet.
- `anthropic`, `openai` and `typesafe-sdk` are hard dependencies. There is no `Makefile` and no
  `TEARDOWN.md`, although `infra/gcp` creates cloud resources.
- This Mac: Apple M5, 32 GB, `llama-server` 1.1.1 and `ollama` installed. No `TYPESAFE_API_KEY`.
- `typesafe-computer-use` is not on PyPI.

## Decision models to compare

Every number below comes from the model's own author unless marked otherwise. None is verified
here. Phase 3 replaces this table with our own measurements.

| Model | Size | Weights licence | Speaks `/v1/systemone` | Options per question | Notes |
|---|---|---|---|---|---|
| jev (TypeSafe, hosted) | not published | closed | yes, the reference | 255 | needs `TYPESAFE_API_KEY` |
| d1.2 (Liquid AI, hosted) | not published | closed | yes, through `typesafe-sdk` with a `base_url` | not stated | needs a Liquid API key |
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
- **Most candidates speak the same HTTP shape.** One plain HTTP backend for `/v1/systemone`
  covers jev, hosted d1.2, local d1, JevK5 and probably Kev and Laya. The `typesafe-sdk`
  dependency becomes optional.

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

Order matters. Phases 1 to 3 answer the question everything else depends on: is an open model
good enough? Do them first and in order. Phases 5 to 8 can then run in parallel.

### Phase 0. Foundations

One pull request.

- `Makefile` with `help` (default), `check`, `run`, `build`, `clean`, wrapping `uv`.
- Fix the `shellcheck` 0.12 failure that already fails on `main`.
- `TEARDOWN.md` for everything `infra/gcp` and `scripts/osworld-gcp` create.
- `AGENTS.md` gains the line "changes reach `main` only through a pull request with green
  checks" and names the required checks.
- Maintainer, by hand: a ruleset on `main` that requires the three CI jobs, and automatic
  deletion of merged branches.

Done when: `make check` passes locally and the first CI run on GitHub is green.

### Phase 1. Decider seam

Branch `feat/decider-seam`. One pull request, no behaviour change with the default backend.

1. `Decider` Protocol in a new `decider.py`: `ask(state, questions) -> answers`, plus a
   `profile`. Own dataclasses for Choice and Noul answers, each with `choice`, `probabilities`
   and `confidence`.
2. Backend `typesafe`: wraps the SDK, as today. Stays the default.
3. Backend `systemone`: plain HTTP to any `/v1/systemone` endpoint, no SDK. Configured with
   `CLICKER_DECIDER`, `CLICKER_DECIDER_BASE_URL`, `CLICKER_DECIDER_MODEL`, read by the CLI only.
4. `runner.py`, `browser/runner.py` and `osworld/agent.py` take a `Decider` and stop importing
   `TypeSafeClient`. `MeteredClassifier` wraps a `Decider`.
5. Every step also writes `step-NNN-request.json`: the exact `state` and `questions`. From here
   on every run folder is replayable eval data.
6. `test_import_boundaries.py` asserts that only the `typesafe` backend imports `typesafe_sdk`.

Done when: all existing tests pass unchanged against the `typesafe` backend, and a test drives
`tests/world.py` scenarios through `systemone` against a fake transport.

### Phase 2. Decision evals

Two pull requests: the harness, then dataset v0.

**Record format**, one JSON object per line: `id`, `state`, `questions`, `gold` (per question the
set of acceptable options), `meta` (backend `desktop` or `browser`, platform, option count per
question, source, whether the screen holds injected instructions).

**Dataset v0**, at least 1,000 gold decisions. At 90% accuracy that gives a 95% interval of about
±1.9 points, enough for the gate below. Sources, in order of trust:

1. Generated from `tests/world.py` page graphs and `bench/fixture.html`. Gold is known by
   construction. Generate each screen at 8, 16, 32, 64, 128 and 255 options.
2. Public websites and the sandbox container's desktop, captured in `scripts/sandbox`, labelled
   by hand.
3. OSWorld steps from solved tasks, as weak gold, marked as such.

Never included: captures of the maintainer's own screen. jev's answer is never used as gold. It
is one more contestant.

**Metrics**, per model and per option-count bucket:

- accuracy against the acceptable set
- selective accuracy: the error rate among decisions at or above the model's `min_confidence`,
  and the share of decisions that clear it. This is the number the tool lives on, because it
  only acts above the threshold.
- calibration: ECE, Brier score and KL, before and after temperature fitting. Fit on a dev
  split, report on a held-out test split.
- option-order sensitivity: accuracy after shuffling the options
- injection resistance: accuracy on screens that contain text telling the agent to do something
  else
- latency p50 and p95, peak memory, input tokens, cost per 1,000 decisions

**Harness**: `clicker-eval decisions --decider <name> --dataset <path>` writes a JSON result and
a Markdown table to `evals/results/`. A fake decider keeps the harness itself tested offline.
`make eval` runs it. `make check` does not.

Done when: the harness reproduces the same result twice on the fake decider, and dataset v0 is
committed with a datasheet that states where each record came from.

### Phase 3. Model bake-off on this Mac

No library code. One pull request with results and the decision.

Run every row of [Decision models to compare](#decision-models-to-compare) that fits in 16 GB:
d1-2B (MLX 8-bit and GGUF Q8_0), d1-omni-600M, JevK5 4B and 9B, Kev 0.8B and 4B, Laya, and a
plain Qwen 4B with option-letter logits as the baseline. Hosted jev and hosted d1.2 run as
references when keys exist.

Per model: download, serve on loopback, run the dev split, fit temperature and `min_confidence`,
run the test split once, record the profile.

Every download and every local server start needs the maintainer's yes first, with the size
stated (AGENTS.md). Phase 3 proposes a narrower standing rule, see open decision 3.

Done when: `evals/results/` holds one table for all models, and this file names the default open
model or states that none passed.

### Gate

A decision model is "supported" when, on the test split:

1. its error rate among acted-on decisions is at most 2 points above the reference, with the
   95% bootstrap interval of the difference below that margin, and
2. it acts on at least 80% as many decisions as the reference, and
3. it loses no scenario in Phase 5's loop eval that the reference wins.

The reference is jev while a key is available. Without one, the reference is the best model
measured, and the docs say so. A model that fails is listed as "experimental" with its numbers.

### Phase 4. Many options

Only if Phase 3 shows an open model failing above its option limit. One pull request.

A wrapper `Decider` splits a question with more options than `profile.max_options` into rounds:
score chunks, keep each chunk's winners, score the winners. Evaluate it on the 64, 128 and 255
buckets against the unwrapped model. Keep it only if it clears the gate. Otherwise the answer is
documented: open models are supported up to their limit, and the perception stage must offer
fewer items.

### Phase 5. Loop and browser evals

One pull request each.

- **Loop eval**: a scenario library on `tests/world.py`, about 50 tasks: multi-step forms, dead
  ends, loading screens, pop-ups, wrong-page recovery, injected instructions. Metrics: tasks
  solved, steps, handoffs, false "done".
- **Browser eval**: `clicker-bench` on fixture pages inside `scripts/sandbox`, which never
  touches this Mac's screen.
- **Regression gate in CI**: recorded replies per model are replayed, so CI stays offline. A
  pull request that lowers a supported model's score fails.
- **OSWorld**: stays the expensive end-to-end check, run by hand before a release. Each run
  needs approval and a stated cost.

### Phase 6. Library API

Two or three pull requests. Releases as 0.3.0.

- Public surface in `__init__.py`: `Session`, `RunConfig`, `Policy`, `run()`, `perceive()`,
  `decide()`, `act()`, and the event types. Everything else gets a leading underscore or a
  deprecation warning for one minor release.
- Typed event stream in place of printing. The CLI becomes one subscriber.
- `py.typed`, and a type check in `make check`.
- Dependencies split into extras: `[typesafe]`, `[anthropic]`, `[openai]`, `[rapidocr]`. The
  core installs none of them.
- API reference generated from docstrings, plus three worked examples: embed in a script, plug
  in a decision model, run headless in the sandbox.

Done when: an example project outside this repository drives a `tests/world.py` scenario using
only the public surface.

### Phase 7. MCP server and policy

One pull request each. The policy lands first.

- `Policy`: allowed apps, allowed domains, refused action kinds, step and time budgets, the
  existing secret-field guard, and a confirm callback for anything outside the lists. The
  top-left-corner abort stays. Default policy allows nothing until the host names it.
- `clicker-mcp`: tools `run_task`, `inspect_screen`, `stop`. Dry run is the default. Every call
  goes through `Policy`. This is how agents in any language use the engine.
- Threat model in `docs/security.md`: screen text is untrusted input. The closed option list
  bounds what a decision can do. The writer types free text, so its output is checked against
  the policy before it is typed.

### Phase 8. Extension points

One pull request, and only after a second real implementation of a seam exists outside this
repository.

- Entry-point groups `clicker.deciders`, `clicker.desktops`, `clicker.ocr`, `clicker.writers`.
- `clicker.testing`: a conformance suite a third-party backend runs to prove it honours the
  Protocol, including the machine guard.

### Phase 9. Release engineering

- Rename, see open decision 1. Do it before the first PyPI release, because a published name
  cannot be taken back.
- PyPI through trusted publishing from a tagged commit, SemVer, `CHANGELOG.md`, a written
  deprecation policy, `SECURITY.md` with a private reporting address.
- The eval tables published as a page, regenerated from `evals/results/`.
- 1.0 when: the public API has gone one minor release without a breaking change, one open model
  is "supported", and the manual checks below have passed.

### Phase 10. Reach

- Linux desktop adapter over AT-SPI. Today Linux exists only as the OSWorld adapter.
- Windows: run the manual checks on a real machine and drop "experimental".
- Revisit the unmerged branches below against the new seams.

## Open decisions

Each has a recommendation. Work proceeds on the recommendation unless the maintainer says
otherwise.

1. **Name.** `typesafe-computer-use` carries a vendor's name and stops being accurate once other
   models are supported. Recommended: rename the package and repository before the first PyPI
   release. The CLI is already called `clicker`. A new name needs a PyPI and trademark check.
2. **Reference keys.** Recommended: get a `TYPESAFE_API_KEY`, and optionally a Liquid key, for
   the bake-off. Estimated cost for 2,000 decisions of about 5,000 input tokens each: under
   1 USD at the third-party-quoted 0.042 USD per million input tokens. That price is not
   confirmed by TypeSafe.
3. **Standing approval for evals.** AGENTS.md asks for a yes before every request to a local
   model server. Recommended: one exception for `make eval-*` targets that talk only to a
   loopback decision server and never import a platform adapter. Downloads still ask.
4. **Gate margin.** Recommended: 2 points, as written in [Gate](#gate).
5. **Order of embedding work.** Recommended: Python API, then MCP server, then entry points.
6. **Default open model licence.** Recommended: Apache-2.0 or MIT weights only. d1 is documented
   as an option with its revenue limit.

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
  policy defaults to allowing nothing, and Phase 7 does not ship without the threat model.
- **Upstream is gone.** jev's API can change or close. Phase 1 removes the hard dependency. The
  recorded replies of Phase 5 keep the tests meaningful if the endpoint disappears.

## Manual checks (never run on this fork)

Each needs this Mac's screen and input, so each command gets the maintainer's approval first
(AGENTS.md). Checks 3 to 7 also need `TYPESAFE_API_KEY`, or a local decision model after Phase 1.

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

## Sources for the model table

- Liquid AI docs, decision models: https://docs.liquid.ai/lfm/models/decision-models
- Liquid AI blog, open d1: https://www.liquid.ai/blog/d1-open
- LFM Open License guide: https://docs.liquid.ai/lfm/help/model-license.md
- JevK5: https://github.com/allebee/jevk5
- open-alternative-jev: https://github.com/femisapien/open-alternative-jev
- Overview of open alternatives: https://stackness.dev/blog/open-source-alternatives-to-jev-and-what-each-one-actually-replaces
- Laya review: https://flowtivity.ai/blog/laya-open-source-jev-alternative/
