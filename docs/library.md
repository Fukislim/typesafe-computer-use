# Library

The engine behind `clicker` runs inside your own program as well. You pass the models and the
settings, you subscribe to events, and you get a `Result` back. The library never prints and
never reads a key from the environment; the CLI does both and is one subscriber among others.

## Install

Until the first PyPI release, install from the repository:

```
uv add git+https://github.com/Fukislim/typesafe-computer-use
uv add "typesafe-computer-use[anthropic] @ git+https://github.com/Fukislim/typesafe-computer-use"
```

The core installs no model SDK. Extras add one each:

| extra | adds | needed for |
|---|---|---|
| `anthropic` | the Anthropic SDK | a writer on Anthropic's API, or any endpoint that speaks it |
| `openai` | the OpenAI SDK | a writer on an OpenAI-compatible endpoint (LM Studio, Ollama) |
| `mcp` | the MCP SDK | `clicker-mcp`, the [MCP server](mcp.md) |
| `rapidocr` | RapidOCR | OCR on Linux, where the macOS and Windows engines are missing |

A missing extra fails with the install command to run, at the moment it is first needed.

## Drive a goal

```python
from typesafe_computer_use import Policy, Session, SystemOne, printer

policy = Policy.allowing(apps=["Google Chrome"], domains=["example.com"])
session = Session(SystemOne("http://127.0.0.1:9931"), on_event=printer, policy=policy)
result = session.run("open the pricing page", act=True)
print(result.outcome, result.actions, result.folder)
```

`run` acts on the machine only with `act=True`, and only in the apps and sites the policy
names. Without it the first decision is made and
reported, and nothing is touched. Every capture, request and answer lands in `result.folder`
(see [run folder](run-folder.md)).

`Session` takes:

