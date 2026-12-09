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
| `CLICKER_DECIDER_API_KEY` | a Bearer key for a `systemone` server that checks one |
| `CLICKER_DECIDER_MAX_OPTIONS` | the most options one question may hold |
| `CLICKER_MIN_CONFIDENCE` | stop below this confidence; `--min-confidence` overrides it |

The 0.4 confidence threshold was tuned for jev. Another model calibrates differently and needs
its own threshold; the decision evals fit one per model.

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
