"""Decision models: the questions the loop asks, the answers it reads, and the protocol a backend speaks.

Every decision is one System One request: a `state` and named questions, each answered with a
probability per option. jev, Liquid AI's d1, Kev and Laya serve it over HTTP as `/v1/systemone`;
`letters.Letters` answers it from an open LLM's next-token probabilities, and `chat.Chat` from any
chat model the writer reaches. Nothing outside the backends knows which one is in use.
"""

from __future__ import annotations

import json
import time
import urllib.error
import urllib.request
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any, Literal, NotRequired, Protocol, TypedDict

from . import __version__
from .config import DEFAULT_MIN_CONFIDENCE, MAX_OPTIONS


@dataclass(frozen=True)
class Choice:
    instructions: str
    criteria: Mapping[str, str]


@dataclass(frozen=True)
class Noul:
    instructions: str
    criteria: Mapping[str, str] | None = None


Question = Choice | Noul


class WireQuestion(TypedDict):
    type: Literal["choice", "noul"]
    instructions: str
    criteria: NotRequired[dict[str, str]]


@dataclass(frozen=True)
class ChoiceAnswer:
    choice: str
    probabilities: Mapping[str, float]
    confidence: float


@dataclass(frozen=True)
class NoulAnswer:
    noul: float


Answer = ChoiceAnswer | NoulAnswer


@dataclass(frozen=True)
class Tokens:
    input_tokens: int = 0
    output_tokens: int = 0


@dataclass(frozen=True)
class Reply:
    answers: Mapping[str, Answer]
    model: str | None = None
    usage: Tokens = field(default_factory=Tokens)


@dataclass(frozen=True)
class Profile:
    """What the loop needs to know about a model: how many options one question may hold, and the
    confidence below which a decision stops the run. DEFAULT_MIN_CONFIDENCE was tuned for jev;
    another model gets its own, fitted on the decision evals."""

    name: str
    max_options: int = MAX_OPTIONS
    min_confidence: float = DEFAULT_MIN_CONFIDENCE


class Decider(Protocol):
    profile: Profile

    def system_one(self, *, state: Mapping[str, Any], questions: Mapping[str, Question], model: str | None = None) -> Reply: ...


class DeciderError(RuntimeError):
    pass


def question_to_wire(question: Question) -> WireQuestion:
    if isinstance(question, Choice):
        return {"type": "choice", "instructions": question.instructions, "criteria": dict(question.criteria)}
    wire: WireQuestion = {"type": "noul", "instructions": question.instructions}
    if question.criteria:
        wire["criteria"] = dict(question.criteria)
    return wire


def question_from_wire(wire: Mapping) -> Question:
    if wire["type"] == "choice":
        return Choice(instructions=wire["instructions"], criteria=dict(wire["criteria"]))
    if wire["type"] == "noul":
        return Noul(instructions=wire["instructions"], criteria=wire.get("criteria"))
    raise DeciderError(f"unsupported question type {wire['type']!r}")


def answer_to_wire(answer: Answer) -> dict:
    if isinstance(answer, ChoiceAnswer):
        return {
            "type": "choice",
            "choice": answer.choice,
            "probabilities": dict(answer.probabilities),
            "confidence": answer.confidence,
        }
    return {"type": "noul", "noul": answer.noul}


def answer_from_wire(wire: Mapping) -> Answer:
    if wire.get("type") == "noul" or ("noul" in wire and "choice" not in wire):
        return NoulAnswer(noul=float(wire["noul"]))
    probabilities = {str(k): float(v) for k, v in (wire.get("probabilities") or {}).items()}
    choice = str(wire["choice"])
    confidence = float(wire.get("confidence", probabilities.get(choice, 0.0)))
    return ChoiceAnswer(choice=choice, probabilities=probabilities, confidence=confidence)


def choice(answers: Mapping[str, Answer], name: str) -> ChoiceAnswer:
    answer = answers.get(name)
    if not isinstance(answer, ChoiceAnswer):
        raise DeciderError(f"the decision model gave no choice for {name!r}")
    return answer


def maybe_choice(answers: Mapping[str, Answer], name: str) -> ChoiceAnswer | None:
    return choice(answers, name) if name in answers else None


def noul(answers: Mapping[str, Answer], name: str) -> NoulAnswer:
    answer = answers.get(name)
    if not isinstance(answer, NoulAnswer):
        raise DeciderError(f"the decision model gave no yes/no answer for {name!r}")
    return answer


