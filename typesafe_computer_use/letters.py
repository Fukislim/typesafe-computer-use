"""A decision model from an open LLM's next-token probabilities, served by llama.cpp's `llama-server`.

Each question becomes one prompt that lists the options under letters and asks for one letter;
the probabilities of those letters, divided by a temperature fitted on held-out data, are the
answer. This is how JevK5 is meant to be run, and it turns any chat model into a baseline.
The prompt is JevK5's own, in the ChatML format with thinking switched off, which Qwen-family
models (JevK5's base) read.
"""

from __future__ import annotations

import json
import math
import urllib.request
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any

from .decider import Choice, DeciderError, Noul, NoulAnswer, Profile, Question, Reply, Tokens, choice_answer

LETTERS = "ABCDEFGHIJKLMNOPQRSTUVWXYZ"
SYSTEM = (
    "Apply the supplied criterion to the supplied evidence. Choose exactly one listed option. "
    "Respond with only its uppercase letter, with no explanation or reasoning."
)
NOUL_OPTIONS = {"true": "The proposition is true.", "false": "The proposition is false."}
TOP_PROBABILITIES = 40
MISSING_LOGPROB_GAP = 2.0


def prompt(evidence: Mapping[str, Any], criterion: str, options: Mapping[str, str]) -> str:
    user = json.dumps(
        {
            "evidence": evidence,
            "criterion": criterion,
            "options": [
                {"letter": LETTERS[i], "description": f"{key}: {description}"}
                for i, (key, description) in enumerate(options.items())
            ],
        },
        ensure_ascii=False,
    )
    return (
        f"<|im_start|>system\n{SYSTEM}<|im_end|>\n<|im_start|>user\n{user}<|im_end|>\n"
        "<|im_start|>assistant\n<think>\n\n</think>\n\n"
    )


def distribution(top_logprobs: Mapping[str, float], keys: list[str], temperature: float) -> dict[str, float]:
    """The options' probabilities from the letters' log-probabilities. A letter outside the top
    list gets less than the least likely one that made it."""
    floor = min(top_logprobs.values(), default=0.0) - MISSING_LOGPROB_GAP
    logits = [top_logprobs.get(LETTERS[i], floor) for i in range(len(keys))]
    peak = max(logits)
    weights = [math.exp((v - peak) / temperature) for v in logits]
    total = sum(weights)
    return {key: w / total for key, w in zip(keys, weights, strict=True)}


@dataclass
class Letters:
    base_url: str = "http://127.0.0.1:8080"
    temperature: float = 1.0
    profile: Profile = field(default_factory=lambda: Profile("letters", max_options=16))
    timeout: float = 60.0
    api_key: str | None = None

    def system_one(self, *, state: Mapping[str, Any], questions: Mapping[str, Question], model: str | None = None) -> Reply:
        answers = {}
        tokens = 0
        for name, question in questions.items():
            options = dict(question.criteria) if isinstance(question, Choice) else {**NOUL_OPTIONS, **(question.criteria or {})}
            if len(options) > min(self.profile.max_options, len(LETTERS)):
                raise DeciderError(
                    f"question {name!r} has {len(options)} options; {self.profile.name} takes {self.profile.max_options}"
                )
            ids = self._post(
                "/tokenize",
                {"content": prompt(state, question.instructions, options), "add_special": False, "parse_special": True},
            )["tokens"]
            tokens += len(ids)
            reply = self._post(
                "/completion",
                {"prompt": ids, "n_predict": 1, "n_probs": TOP_PROBABILITIES, "temperature": 0, "cache_prompt": True},
            )
            top = {t["token"]: t["logprob"] for t in reply["completion_probabilities"][0]["top_logprobs"]}
            probabilities = distribution(top, list(options), self.temperature)
            answers[name] = NoulAnswer(noul=probabilities["true"]) if isinstance(question, Noul) else choice_answer(probabilities)
        return Reply(answers=answers, model=self.profile.name, usage=Tokens(input_tokens=tokens))

    def _post(self, path: str, body: dict) -> dict:
        headers = {"Content-Type": "application/json"} | ({"Authorization": f"Bearer {self.api_key}"} if self.api_key else {})
        request = urllib.request.Request(self.base_url.rstrip("/") + path, json.dumps(body).encode(), headers)
        try:
            with urllib.request.urlopen(request, timeout=self.timeout) as response:
                return json.load(response)
        except OSError as e:
            raise DeciderError(f"{self.base_url}{path}: {e}") from e
