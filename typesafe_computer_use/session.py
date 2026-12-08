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
from .policy import Policy
from .runner import RunConfig, run
from .writer import Writer


def new_folder(root: Path) -> Path:
    """A run folder under `root` named for this second, numbered when a run already took the name."""
    stamp = time.strftime("%Y%m%d-%H%M%S")
    folder, n = root / stamp, 2
    while folder.exists():
        folder, n = root / f"{stamp}-{n}", n + 1
    return folder


@dataclass(frozen=True)
class Result:
    """How a run ended: `outcome` is done, nothing helps, low confidence, stalled, stuck, step
    limit, dry run, security prompt or `aborted (<why>)`. `answer` and `achieved` are the writer's,
    when there is one. `actions` lists what was done in order, and `folder` holds every capture,
    request and answer (docs/run-folder.md)."""

    outcome: str
    answer: str | None
    achieved: bool | None
    actions: list[str]
    folder: Path


@dataclass
class Session:
    """The models and settings every run shares. Without a `writer`, typing and answers are off.
    `email` is what `type_email` types. `ask` puts the writer's question to a person, and None
    means nobody is there. `policy` says what a run may touch; the default allows nothing, so a
    run only looks until the host names apps and sites (docs/security.md). `name_icons` has a
    writer that reads images name the controls with no label and no text, one request per layout."""

    decider: Decider
    writer: Writer | None = None
    browser: str = "Google Chrome"
    email: str | None = None
    ask: Callable[[str], str] | None = None
    on_event: Subscriber = ignore
    policy: Policy = field(default_factory=Policy)
    runs: Path = field(default_factory=lambda: Path("runs"))
    name_icons: bool = False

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
        stop: Callable[[], bool] | None = None,
    ) -> Result:
        """Drive the loop toward `goal`. With `act` false the first decision is made and reported,
        and nothing on the machine is touched. `stop` is asked before every step; True ends the run
        as aborted, from any thread."""
        cfg = RunConfig(
            goal=goal,
            out=out or new_folder(self.runs),
            act=act,
            steps=steps,
            min_confidence=self.decider.profile.min_confidence if min_confidence is None else min_confidence,
            delay=delay,
            handoffs=handoffs,
        )

        def context(decider: Decider, history: list[str]) -> Context:
            return Context(
                goal,
                self.browser,
                self.email,
                decider,
                self.writer,
                history,
                self.ask,
                policy=self.policy,
                name_icons=self.name_icons,
            )

        state = run(cfg, context, self.decider, self.on_event, stop)
        return Result(
            outcome=state.outcome,
            answer=state.answer.text if state.answer else None,
            achieved=state.answer.achieved if state.answer else None,
            actions=list(state.history),
            folder=cfg.out,
        )
