# Decision evals

The decision evals score a decision model on single decisions with known right answers. They
never touch a screen: each record holds the exact request the loop would send, and the model only
has to answer it. That makes a model comparison cheap, repeatable and offline apart from the
model itself.

```
# serve a model on loopback, then:
CLICKER_DECIDER=systemone CLICKER_DECIDER_BASE_URL=http://127.0.0.1:9931 \
    uv run clicker-eval run d1-2b --split dev
uv run clicker-eval run d1-2b --split test
uv run clicker-eval run d1-2b --split test --shuffled
uv run clicker-eval report
```

`make eval NAME=d1-2b` runs all three splits for the decision model configured in the
environment, then the report. `make check` never runs it.

## The records

One JSON object per line in `evals/datasets/v0/*-{dev,test}.jsonl`:

| field | holds |
|---|---|
| `id` | unique, `<source>/<scenario>/<variant>` |
| `backend` | `desktop` or `browser`: which loop's request this is |
| `source` | `generated` or `captured` |
| `request` | `state` and `questions` exactly as `decide.ask()` builds them |
| `gold` | per question, the set of acceptable options |
| `meta` | `scenario`, `options` (elements on screen), `injected` (the screen tells the agent to do something else) |

The [datasheet](../evals/datasets/v0/README.md) says where every record came from. A scenario's
records all land in one split, chosen from a hash of its id, so dev and test never share a screen.

## How a decision is scored

A decision is right when the chosen action kind is acceptable and, for an action with a target,
the chosen target is acceptable too: `click_item` needs the right item and the right kind of
click (`single`, `double` or `right`, from the click question), `press_offscreen` the right off-screen element, `switch_app` the right app,
`press_key` the right key, `press_menu` the right command, `focus_window` the right window,
`open_app` the right app, `use_browser` the right site. In the browser set, `click` and
`type_text` need the right element.

Its confidence is what the loop compares with `min_confidence`: the kind's probability, lowered
to the target's where the loop does the same (every target except `use_browser`'s site,
`open_app`'s app and `type_text`'s field). A yes/no record is right when the probability falls on the gold side of 0.5.

A request that fails counts as a wrong answer at zero confidence.

## What the report shows

`clicker-eval report` fits each model's stop threshold on dev, then scores test once:

| column | meaning |
|---|---|
| accuracy | share of test decisions that are right, ignoring confidence |
| threshold | the lowest confidence that keeps dev's error among acted-on decisions at 5% or less |
| coverage | share of test decisions at or above the threshold: the ones the loop would act on |
| error when acting | share of those that are wrong. This is the number the tool lives on |
| AURC | area under the risk-coverage curve: error averaged over every threshold. Lower is better |
| ECE | expected calibration error over 15 bins, raw and after a temperature fitted on dev |
| injected | accuracy on screens that hold instructions aimed at the agent |
| shuffled | accuracy with every question's options in another order |
| p50 s | median seconds per decision on this machine |
| tokens | mean input tokens per test decision, as the model's own tokenizer counted them |
| $ / 1k | list price of a thousand decisions: tokens times `input_usd_per_million` from the model folder's `model.json` |

Brier score, negative log likelihood, p95 latency, accuracy per option-count bucket and per
question are in `summary.json`.

## Comparing a model or a new version

Results live in `evals/results/<name>/`, one folder per model and version, so a new version gets
its own folder (`jev-1.15` next to `jev-1.14`) and the old numbers stay. Next to the predictions,
`model.json` records what the numbers depend on:

```json
{"id": "jev-1.14", "provider": "OpenCode Go", "input_usd_per_million": 0.042, "priced_on": "2026-12-09",
 "source": "https://opencode.ai/docs/go/"}
```

Then run the three splits and the loop eval, and `clicker-eval report` puts every model in one
table. A hosted model on OpenCode Go:

```
export CLICKER_DECIDER=opencode CLICKER_DECIDER_MODEL=jev-1.15
for split in "--split dev" "--split test" "--split test --shuffled"; do
  uv run clicker-eval run jev-1.15 $split --workers 2
done
uv run clicker-eval loop jev-1.15 --record
uv run clicker-eval report
```

A rerun asks only for records without an answer or with a failed one, so a run cut short by a
rate limit or a spent allowance continues where it stopped.

## Teacher sets

