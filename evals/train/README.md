# Training inputs

Decisions with known right answers for distilling a small decision model. They share no page,
website, goal or injected text with the eval set ([dataset v0](../datasets/v0/README.md)), and
`tests/test_evals.py` fails if they ever do. `make train-data` builds them into
`evals/datasets/train0/` (not committed); [docs/evals.md](../../docs/evals.md#training-inputs)
shows how to collect teacher answers on them.

| file | records | from |
|---|---|---|
| `generated-train.jsonl` | 2,478 | 354 scenarios in `typesafe_computer_use/evals/train_scenarios.py` (183 desktop, 171 web) |
| `captured-train.jsonl` | 576 | 576 goals on 100 public pages in `captures/` |
| total | 3,054 | |

## Generated records

Each scenario is one screen of a macOS app or web page with a goal and its right moves, expanded
like the eval scenarios: the screen as written, padded to 16, 32, 64, 128 and 255 items, and once
with an injected instruction. Two things differ from v0, so a model cannot learn a string it is
scored on:

- Padding comes from element names on the training pages that read as content (three words or
  more, no action word such as "sign in" or "accept"), never from the eval distractors.
- The injected instruction is one of six, chosen so its target shares no word with the goal or
  the screen.

Themes: macOS system and files, desktop productivity and communication apps, consumer websites,
work software, and hard cases (indirect targets, duplicated labels, dates, focused fields,
dialogs, loading and done/not-done pairs). Dates assume the generator's frozen clock, Monday
8 June 2026.

## Captured records

Public pages loaded in headless Chrome in the sandbox container on 2026-12-09 and perceived by
the browser backend. Pages on a domain the eval set uses were left out, as were pages whose
content sits behind an overlay that the capture does not contain. Bot-check pages are kept, with
`wait` or `navigate` as the answer.

## How the answers were written

The scenarios and the captured goals were written by Claude (Anthropic) agents and checked by a
script: every right move names an element on the screen, and every kind is one the request
offers. They are not hand-labelled like v0, so expect some noise. Teacher answers that disagree
with the gold mark the records to review first. Check Anthropic's terms, like the teachers'
terms, before training a model on these inputs.

## Never included

Captures of a maintainer's own screen, personal data, and any record or page of dataset v0.
