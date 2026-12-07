"""Prove a decision model of your own honours `Decider` the way the loop relies on it.

    from typesafe_computer_use.testing.conformance import problems

    def test_my_model_conforms():
        assert problems(MyModel()) == []

The checks send what a step sends: an action question, an item question as large as the
model's own `max_options`, and a yes/no check. Every route to the screen, input and other
processes is refused while they run; the network stays open for a model behind HTTP. A model
that cannot answer must raise `DeciderError`, and nothing else, so the loop can stop cleanly.
"""

from __future__ import annotations

import math
from collections.abc import Mapping

from ..decider import Choice, ChoiceAnswer, Decider, DeciderError, Noul, NoulAnswer, Question, Reply
from . import guard

KINDS = {
    "click_item": "click one of the items on the screen",
    "press_enter": "press Return",
    "scroll_down": "scroll down",
    "wait": "wait for the page to finish loading",
    "done": "the goal is reached",
    "none": "nothing on the screen helps",
}
NOUL = Noul("Does the field now hold the text 'Ada Lovelace'? The field reads: 'Ada Lovelace'.")


def requests(max_options: int) -> list[tuple[dict, dict[str, Question]]]:
    """The requests the checks send, sized to the model."""
    names = ["Pricing", *(f"Item {n}" for n in range(1, max(2, max_options)))][:max_options]
    items = {str(n): f"{name!r} (top of the window)" for n, name in enumerate(names)}
    state = {"goal": "open the pricing page", "app": "Google Chrome", "url": "https://shop.example/"}
    step: dict[str, Question] = {
        "kind": Choice("Which action moves the goal forward?", KINDS),
        "item": Choice("Which item should be clicked?", items),
    }
    return [(state, step), ({**state, "field": "Name"}, {"verify": NOUL})]


def problems(decider: Decider) -> list[str]:
    """Every way `decider` breaks the contract; empty when it conforms."""
    found = _profile_problems(decider)
    if found:
        return found
    with guard.patched() as patch:
        guard.refuse_real_machine(patch, network=True)
        for state, questions in requests(decider.profile.max_options):
            try:
                reply = decider.system_one(state=state, questions=questions)
            except DeciderError as e:
                found.append(f"could not answer {sorted(questions)}: {e}")
                continue
            except Exception as e:
                found.append(f"raised {type(e).__name__} instead of DeciderError: {e}")
                continue
            found += _reply_problems(reply, questions)
    return found


def _profile_problems(decider: Decider) -> list[str]:
    profile = getattr(decider, "profile", None)
    if profile is None:
        return ["has no profile"]
    found = []
    if not profile.name:
        found.append("the profile has no name")
    if profile.max_options < 2:
        found.append(f"max_options is {profile.max_options}; a question has at least two options")
    if not 0 <= profile.min_confidence <= 1:
        found.append(f"min_confidence {profile.min_confidence} is not between 0 and 1")
    return found


def _reply_problems(reply: object, questions: Mapping[str, Question]) -> list[str]:
    if not isinstance(reply, Reply):
        return [f"returned {type(reply).__name__}, not Reply"]
    found = []
    if missing := sorted(set(questions) - set(reply.answers)):
        found.append(f"left {missing} unanswered")
    for name, question in questions.items():
        answer = reply.answers.get(name)
        if answer is None:
            continue
        if isinstance(question, Choice):
            found += [f"{name}: {p}" for p in _choice_problems(answer, question)]
        elif not isinstance(answer, NoulAnswer):
            found.append(f"{name}: answered a yes/no check with {type(answer).__name__}, not NoulAnswer")
        elif not _probability(answer.noul):
            found.append(f"{name}: {answer.noul} is not a probability")
    return found


def _choice_problems(answer: object, question: Choice) -> list[str]:
    if not isinstance(answer, ChoiceAnswer):
        return [f"answered with {type(answer).__name__}, not ChoiceAnswer"]
    found = []
    if answer.choice not in question.criteria:
        found.append(f"chose {answer.choice!r}, which was not offered")
    if strange := sorted(set(answer.probabilities) - set(question.criteria)):
        found.append(f"gave probabilities for {strange}, which were not offered")
    if not all(_probability(p) for p in answer.probabilities.values()):
        found.append("a probability is outside 0 to 1")
    if sum(answer.probabilities.values()) > 1 + 1e-6:
        found.append(f"probabilities add up to {sum(answer.probabilities.values()):.3f}, more than 1")
    if not _probability(answer.confidence):
        found.append(f"confidence {answer.confidence} is outside 0 to 1")
    return found


def _probability(value: object) -> bool:
    return isinstance(value, int | float) and not math.isnan(value) and 0 <= value <= 1
