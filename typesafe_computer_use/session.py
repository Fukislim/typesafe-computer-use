"""The library's front door: a `Session` holds the models and the settings, and `run` drives one goal.

    from typesafe_computer_use import Session, SystemOne

    session = Session(SystemOne("http://127.0.0.1:9931"), on_event=print)
    result = session.run("open the pricing page", act=True)

Nothing here reads the environment or prints: the host passes every model and setting, and
subscribes to `events` for progress. A run acts on the machine only with `act=True`.
"""

from __future__ import annotations

import time
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

from .actions import Context
from .config import DEFAULT_DELAY, DEFAULT_HANDOFFS, DEFAULT_STEPS
from .decider import Decider
from .events import Subscriber, ignore
from .runner import RunConfig, run
from .writer import Writer


@dataclass(frozen=True)
class Result:
    outcome: str  # done, nothing helps, low confidence, stalled, stuck, step limit, dry run, aborted (...)
    answer: str | None  # the writer's answer for the user, when there is a writer
    achieved: bool | None  # whether the writer judged the goal reached
    actions: list[str]  # what was done, in order
    folder: Path  # the run folder: every capture, request and answer (docs/run-folder.md)


@dataclass
class Session:
    decider: Decider
    writer: Writer | None = None  # free text and the final answer; without one, typing and answers are off
    browser: str = "Google Chrome"
    email: str | None = None  # what `type_email` types
    ask: Callable[[str], str] | None = None  # puts the writer's question to a person; None when nobody is there
    on_event: Subscriber = ignore
    runs: Path = field(default_factory=lambda: Path("runs"))

    def run(
        self,
        goal: str,
        *,
        act: bool = False,
        steps: int = DEFAULT_STEPS,
        handoffs: int = DEFAULT_HANDOFFS,
        delay: float = DEFAULT_DELAY,
        min_confidence: float | None = None,
        out: Path | None = None,
    ) -> Result:
        """Drive the loop toward `goal`. With `act` false the first decision is made and reported,
        and nothing on the machine is touched."""
        cfg = RunConfig(
            goal=goal,
            out=out or self.runs / time.strftime("%Y%m%d-%H%M%S"),
            act=act,
            steps=steps,
            min_confidence=self.decider.profile.min_confidence if min_confidence is None else min_confidence,
            delay=delay,
            handoffs=handoffs,
        )

        def context(decider: Decider, history: list[str]) -> Context:
            return Context(goal, self.browser, self.email, decider, self.writer, history, self.ask)

        state = run(cfg, context, self.decider, self.on_event)
        return Result(
            outcome=state.outcome,
            answer=state.answer.text if state.answer else None,
            achieved=state.answer.achieved if state.answer else None,
            actions=list(state.history),
            folder=cfg.out,
        )
