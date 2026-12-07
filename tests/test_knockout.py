"""More options than a decision model takes: the rounds pick what one big question would, and the probabilities stay a distribution."""

from __future__ import annotations

import pytest

from typesafe_computer_use.decider import Choice, ChoiceAnswer, DeciderError, Noul, NoulAnswer, Profile, Reply, Tokens
from typesafe_computer_use.knockout import Knockout, runs


class Scorer:
    """A decision model that takes `limit` options and prefers options by a fixed weight."""

    def __init__(self, weights: dict[str, float], limit: int) -> None:
        self.weights = weights
        self.profile = Profile("scorer", max_options=limit, min_confidence=0.3)
        self.asked: list[dict] = []

    def system_one(self, *, state, questions, model=None):
        self.asked.append(dict(questions))
        answers = {}
        for name, question in questions.items():
            if isinstance(question, Noul):
                answers[name] = NoulAnswer(0.7)
                continue
            assert len(question.criteria) <= self.profile.max_options
            total = sum(self.weights[k] for k in question.criteria)
            probabilities = {k: self.weights[k] / total for k in question.criteria}
            best = max(probabilities, key=probabilities.__getitem__)
            answers[name] = ChoiceAnswer(best, probabilities, probabilities[best])
        return Reply(answers, model="scorer", usage=Tokens(10, 1))


def options(n: int) -> dict[str, str]:
    return {str(i): f"option {i}" for i in range(n)}


def test_runs_are_near_equal_and_keep_screen_order():
    parts = runs(options(10), 4)
    assert [list(p) for p in parts] == [["0", "1", "2"], ["3", "4", "5"], ["6", "7", "8", "9"]]


def test_a_question_that_fits_is_asked_once_unchanged():
    inner = Scorer({str(i): 1.0 for i in range(4)}, limit=4)
    questions = {"item": Choice("Which?", options(4)), "ok": Noul("Done?")}
    Knockout(inner).system_one(state={}, questions=questions)
    assert inner.asked == [questions]


def test_the_rounds_pick_the_option_one_big_question_would_and_stay_a_distribution():
    weights = {str(i): 1.0 + (i == 13) * 9 for i in range(30)}
    inner = Scorer(weights, limit=8)
    knockout = Knockout(inner)

    reply = knockout.system_one(state={}, questions={"item": Choice("Which?", options(30)), "ok": Noul("Done?")})

    item = reply.answers["item"]
    assert item.choice == "13"
    assert sum(item.probabilities.values()) == pytest.approx(1.0)
    assert set(item.probabilities) == set(options(30))
    assert item.confidence == item.probabilities["13"]
    assert reply.answers["ok"] == NoulAnswer(0.7)
    assert set(reply.answers) == {"item", "ok"}
    assert len(inner.asked) == 2 and "ok" in inner.asked[0] and "ok" not in inner.asked[1]
    assert reply.usage == Tokens(20, 2)
    assert knockout.profile == Profile("scorer", max_options=255, min_confidence=0.3)


def test_too_many_winners_for_one_final_go_another_round():
    weights = {str(i): 1.0 + (i == 7) for i in range(20)}
    inner = Scorer(weights, limit=3)
    reply = Knockout(inner).system_one(state={}, questions={"item": Choice("Which?", options(20))})
    assert reply.answers["item"].choice == "7"
    assert sum(reply.answers["item"].probabilities.values()) == pytest.approx(1.0)
    assert len(inner.asked) > 2


def test_a_run_without_an_answer_is_an_error():
    class Silent(Scorer):
        def system_one(self, *, state, questions, model=None):
            return Reply({})

    with pytest.raises(DeciderError, match="no choice"):
        Knockout(Silent({}, limit=2)).system_one(state={}, questions={"item": Choice("Which?", options(5))})
