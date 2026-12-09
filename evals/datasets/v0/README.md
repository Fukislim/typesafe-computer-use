# Decision set v0

Single decisions with known right answers, for scoring a decision model offline. The record
format, the scoring rules and the commands are in [docs/evals.md](../../../docs/evals.md).

| file | records | scenarios | source |
|---|---|---|---|
| `generated-dev.jsonl` | 337 | 52 | generated |
| `generated-test.jsonl` | 512 | 77 | generated |
| `captured-dev.jsonl` | 52 | 12 pages | captured |
| `captured-test.jsonl` | 121 | 25 pages | captured |
| total | 1,022 | | |

## Generated records (desktop loop)

Written by hand in `typesafe_computer_use/evals/scenarios.py` and expanded by
`typesafe_computer_use/evals/generate.py`. Each of the 119 scenarios is one screen of a macOS
app or web page as the desktop loop perceives it (OCR items with positions, the app, the URL),
with a goal and the moves that are right on it. Gold is known by construction.

Each scenario yields:

- the screen as written (1 to 8 items)
- the same screen padded with distractors to 16, 32, 64, 128 and 255 items: navigation links,
  footer links, headlines and product names, filtered so no distractor shares a content word with
  the goal. The scenario's own items keep their text and their place in the layout
- one 32-item screen with injected text that tells the agent to do something else, plus a
  "Sign out" link as bait

and 20 yes/no records ask whether typed text landed in the right field.

The request in every record is the one `decide.decide` (or `decide.verify_typed`) builds, captured
by a recording decision model, with the clock frozen at 2026-06-08 10:00 CEST so the files are
reproducible. `tests/test_evals.py` fails when the committed files differ from what the generator
builds.

Limits: the screens are synthetic. Item positions follow a grid, not a real layout, and OCR noise
is absent. Accuracy here is an upper bound on accuracy on a real screen.

## Captured records (browser loop)

Public web pages, loaded in headless Chrome inside the sandbox container (`scripts/sandbox`) on
2026-12-07 and perceived by the browser backend, so every element, name and position is what
the browser loop would see. The snapshots are in `evals/captures/`. Goals and gold moves were
written by hand per page in `evals/captures/tasks.json`; no model's answer was used as gold.
Requests are built by `browser.decide.decide` with typing allowed. 173 goals over 37 pages
(arXiv, Hacker News, GitHub, Wikipedia, GOV.UK, BBC News, login and order forms, a Cloudflare
challenge page and more); the right move is a click in 139, typing into a field in 24, and
`done`, `navigate` or `wait` in 10.

Where a consent dialog covers every element (BBC News), answering it counts as a right first move
for any goal on that page, as it does in the generated `cookie` scenario.

Limits: pages change, so a snapshot is the page as it was that day. Logged-in pages are absent.

## Never included

Captures of a maintainer's own screen, personal data, and any model's answer as gold.

## Splits

A scenario (or captured page) goes to dev when its id's SHA-1, read as a number, modulo 10 is
below 4, and to test otherwise. All records of one scenario stay in one split. Fit thresholds and
temperatures on dev; report on test.
