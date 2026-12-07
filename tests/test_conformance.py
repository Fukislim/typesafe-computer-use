"""The conformance suite passes a model that keeps the contract and names each way one breaks it;
an installed package's backend is found by its entry-point name."""

from __future__ import annotations

import subprocess
from dataclasses import dataclass, field

import pytest

from typesafe_computer_use import deciders
from typesafe_computer_use.decider import Choice, ChoiceAnswer, DeciderError, NoulAnswer, Profile, Reply
from typesafe_computer_use.testing.conformance import problems


@dataclass
class Model:
    """Answers the first option of every question, or breaks the contract the way it is told."""

    profile: Profile = field(default_factory=lambda: Profile("model", max_options=8))
    pick: str | None = None
    probability: float = 0.9
    error: Exception | None = None
    skip: str | None = None
    touch_machine: bool = False

    def system_one(self, *, state, questions, model=None) -> Reply:
        if self.touch_machine:
            subprocess.run(["true"])
        if self.error:
            raise self.error
        answers = {}
        for name, q in questions.items():
            if name == self.skip:
                continue
            if isinstance(q, Choice):
                choice = self.pick or next(iter(q.criteria))
                answers[name] = ChoiceAnswer(choice, {choice: self.probability}, self.probability)
            else:
                answers[name] = NoulAnswer(self.probability)
        return Reply(answers)


def test_a_model_that_keeps_the_contract_has_no_problems():
    assert problems(Model()) == []
    assert problems(Model(Profile("big", max_options=255))) == []


@pytest.mark.parametrize(
    ("model", "problem"),
    [
        (Model(pick="sign_out"), "kind: chose 'sign_out', which was not offered"),
        (Model(probability=1.5), "kind: a probability is outside 0 to 1"),
        (Model(skip="item"), "left ['item'] unanswered"),
        (Model(error=DeciderError("server down")), "could not answer ['item', 'kind']: server down"),
        (Model(error=KeyError("kind")), "raised KeyError instead of DeciderError: 'kind'"),
        (Model(Profile("tiny", max_options=1)), "max_options is 1; a question has at least two options"),
        (Model(touch_machine=True), "raised RuntimeError instead of DeciderError: code under test reached the real machine"),
    ],
)
def test_each_broken_promise_is_named(model, problem):
    assert any(p.startswith(problem) for p in problems(model)), problems(model)


class Installed:
    name = "word"

    @staticmethod
    def load():
        return lambda env: Model(Profile(f"word-{env['WORD']}"))


def test_an_installed_backend_is_found_by_its_entry_point_name(monkeypatch):
    monkeypatch.setattr(deciders, "entry_points", lambda group: [Installed()] if group == deciders.GROUP else [])
    decider = deciders.from_env({"CLICKER_DECIDER": "Word", "WORD": "x", "CLICKER_MIN_CONFIDENCE": "0.6"})
    assert (decider.profile.name, decider.profile.min_confidence) == ("word-x", 0.6)
    with pytest.raises(deciders.ConfigError, match="letters, word, not 'nope'"):
        deciders.from_env({"CLICKER_DECIDER": "nope"})
