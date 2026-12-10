"""Two decision models asked the same thing at once, for runs where a wrong action costs more than a stop.

A choice both models make keeps the first model's answer; one they split on keeps the first
model's choice at no confidence, so the loop stops there instead of acting. A yes-or-no answer is
the mean of both. On dataset v0, Gemini Decision 1 with GPT-6 Luna Decision as the second model
acted on 91% of decisions and was wrong on 1.4% of them, against 4.6% for Gemini alone.
"""

from __future__ import annotations

import dataclasses
from collections.abc import Mapping
from concurrent.futures import ThreadPoolExecutor
from typing import Any

from .decider import Answer, ChoiceAnswer, Decider, NoulAnswer, Profile, Question, Reply, Tokens


class SecondOpinion:
    def __init__(self, first: Decider, second: Decider) -> None:
        self.first, self.second = first, second
        self.profile: Profile = dataclasses.replace(
            first.profile,
            name=f"{first.profile.name}+{second.profile.name}",
            max_options=min(first.profile.max_options, second.profile.max_options),
        )

    def system_one(self, *, state: Mapping[str, Any], questions: Mapping[str, Question], model: str | None = None) -> Reply:
        with ThreadPoolExecutor(max_workers=2) as pool:
            first, second = pool.map(lambda d: d.system_one(state=state, questions=questions), (self.first, self.second))
        answers = {name: _shared(answer, second.answers.get(name)) for name, answer in first.answers.items()}
        usage = Tokens(
            first.usage.input_tokens + second.usage.input_tokens, first.usage.output_tokens + second.usage.output_tokens
        )
        return Reply(answers=answers, model=first.model, usage=usage)


def _shared(first: Answer, second: Answer | None) -> Answer:
    if isinstance(first, NoulAnswer):
        return NoulAnswer((first.noul + second.noul) / 2) if isinstance(second, NoulAnswer) else first
    agreed = isinstance(second, ChoiceAnswer) and second.choice == first.choice
    return first if agreed else dataclasses.replace(first, confidence=0.0)
