"""What a run reports while it runs: a typed stream a host subscribes to instead of reading stdout.

The library never prints. `runner.run` and `browser.runner.run_goal` hand every event to the
`on_event` callable they were given; the CLI passes `printer`, which shows what the terminal
always showed.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass


@dataclass(frozen=True)
class Message:
    """One line of the run log, as the CLI prints it. `echo` is false for a line the terminal
    already shows, such as the reply the user just typed."""

    text: str
    echo: bool = True


@dataclass(frozen=True)
class Decided:
    step: int
    kind: str
    confidence: float
    chosen: str


@dataclass(frozen=True)
class Acted:
    step: int
    action: str


@dataclass(frozen=True)
class HandedOff:
    step: int
    outcome: str
    focus: str


@dataclass(frozen=True)
class Stopped:
    outcome: str
    actions: int
    answer: str | None
    achieved: bool | None


Event = Message | Decided | Acted | HandedOff | Stopped
Subscriber = Callable[[Event], None]


def printer(event: Event) -> None:
    if isinstance(event, Message) and event.echo:
        print(event.text, flush=True)


def ignore(event: Event) -> None:
    pass
