"""Plug in a decision model of your own, and try it on a simulated computer: nothing real is touched.

    uv run python examples/own_decision_model.py

A decision model answers one System One request at a time: named questions, each a closed list
of options, answered with a probability per option. Anything with a `profile` and a
`system_one` method is one. This one clicks the item naming a word, then says it is done.
"""

from __future__ import annotations

import tempfile
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from typesafe_computer_use import (
    Choice,
    ChoiceAnswer,
    Event,
    Message,
    NoulAnswer,
    Policy,
    Profile,
    Question,
    Reply,
    Session,
    Stopped,
)
from typesafe_computer_use.testing import guard
from typesafe_computer_use.testing.world import FakeWriter, Page, World


class ClickTheWord:
    profile = Profile("click-the-word", min_confidence=0.5)

    def __init__(self, word: str) -> None:
        self.word = word.lower()
        self.clicked = False

    def system_one(self, *, state: Mapping[str, Any], questions: Mapping[str, Question], model: str | None = None) -> Reply:
        return Reply({name: self.answer(name, q) for name, q in questions.items()})

    def answer(self, name: str, question: Question) -> ChoiceAnswer | NoulAnswer:
        if not isinstance(question, Choice):
            return NoulAnswer(0.95)
        options = question.criteria
        if name == "kind":
            kind, self.clicked = ("done" if self.clicked else "click_item"), True
            return pick(kind)
        if name == "item":
            return pick(next(key for key, text in options.items() if self.word in text.lower()))
        return pick("none" if "none" in options else next(iter(options)))


def pick(option: str) -> ChoiceAnswer:
    return ChoiceAnswer(option, {option: 0.9}, 0.9)


def main() -> None:
    world = World(
        [
            Page("home", ["Acme", "Pricing", "Docs"], "https://acme.example/", on={"click:Pricing": "pricing"}),
            Page("pricing", ["Pricing", "Pro: 12 euro a month"], "https://acme.example/pricing"),
        ]
    )
    heard: list[Event] = []
    with guard.patched() as patch, tempfile.TemporaryDirectory() as runs:
        guard.refuse_real_machine(patch)
        world.install(patch)
        policy = Policy.allowing(apps=["Google Chrome"], domains=["acme.example"])
        session = Session(ClickTheWord("pricing"), writer=FakeWriter(), on_event=heard.append, policy=policy, runs=Path(runs))
        result = session.run("open the pricing page", act=True)
    print(f"{result.outcome} after {result.actions} on the {world.page.name} page")
    print(f"events: {[type(e).__name__ for e in heard if not isinstance(e, Message)]}")
    assert isinstance(heard[-1], Stopped) and world.page.name == "pricing"


if __name__ == "__main__":
    main()