def choice_answer(probabilities: Mapping[str, float]) -> ChoiceAnswer:
    """The answer a distribution gives: its most likely option, at that option's probability."""
    choice = max(probabilities, key=probabilities.__getitem__)
    return ChoiceAnswer(choice=choice, probabilities=dict(probabilities), confidence=probabilities[choice])


RETRY_STATUSES = frozenset({408, 429, 500, 502, 503, 504})
MAX_RETRY_AFTER_SECONDS = 60.0
USER_AGENT = f"typesafe-computer-use/{__version__}"


def retry_after(header: str | None) -> float | None:
    """The wait a Retry-After header asks for in seconds, capped at MAX_RETRY_AFTER_SECONDS; None for
    a missing header or an HTTP date."""
    try:
        return min(MAX_RETRY_AFTER_SECONDS, max(0.0, float(header))) if header else None
    except ValueError:
        return None


@dataclass
class SystemOne:
    """Any `/v1/systemone` endpoint, over plain HTTP: TypeSafe's jev, Liquid AI's hosted d1, the
    decision models on OpenCode Go, or a local server (llama.cpp for d1 and Laya, `kev.serve` for
    Kev). Requests name the client in USER_AGENT, since OpenCode's Cloudflare refuses urllib's own.

    `base_url` is the root the path is appended to; a trailing `/v1/systemone` comes off. Retries
    follow the TypeSafe SDK's policy: `retries` more tries on a connection error, a timeout, or a
    status in RETRY_STATUSES, `backoff` seconds apart and doubling.
    """

    base_url: str
    model: str | None = None
    api_key: str | None = None
    profile: Profile = field(default_factory=lambda: Profile("systemone"))
    timeout: float = 10.0
    retries: int = 2
    backoff: float = 0.5

    def __post_init__(self) -> None:
        base = self.base_url.rstrip("/")
        self.base_url = base.removesuffix("/v1/systemone")

    def system_one(self, *, state: Mapping[str, Any], questions: Mapping[str, Question], model: str | None = None) -> Reply:
        """A choice with one option is answered here, since Gemini and Luna refuse to be asked one. A
        question the model refuses (GPT-6 Luna's `{"type": "refusal"}`) comes back unanswered."""
        settled = {
            name: next(iter(q.criteria)) for name, q in questions.items() if isinstance(q, Choice) and len(q.criteria) == 1
        }
        asked = {name: question_to_wire(q) for name, q in questions.items() if name not in settled}
        body = {"state": state, "questions": asked}
        if model or self.model:
            body["model"] = model or self.model
        reply = self._post(body) if asked else {}
        usage = reply.get("usage") or {}
        answers = {name: answer_from_wire(a) for name, a in (reply.get("answers") or {}).items() if a.get("type") != "refusal"}
        return Reply(
            answers=answers | {name: ChoiceAnswer(only, {only: 1.0}, 1.0) for name, only in settled.items()},
            model=reply.get("model"),
            usage=Tokens(int(usage.get("input_tokens") or 0), int(usage.get("output_tokens") or 0)),
        )

    def _post(self, body: dict) -> dict:
        headers = {"Content-Type": "application/json", "Accept": "application/json", "User-Agent": USER_AGENT}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"
        data = json.dumps(body).encode()
        for attempt in range(self.retries + 1):
            request = urllib.request.Request(f"{self.base_url}/v1/systemone", data=data, headers=headers, method="POST")
            try:
                with urllib.request.urlopen(request, timeout=self.timeout) as response:
                    return json.load(response)
            except urllib.error.HTTPError as e:
                if e.code not in RETRY_STATUSES or attempt == self.retries:
                    detail = e.read().decode(errors="replace")[:500]
                    raise DeciderError(f"{self.base_url}/v1/systemone answered {e.code}: {detail}") from e
                time.sleep(retry_after(e.headers.get("Retry-After")) or min(5.0, self.backoff * 2**attempt))
            except (urllib.error.URLError, TimeoutError) as e:
                if attempt == self.retries:
                    raise DeciderError(f"{self.base_url}/v1/systemone unreachable: {e}") from e
                time.sleep(min(5.0, self.backoff * 2**attempt))
        raise AssertionError("unreachable")
