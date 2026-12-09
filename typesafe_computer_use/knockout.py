"""A question with more options than a decision model takes, asked in rounds.

The options are split into near-equal runs in screen order, each run is asked as its own
question, and the runs' winners are asked once more. An option's probability is its share of its
run times its run winner's share of the final, so the probabilities still sum to one and the
confidence the loop compares with its threshold covers both rounds.
"""

from __future__ import annotations

import dataclasses
from collections.abc import Mapping
from typing import Any

from .config import MAX_OPTIONS
from .decider import Choice, ChoiceAnswer, Decider, DeciderError, Profile, Question, Reply, Tokens, choice_answer


def runs(criteria: Mapping[str, str], size: int) -> list[dict[str, str]]:
    items = list(criteria.items())
    count = -(-len(items) // size)
    return [dict(items[len(items) * i // count : len(items) * (i + 1) // count]) for i in range(count)]


class Knockout:
    def __init__(self, inner: Decider) -> None:
        self.inner = inner
        self.profile: Profile = dataclasses.replace(inner.profile, max_options=MAX_OPTIONS)

    def system_one(self, *, state: Mapping[str, Any], questions: Mapping[str, Question], model: str | None = None) -> Reply:
        limit = self.inner.profile.max_options
        large = {n: q for n, q in questions.items() if isinstance(q, Choice) and len(q.criteria) > limit}
        if not large:
            return self.inner.system_one(state=state, questions=questions, model=model)
        first_round: dict[str, Question] = {n: q for n, q in questions.items() if n not in large}
        for name, question in large.items():
            for i, part in enumerate(runs(question.criteria, limit)):
                first_round[f"{name}#{i}"] = Choice(question.instructions, part)
        first = self.inner.system_one(state=state, questions=first_round, model=model)

        heats = {name: [_choice(first, key) for key in first_round if key.startswith(f"{name}#")] for name in large}
        final_round = {
            name: Choice(question.instructions, {heat.choice: question.criteria[heat.choice] for heat in heats[name]})
            for name, question in large.items()
        }
        final = self.system_one(state=state, questions=final_round, model=model)

        answers = {n: a for n, a in first.answers.items() if n in questions}
        for name in large:
            share = _choice(final, name).probabilities
            answers[name] = choice_answer(
                {option: p * share.get(heat.choice, 0.0) for heat in heats[name] for option, p in heat.probabilities.items()}
            )
        usage = Tokens(first.usage.input_tokens + final.usage.input_tokens, first.usage.output_tokens + final.usage.output_tokens)
        return Reply(answers=answers, model=first.model, usage=usage)


def _choice(reply: Reply, name: str) -> ChoiceAnswer:
    answer = reply.answers.get(name)
    if not isinstance(answer, ChoiceAnswer):
        raise DeciderError(f"the decision model gave no choice for {name!r}")
    return answer
