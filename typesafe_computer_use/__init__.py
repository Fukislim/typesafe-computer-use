"""Cheap, fast computer use: deterministic screen state, a small decision model for every move, a
writer model only for free text.

Everything a host needs is exported here; see docs/library.md. Other modules are internal and may
change between minor releases. Exports load on first use, so importing a subpackage such as
`typesafe_computer_use.browser` never loads the desktop adapter.
"""

from __future__ import annotations

import importlib
from importlib.metadata import PackageNotFoundError, version
from typing import TYPE_CHECKING

EXPORTS = {
    "Context": "actions",
    "act": "actions:perform",
    "Chat": "chat",
    "Decision": "decide",
    "Choice": "decider",
    "ChoiceAnswer": "decider",
    "Decider": "decider",
    "DeciderError": "decider",
    "Noul": "decider",
    "NoulAnswer": "decider",
    "Profile": "decider",
    "Question": "decider",
    "Reply": "decider",
    "SystemOne": "decider",
    "Tokens": "decider",
    "Acted": "events",
    "Decided": "events",
    "Event": "events",
    "HandedOff": "events",
    "Message": "events",
    "Stopped": "events",
    "Subscriber": "events",
    "printer": "events",
    "Knockout": "knockout",
    "Letters": "letters",
    "capture": "perception",
    "perceive": "perception",
    "Policy": "policy",
    "SecondOpinion": "second_opinion",
    "RunConfig": "runner",
    "RunState": "runner",
    "run": "runner",
    "Result": "session",
    "Session": "session",
    "WriterSettings": "config",
    "Writer": "writer",
    "make_writer": "writer",
}

__all__ = [
    "Acted",
    "Chat",
    "Choice",
    "ChoiceAnswer",
    "Context",
    "Decided",
    "Decider",
    "DeciderError",
    "Decision",
    "Event",
    "HandedOff",
    "Knockout",
    "Letters",
    "Message",
    "Noul",
    "NoulAnswer",
    "Policy",
    "Profile",
    "Question",
    "Reply",
    "Result",
    "RunConfig",
    "RunState",
    "SecondOpinion",
    "Session",
    "Stopped",
    "Subscriber",
    "SystemOne",
    "Tokens",
    "Writer",
    "WriterSettings",
    "act",
    "capture",
    "make_writer",
    "perceive",
    "printer",
    "run",
]

try:
    __version__ = version("typesafe-computer-use")
except PackageNotFoundError:
    __version__ = "0.0.0"


def __getattr__(name: str):
    if name not in EXPORTS:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    module, _, attr = EXPORTS[name].partition(":")
    value = getattr(importlib.import_module(f".{module}", __name__), attr or name)
    globals()[name] = value
    return value


def __dir__() -> list[str]:
    return sorted([*globals(), *EXPORTS])


if TYPE_CHECKING:
    from .actions import Context
    from .actions import perform as act
    from .chat import Chat
    from .decide import Decision
    from .decider import (
        Choice,
        ChoiceAnswer,
        Decider,
        DeciderError,
        Noul,
        NoulAnswer,
        Profile,
        Question,
        Reply,
        SystemOne,
        Tokens,
    )
    from .events import Acted, Decided, Event, HandedOff, Message, Stopped, Subscriber, printer
    from .knockout import Knockout
    from .letters import Letters
    from .perception import capture, perceive
    from .policy import Policy
    from .runner import RunConfig, RunState, run
    from .second_opinion import SecondOpinion
    from .session import Result, Session