| field | default | meaning |
|---|---|---|
| `decider` | required | the decision model, see below |
| `writer` | `None` | free text and the final answer, see below; without one, typing and answers are off |
| `browser` | `"Google Chrome"` | the browser `use_browser` opens |
| `email` | `None` | what the `type_email` action types |
| `ask` | `None` | puts the writer's question to a person; `None` when nobody is there |
| `on_event` | ignore | your subscriber |
| `policy` | allows nothing | the apps and sites a run may touch, refused actions, budgets ([security](security.md)) |
| `runs` | `runs/` | where run folders go |
| `name_icons` | `False` | have the writer name controls with no label and no text: one request per layout, a crop of the screen, only with a writer that reads images ([how a step works](how-a-step-works.md#icons-with-no-name)) |

`run` takes the goal and `act`, `steps`, `handoffs`, `delay`, `min_confidence` (the decider's
profile value when left out), `out` (a run folder of your choosing) and `stop`, asked before
every step, which ends the run as aborted when it returns True.

`Result` holds `outcome` (`done`, `nothing helps`, `low confidence`, `stalled`, `stuck`,
`step limit`, `dry run`, `security prompt`, or `aborted (...)`), the writer's `answer` and whether it judged the
goal `achieved`, the `actions` taken in order, and the run `folder`.

## Events

`on_event` receives every event in order:

| event | when | fields |
|---|---|---|
| `Message` | each line of the run log | `text`, `echo` (false for a line the terminal already shows) |
| `Decided` | a decision was made, before it is carried out | `step`, `kind`, `confidence`, `chosen` |
| `Acted` | an action ran | `step`, `action` |
| `HandedOff` | the writer sent the decision model back with a focus | `step`, `outcome`, `focus` |
| `Stopped` | the run ended, always last | `outcome`, `actions`, `answer`, `achieved` |

`printer` prints the `Message` lines as the CLI does.

## Plug in a decision model

Anything with a `profile` and a `system_one` method is a decision model (`Decider`):

```python
class Mine:
    profile = Profile("mine", max_options=255, min_confidence=0.5)

    def system_one(self, *, state, questions, model=None) -> Reply: ...
```

Each question is a `Choice` (a closed list of options, `criteria`, keyed by option) or a
`Noul` (a yes/no check). Answer a `Choice` with a `ChoiceAnswer` (the option, a probability per
option, and a confidence) and a `Noul` with a `NoulAnswer`. Raise `DeciderError` when the
model cannot answer; it propagates out of `run`, after the `Stopped` event. `max_options` is the most options one
question may hold, and `min_confidence` the confidence below which a decision stops the run.
Fit it on the [decision evals](evals.md) before trusting it.

`SystemOne` speaks the System One wire format over HTTP, `Letters` turns an open LLM
served by llama.cpp into a decision model, and `Chat(writer)` asks any writer's chat model through
a JSON schema, with a confidence that is the model's own opinion rather than a calibrated one. `Knockout(decider)` lets a model that takes few
options answer a question with many, in rounds, and `SecondOpinion(first, second)` asks two
models at once and stops where they disagree; see [decision models](decision-models.md).

## Plug in a writer

The writer composes the text to type, a URL to open, and the final answer. `make_writer` builds
one from `WriterSettings`; nothing comes from the environment:

```python
from typesafe_computer_use import WriterSettings, make_writer

hosted = make_writer(api_key=my_anthropic_key)
local = make_writer(WriterSettings(base_url="http://localhost:11434", model="gemma3:4b", answer_model="gemma3:4b"))
lm_studio = make_writer(WriterSettings(api="openai", base_url="http://localhost:1234/v1", model="qwen3-4b", vision=False))
```

`WriterSettings` holds the API (`anthropic` or `openai`), the endpoint, the writing and answering
models, whether the answer model sees the screenshot, and the reasoning effort for an OpenAI-API
model. Any client with `messages.create` the Anthropic way is a `Writer` too; a bare one runs with
the default settings. See [writer endpoints](writer-endpoints.md) for which servers work.

## A browser without a screen

`typesafe_computer_use.browser` drives a Chrome of its own through the DevTools protocol, with
no screen permission and no OCR:

```python
from typesafe_computer_use.browser import Chrome, run_goal

with Chrome() as chrome, chrome.attach() as session:
    result = run_goal(
        session,
        decider,
        "open the docs",
        start_url="https://example.com",
        policy=Policy.allowing(domains=["example.com"]),
        on_event=printer,
    )
```

See [browser backend](browser-backend.md).

## Test your integration

`typesafe_computer_use.testing` is the kit the project's own tests use:

- `testing.world`: a simulated computer (`World`, `Page`), a scripted decision model
  (`FakeDecider`, `scripted`) and writer (`FakeWriter`).
- `testing.guard`: `refuse_real_machine` fails any call that would reach the real screen,
  input, processes or network, so a test cannot take over the machine by mistake.
- `testing.conformance`: `problems(decider)` lists every way a decision model breaks the
  contract ([decision models](decision-models.md#writing-a-backend)).

[`examples/own_decision_model.py`](../examples/own_decision_model.py) shows both together.

## Examples

- [`examples/embed_in_a_script.py`](../examples/embed_in_a_script.py): drive this Mac from a script.
- [`examples/own_decision_model.py`](../examples/own_decision_model.py): a decision model of
  your own, tried on the simulated computer. Runs anywhere, offline.
- [`examples/headless_in_the_sandbox.py`](../examples/headless_in_the_sandbox.py): a goal in
  a headless Chrome inside the [sandbox](sandbox.md).

## Reference and stability

`make docs` writes the API reference, generated from the docstrings, to `site/`.

The names exported from `typesafe_computer_use`, `typesafe_computer_use.browser` and
`typesafe_computer_use.testing` are the public API. Every other module is internal and may
change in any release. Before 1.0 a minor release may break the public API; the changelog says
how to move.

The library reads no environment. Only the commands do: `CLICKER_WRITER_*` and
`CLICKER_ANSWER_*` ([writer endpoints](writer-endpoints.md)) become a `WriterSettings` there.
