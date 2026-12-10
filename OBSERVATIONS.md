# Observations

What we have learned from runs. Each observation is one sentence in one bullet; split anything
longer into separate bullets. Keep the whole page short.

## jev against LLM agents

- An LLM agent sees earlier screenshots, so it can notice a layout shift or a click that did nothing.
- jev sees only its last 8 actions as text, so it cannot tell whether an action worked.
- jev clicks about 0.2 s after it looks, against 1–2 s for an LLM, so a layout shift may catch it less often.
- On the bookmark task, jev takes 9 steps and Luna 6, because jev has no right-click or keyboard shortcuts.
- The classifier's input is now most of jev's cost, and a fuller tree makes it larger.
- The classifier picks the same item for the same request only about 95% of the time.

## The kind question

- d1-2B leans toward the last option: with `none` last it chose `none` in 124 of 379 v0 dev decisions (2026-12-10).
- With the stop kinds first, d1-2B's v0 dev accuracy rose from 0.520 to 0.654.
- One `click_item` kind plus a click question (single, double, right) lifted it further to 0.715.
- Sending the screen items only in the item question, not also in the state, dropped it to 0.317, so the kind question needs them.
- The hosted models barely moved: Gemini Decision 1 test 0.946 to 0.954, Jev 1.14 0.902 to 0.907, but GPT-6 Luna Decision fell from 0.949 to 0.934 (dev the same), mostly by answering `press_key` for done and a click on browser pages that needed typing or going back.
- Position bias runs both ways: plain Qwen3.5-4B through the letters backend leans toward the first option and fell from 0.694 to 0.575 on v0 test when `done` moved first (0.673 shuffled), while the models trained for decisions (JevK5 4B: 0.675 given, 0.676 shuffled) ignore the order.
- CUA-S1-4B-0.2's text LoRA on Qwen3.5-4B scored 0.363 on v0 test and called 25 of 50 loop tasks done falsely; its base model alone scored 0.575.

## Combining decision models

- Two models that agree are right more often than one model that is confident: at 91% coverage on v0, Gemini with Luna agreeing was wrong on 13 of 929 decisions, Gemini's own top 91% on 19 (2026-12-10).
- A majority vote of Gemini, Luna and Jev 1.13 scored 0.951 on v0 test, below Gemini alone (0.954).
- Averaging d1-2B's answers over the given and one shuffled option order scored 0.668, below the given order alone (0.675).
- d1-2B first with Gemini below a confidence has to send 71% of decisions to Gemini to reach 0.945.
- Jev 1.13 Free first with Gemini for its least confident 20% scored 0.946 on v0 test, at a fifth of Gemini's cost.

## OSWorld

- The fixed 2 s wait after each action charges per step, so it penalizes an agent that takes more, cheaper steps.
- OSWorld's tree fetch walks the whole desktop (about 2,500 nodes, 2.4 s), but jev needs only the front app's.
- OSWorld's tree request has no timeout, and one hung a run for 9.5 hours.
- OSWorld records video in H.264 4:4:4, which QuickTime cannot play.

## Chrome

- Chrome builds its accessibility tree only after a client asks the app or its window for attributes.
- Chrome's "Restore pages?" bubble covers page controls, and its "Restore" button tempts the classifier.
- A typed value is not saved until Return or leaving the field, and checkers read the saved value.