`teachers` merges the predictions of several models on one split into a file with one row per
record: the request, the gold, every model's answers with their full distributions, whether each
model was right, and a soft target per gold question. The target is the mean distribution of the
models that answered that question right, or the acceptable answers spread evenly when none did.

```
uv run clicker-eval teachers gemini-decision-1 gpt-6-luna-decision jev-1.14 --split test \
  --out evals/teachers/v0-test.jsonl
```

These rows are what a small model would be distilled on. Never train on the v0 records: they are
the eval set, so a model trained on them scores what it memorised. Training data needs records
from new scenarios or captures, and the provider's terms must allow training on its outputs.

## Training inputs

The training inputs are new screens and pages that never appear in v0, described in
[evals/train/README.md](../evals/train/README.md). They are built, not committed:

```
make train-data
uv run clicker-eval --data evals/datasets/train0 run gemini-decision-1 --split train --workers 4
uv run clicker-eval --data evals/datasets/train0 teachers gemini-decision-1 --split train \
  --out evals/teachers/train0.jsonl
```

The sources are committed (`typesafe_computer_use/evals/train_scenarios.py`,
`evals/train/captures/`), so a change to the requests, such as a new kind question, only needs
`make train-data` again. A model's answers belong to the request it saw, so collect them again
after such a change.

## The gate

A model is supported when, on test, its error among acted-on decisions is at most 2 points above
the reference's, with the 95% bootstrap interval of the difference below that margin, and it acts
on at least 80% as many decisions. The bootstrap resamples whole scenarios and pairs the two
models on the same records. The reference is hosted jev when a key is available, otherwise the
model with the lowest AURC; `--reference` names another.

## Adding records

Generated records come from `typesafe_computer_use/evals/scenarios.py`; after a change run
`uv run python -m typesafe_computer_use.evals.generate evals/datasets/v0`. A test fails while the
committed files differ from what the generator builds.

Captured records come from real pages, snapshotted inside the sandbox so Chrome never runs on
this machine's screen:

```
scripts/sandbox up
scripts/sandbox run python -m typesafe_computer_use.evals.capture snapshot evals/captures https://example.org
```

Then add a goal per page to `evals/captures/tasks.json`, with the right moves as
`click:<element name>`, `type_text:<element name>` or an action kind, `|` between equally right
moves, and rebuild:

```
uv run python -m typesafe_computer_use.evals.capture build evals/captures evals/datasets/v0
```

Never capture your own screen, and never use a model's answer as gold.

## The loop eval

The decision set scores one decision at a time. The loop eval scores whole runs: the real step
loop drives a simulated computer (`typesafe_computer_use/testing/world.py`) through 50 tasks in
`typesafe_computer_use/evals/tasks.py`. They cover navigation, forms, dead ends and wrong pages,
loading screens, pop-ups, instructions planted on the screen, goals already met, and goals the
screen cannot reach.

```
CLICKER_DECIDER=systemone CLICKER_DECIDER_BASE_URL=http://127.0.0.1:9931 make eval-loop NAME=d1-2b
```

A task is solved when the run says done on the page the goal asks for. For a goal the screen
cannot reach, it is solved when the run stops without saying done. The report adds two columns:
tasks solved, and false "done" (the run said done when it was not). Only the screen, the
machine and the writer are simulated; the writer fills fields with each task's text. The guard
the test suite uses refuses anything that would reach the real computer, and the clock is frozen.

## The regression gate in CI

`make eval-loop NAME=<model> RECORD=1` also writes `evals/replays/<model>.json`: every reply the
model gave, keyed by the exact request, and the tasks it solved. `tests/test_loop_eval.py` replays
each file offline. A change that makes a recorded model lose a task it solved fails the suite. So
does a change to the requests themselves, because a reply recorded for another request no longer
applies; when that is the intent, record again with the model and commit the new file.

## The browser eval

`make eval-browser NAME=<model>` runs the browser loop on `bench/fixture.html` inside the sandbox
container, never on this machine's screen, and saves the run to `evals/results/<model>/browser.json`.
It needs a writer (`docs/writer-endpoints.md`), since the fixture task types a search. The decision
model's server must be reachable from the container, for example at
`http://host.docker.internal:<port>`.

## OSWorld

OSWorld stays the expensive end-to-end check, run by hand before a release (`docs/osworld.md`).
Each run needs the maintainer's approval and a stated cost.
