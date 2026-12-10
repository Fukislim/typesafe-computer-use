"""Two decision models asked at once: an answer they share keeps its confidence, one they split on loses it."""

from __future__ import annotations

import pytest

from typesafe_computer_use import deciders
from typesafe_computer_use.decider import Choice, ChoiceAnswer, DeciderError, Noul, NoulAnswer, Profile, Reply, Tokens
from typesafe_computer_use.second_opinion import SecondOpinion


class Fixed:
    def __init__(self, name: str, picks: dict[str, str], noul: float = 0.9, min_confidence: float = 0.3) -> None:
        self.picks = picks
        self.noul = noul
        self.profile = Profile(name, min_confidence=min_confidence)
        self.asked: list[dict] = []

    def system_one(self, *, state, questions, model=None):
        self.asked.append({"state": state, "questions": dict(questions)})
        answers = {}
        for name, question in questions.items():
            if isinstance(question, Noul):
                answers[name] = NoulAnswer(self.noul)
            elif name in self.picks:
                answers[name] = ChoiceAnswer(self.picks[name], {self.picks[name]: 0.8}, 0.8)
        return Reply(answers, model=self.profile.name, usage=Tokens(10, 1))


QUESTIONS = {"kind": Choice("What next?", {"done": "", "click_item": ""}), "item": Choice("Which?", {"0": "", "1": ""})}


def test_both_models_get_the_same_request():
    first, second = Fixed("a", {"kind": "done"}), Fixed("b", {"kind": "done"})
    SecondOpinion(first, second).system_one(state={"goal": "g"}, questions=QUESTIONS)
    assert first.asked == second.asked == [{"state": {"goal": "g"}, "questions": QUESTIONS}]


def test_an_answer_both_models_give_keeps_the_first_models_confidence():
    reply = SecondOpinion(
        Fixed("a", {"kind": "click_item", "item": "1"}), Fixed("b", {"kind": "click_item", "item": "1"})
    ).system_one(state={}, questions=QUESTIONS)
    assert reply.answers["kind"] == ChoiceAnswer("click_item", {"click_item": 0.8}, 0.8)
    assert reply.answers["item"].confidence == 0.8


def test_an_answer_the_models_split_on_keeps_the_first_choice_at_no_confidence():
    reply = SecondOpinion(
        Fixed("a", {"kind": "click_item", "item": "1"}), Fixed("b", {"kind": "click_item", "item": "0"})
    ).system_one(state={}, questions=QUESTIONS)
    assert reply.answers["kind"].confidence == 0.8
    assert reply.answers["item"] == ChoiceAnswer("1", {"1": 0.8}, 0.0)


def test_an_answer_the_second_model_does_not_give_has_no_confidence():
    reply = SecondOpinion(Fixed("a", {"kind": "done"}), Fixed("b", {})).system_one(state={}, questions=QUESTIONS)
    assert reply.answers["kind"].confidence == 0.0


def test_a_yes_or_no_answer_is_the_mean_of_both():
    reply = SecondOpinion(Fixed("a", {}, noul=0.9), Fixed("b", {}, noul=0.3)).system_one(
        state={}, questions={"ok": Noul("Done?")}
    )
    assert reply.answers["ok"].noul == pytest.approx(0.6)


def test_the_reply_counts_both_models_tokens_and_names_the_first():
    reply = SecondOpinion(Fixed("a", {"kind": "done"}), Fixed("b", {"kind": "done"})).system_one(state={}, questions=QUESTIONS)
    assert (reply.model, reply.usage) == ("a", Tokens(20, 2))


def test_the_profile_is_the_first_models_under_both_names():
    both = SecondOpinion(Fixed("a", {}, min_confidence=0.28), Fixed("b", {}, min_confidence=0.9))
    assert both.profile == Profile("a+b", min_confidence=0.28)


def test_a_second_model_that_fails_fails_the_decision():
    class Broken(Fixed):
        def system_one(self, *, state, questions, model=None):
            raise DeciderError("down")

    with pytest.raises(DeciderError, match="down"):
        SecondOpinion(Fixed("a", {"kind": "done"}), Broken("b", {})).system_one(state={}, questions=QUESTIONS)


def test_the_environment_adds_a_second_model_on_the_same_backend():
    decider = deciders.from_env(
        {
            "CLICKER_DECIDER": "opencode",
            "OPENCODE_API_KEY": "k",
            "CLICKER_DECIDER_MODEL": "gemini-decision-1",
            "CLICKER_SECOND_OPINION": "gpt-6-luna-decision",
        }
    )
    assert isinstance(decider, SecondOpinion)
    assert (decider.first.model, decider.second.model) == ("gemini-decision-1", "gpt-6-luna-decision")
    assert decider.profile == Profile("gemini-decision-1+gpt-6-luna-decision", min_confidence=0.28)
