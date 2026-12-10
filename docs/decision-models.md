# Decision models

Every decision the loop makes is one System One request: a `state` (what is on screen, the goal,
what was tried) and named questions, each answered with a probability per option. Any model that
answers it can drive the loop. `CLICKER_DECIDER` picks the backend; nothing else in the package
knows which one is in use.

| `CLICKER_DECIDER` | what it talks to | needs |
|---|---|---|
| `typesafe` (default) | TypeSafe's hosted jev | `TYPESAFE_API_KEY`; `TYPESAFE_BASE_URL` and `TYPESAFE_DEFAULT_MODEL` are honoured |
| `liquid` | Liquid AI's hosted d1 (`d1.2` by default) | `LIQUID_API_KEY` |
| `opencode` | the decision models on an [OpenCode Go](https://opencode.ai/docs/go/) plan: `jev-1.14` (default), `gemini-decision-1`, `gpt-6-luna-decision` | `OPENCODE_API_KEY`, sent only to opencode.ai; `CLICKER_DECIDER_MODEL` picks the model |
| `systemone` | any `/v1/systemone` server: llama.cpp serving d1 or Laya, `kev.serve` for Kev | `CLICKER_DECIDER_BASE_URL` |
| `letters` | an open chat model served by llama.cpp's `llama-server`, read from its answer letters' probabilities (JevK5, Qwen) | `CLICKER_DECIDER_BASE_URL` (default `http://127.0.0.1:8080`), `CLICKER_DECIDER_TEMPERATURE` |
| `chat` | any chat model the writer reaches (Anthropic, an OpenAI-compatible server, the `claude` command), asked through a JSON schema | the writer's settings ([writer endpoints](writer-endpoints.md)); the model is `CLICKER_DECIDER_MODEL`, else the writer's own |

Shared settings:

| variable | purpose |
|---|---|
| `CLICKER_DECIDER_MODEL` | the `model` field sent, and the name logged and recorded |
| `CLICKER_DECIDER_API_KEY` | a Bearer key for a `systemone` or `letters` server that checks one (`llama-server --api-key`) |
| `CLICKER_DECIDER_MAX_OPTIONS` | the most options one question may hold |
| `CLICKER_MIN_CONFIDENCE` | stop below this confidence; `--min-confidence` overrides it |
| `CLICKER_SECOND_OPINION` | a second model on the same backend that must agree before an action runs; see [A second opinion](#a-second-opinion) |

The 0.4 confidence threshold was tuned for jev. Another model calibrates differently and needs
its own threshold; the decision evals fit one per model.

## Hosted models compared

Measured on 2026-12-10 on dataset v0, through OpenCode Go (`CLICKER_DECIDER=opencode`). The full
table, with every model, is [evals/results/README.md](../evals/results/README.md); each model's
price and its source are in `evals/results/<model>/model.json`.

| model | test accuracy | right kind | injected screens | AURC | loop solved | tokens per decision | $ per 1k decisions |
|---|---|---|---|---|---|---|---|
| `gemini-decision-1` | **0.954** | **0.970** | 0.915 | **0.006** | **47/50** | 4,273 | 0.43 |
| `gpt-6-luna-decision` | 0.934 | 0.947 | **0.927** | 0.011 | 37/50 | 3,818 | ≤ 0.38 |
| `jev-1.13-free` | 0.913 | 0.937 | 0.829 | 0.020 | not yet | 5,831 | 0, with a daily limit |
| `jev-1.14` | 0.907 | 0.942 | 0.878 | 0.023 | 41/50 | 5,831 | 0.24 |
| `jevk5-9b-knockout` (open, the most accurate open model; 16 s per decision on an L40S GPU) | 0.804 | 0.886 | 0.768 | 0.091 | 35/50 | 36,004 | 0 |
| `d1-2b` (open, 1 to 2 s per decision on this Mac) | 0.675 | 0.785 | 0.598 | 0.169 | 29/50 | 4,308 | 0 |

- Gemini Decision 1 is the one to use: it makes the best single decisions and finishes the most
  loop tasks, with no false "done".
- GPT-6 Luna Decision is the hardest to steer with text planted on the screen, but in the loop
  6 of its 13 failed tasks stalled without progress and 6 stopped on low confidence. It lost 1.5
  points when the stop kinds moved to the front of the kind question (see OBSERVATIONS.md). It
  refuses some questions outright (`{"type": "refusal"}`), which `SystemOne` turns into an
  unanswered question. Its price is an upper bound: prompts over 1,024 tokens are cached and the
  cached part costs a tenth.
- Jev 1.14 costs about 40% less per decision than Gemini, for 5 points of accuracy and 6 loop
  tasks. Its tokenizer counts about a third more tokens for the same request. Jev 1.13 on
  OpenCode's free tier (`CLICKER_DECIDER_BASE_URL=https://opencode.ai/inference/systemone`) is as
  accurate but easier to steer with planted text, and costs nothing up to its daily limit.
- On a Go plan, decision models count at list price against a monthly limit of $10 ($40 on Go
  Plus). The 5-hour window holds 20% of that and the week 50%. The full eval of one model (dev,
  test, shuffled test and the loop, about 1,800 decisions) costs about $0.4 to $0.8, or 4 to 8% of
  a Go month. Every reply's `usage.opencode.allowance` shows six times `list_cost`; that is the
  meter's own unit, not dollars.
- Thresholds fitted on dev for at most 5% error when acting: Gemini 0.28, Jev 1.14 0.36, Luna
  0.24. `CLICKER_DECIDER=opencode` uses them by default and the loop numbers above ran at them;
  any other model starts at 0.4, and `CLICKER_MIN_CONFIDENCE` overrides. d1-2b ran its loop at
  0.4: at its fitted 0.80 it stops on low confidence before the first step in 34 of 50 tasks and
  solves 13.

To compare a new model or version, see [Comparing a model or a new version](evals.md#comparing-a-model-or-a-new-version).

## Local models

Each runs on this machine's loopback address and never leaves it.

```
# Liquid AI d1-2B (LFM Open License: free for commercial use under 10M USD annual revenue)
llama-server -hf LiquidAI/d1-2B-GGUF:Q8_0 -b 8192 -ub 8192 --port 9931
CLICKER_DECIDER=systemone CLICKER_DECIDER_BASE_URL=http://127.0.0.1:9931 uv run clicker "..."

# JevK5 4B (Apache-2.0): up to 16 options per question
llama-server --hf-repo alibiserikbay/JevK5-GGUF --hf-file jevk5-4b-v0.3-Q8_0.gguf -c 8192 -ngl 99
CLICKER_DECIDER=letters CLICKER_DECIDER_TEMPERATURE=1.22 CLICKER_DECIDER_MAX_OPTIONS=16 uv run clicker "..."
```

## Any chat model

`chat` sends each request as one message to the writer's endpoint, with a JSON schema that
limits each question's pick to its own labels. The model names its pick, its confidence in it, and
the other labels it weighed with a probability each. The pick's probability is that confidence;
the others share what is left. The state is screen text, so the reply is checked like any
untrusted input: a pick outside the labels or a number that is no probability fails the request
with `DeciderError`, and a weighed label that was not offered is dropped.

Its confidence is the model's own opinion of itself, not a calibrated probability. Its
`min_confidence` is 0.7, a starting guess rather than a fit: run the decision evals and set
`CLICKER_MIN_CONFIDENCE` to the threshold they fit for that model. Every decision is a chat
request, slower and dearer than jev.

```
# gemma3:4b on Ollama's OpenAI-compatible API
CLICKER_DECIDER=chat CLICKER_DECIDER_MODEL=gemma3:4b \
  CLICKER_WRITER_API=openai CLICKER_WRITER_BASE_URL=http://127.0.0.1:11434/v1 uv run clicker "..."
```

In a program, hand it a writer: `Chat(make_writer(settings))`, with `model=` to ask another model
than the writer's.

## More options than a model takes

A screen can hold up to 255 items; JevK5 and the letters backend take 16 options per question.
When a model's `max_options` is below 255, `CLICKER_DECIDER` wraps it in `knockout.Knockout`: a
question with too many options is split into near-equal runs in screen order, each run is asked,
and the runs' winners are asked once more. An option's probability is its share of its run times
its winner's share of the final, so the confidence the loop compares with its threshold covers
both rounds. A big question costs two requests instead of one.

## A second opinion

For runs where a wrong action costs more than a stop, `CLICKER_SECOND_OPINION=<model>` asks a
second model on the same backend the same questions at the same time
(`second_opinion.SecondOpinion`). A choice both models make keeps the first model's answer and
confidence. A choice they split on keeps the first model's pick at confidence 0, so the loop
stops there. A yes-or-no answer is the mean of both.

```
CLICKER_DECIDER=opencode CLICKER_DECIDER_MODEL=gemini-decision-1 CLICKER_SECOND_OPINION=gpt-6-luna-decision uv run clicker "..."
```

Measured on dataset v0 on 2026-12-10, Gemini Decision 1 with GPT-6 Luna Decision as the second:

| | acts on | wrong when acting (dev / test) | loop solved | $ per 1k decisions |
|---|---|---|---|---|
| Gemini alone | 100% | 4.6% / 4.6% | 47/50 | 0.43 |
| Gemini acting on its own most confident 91% | 91% | 1.4% / 2.4% | | 0.43 |
| Gemini with Luna as second opinion | 91% | 1.7% / 1.2% | 42/50 | 0.81 |

Of the 139 screens with planted text, Gemini alone is wrong on 9; on the 123 where Luna agrees
it is wrong on 2. The error counts are small (13 in 929 acted-on decisions), so read the size of
the gain as indicative. The cost is the second model's price and 5 loop tasks that now stop on
low confidence. Both requests run at once, so a decision takes as long as the slower model.

## Writing a backend

A backend is any object with a `profile` (`decider.Profile`: name, `max_options`,
`min_confidence`) and a `system_one(*, state, questions, model=None)` method that returns a
`decider.Reply`. Questions are `decider.Choice` and `decider.Noul`; answers are
`decider.ChoiceAnswer` and `decider.NoulAnswer`. `question_to_wire` and `answer_from_wire` convert
to and from the JSON every System One server speaks.

Prove it keeps the contract with the conformance suite, in your own tests:

```python
from typesafe_computer_use.testing.conformance import problems


def test_my_backend_conforms():
    assert problems(MyBackend()) == []
```

It sends an action question, an item question as large as the backend's `max_options`, and a
yes/no check, with the screen, input and other processes refused while it runs. It names every
broken promise: an option that was not offered, a question left unanswered, a probability
outside 0 to 1, an exception other than `DeciderError`, a reach for the machine.

### Ship it as a package

Name a factory in the `clicker.deciders` entry-point group of your package:

```toml
[project.entry-points."clicker.deciders"]
word = "word_decider:factory"
```

Once the package is installed, `CLICKER_DECIDER=word` calls `factory(env)` with the environment
and uses the backend it returns. `CLICKER_DECIDER_MAX_OPTIONS` and `CLICKER_MIN_CONFIDENCE` still
override its profile. A name the package picks that is built in already is ignored.
