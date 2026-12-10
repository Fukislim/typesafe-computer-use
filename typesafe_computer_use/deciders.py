"""Build the decision model a command line asked for, from the environment.

Only entry points call this (the CLIs, the MCP server, and the benchmarks); the loop takes a
`Decider` and never reads the environment itself. A package adds a backend by naming a factory in the `clicker.deciders`
entry-point group: `CLICKER_DECIDER=<its name>` then calls it with the environment.
"""

from __future__ import annotations

import os
from collections.abc import Mapping
from dataclasses import replace
from importlib.metadata import EntryPoint, entry_points

from . import chat
from .config import MAX_OPTIONS
from .decider import DEFAULT_MIN_CONFIDENCE, Decider, Profile, SystemOne
from .knockout import Knockout
from .letters import Letters
from .second_opinion import SecondOpinion
from .writer import writer_from_env

TYPESAFE_BASE_URL = "https://api.typesafe.ai"
TYPESAFE_MODEL = "jev-latest"
LIQUID_BASE_URL = "https://api.liquid.ai/decisions"
LIQUID_MODEL = "d1.2"
OPENCODE_BASE_URL = "https://opencode.ai/inference/go/systemone"
OPENCODE_MODEL = "jev-1.14"
OPENCODE_MIN_CONFIDENCE = {"gemini-decision-1": 0.28, "gpt-6-luna-decision": 0.24, "jev-1.14": 0.36}
LETTERS_BASE_URL = "http://127.0.0.1:8080"
KINDS = ("typesafe", "liquid", "opencode", "systemone", "letters", "chat")
GROUP = "clicker.deciders"


class ConfigError(ValueError):
    pass


def from_env(env: Mapping[str, str] | None = None) -> Decider:
    """CLICKER_DECIDER picks the backend (typesafe by default); see docs/decision-models.md."""
    env = os.environ if env is None else env

    def get(name: str) -> str | None:
        return (env.get(name) or "").strip() or None

    kind = (get("CLICKER_DECIDER") or "typesafe").lower()
    base_url, model = get("CLICKER_DECIDER_BASE_URL"), get("CLICKER_DECIDER_MODEL")
    if kind == "typesafe":
        key = get("TYPESAFE_API_KEY") or _missing("TYPESAFE_API_KEY", kind)
        decider = SystemOne(
            base_url or get("TYPESAFE_BASE_URL") or TYPESAFE_BASE_URL,
            model or get("TYPESAFE_DEFAULT_MODEL") or TYPESAFE_MODEL,
            key,
            Profile("jev"),
        )
    elif kind == "liquid":
        key = get("LIQUID_API_KEY") or _missing("LIQUID_API_KEY", kind)
        decider = SystemOne(base_url or LIQUID_BASE_URL, model or LIQUID_MODEL, key, Profile(model or LIQUID_MODEL))
    elif kind == "opencode":
        key = get("OPENCODE_API_KEY") or _missing("OPENCODE_API_KEY", kind)
        name = model or OPENCODE_MODEL
        profile = Profile(name, min_confidence=OPENCODE_MIN_CONFIDENCE.get(name, DEFAULT_MIN_CONFIDENCE))
        decider = SystemOne(base_url or OPENCODE_BASE_URL, name, key, profile, timeout=60.0, retries=6)
    elif kind == "systemone":
        url = base_url or _missing("CLICKER_DECIDER_BASE_URL", kind)
        decider = SystemOne(url, model, get("CLICKER_DECIDER_API_KEY"), Profile(model or "systemone"), timeout=60.0)
    elif kind == "letters":
        decider = Letters(
            base_url or LETTERS_BASE_URL,
            _number(get, "CLICKER_DECIDER_TEMPERATURE", 1.0),
            Profile(model or "letters", 16),
            api_key=get("CLICKER_DECIDER_API_KEY"),
        )
    elif kind == "chat":
        try:
            writer = writer_from_env(env)
        except ValueError as e:
            raise ConfigError(str(e)) from e
        if writer is None:
            raise ConfigError(
                "CLICKER_DECIDER=chat asks the writer's endpoint: set ANTHROPIC_API_KEY, CLICKER_WRITER_BASE_URL "
                "or CLICKER_WRITER_API=claude-code (export it or put it in .env)"
            )
        name = model or writer.settings.model
        decider = chat.Chat(writer, model, Profile(name, min_confidence=chat.MIN_CONFIDENCE))
    elif kind in (found := plugins()):
        decider = found[kind].load()(env)
    else:
        raise ConfigError(f"CLICKER_DECIDER must be one of {', '.join([*KINDS, *sorted(found)])}, not {kind!r}")
    decider = _tuned(decider, get)
    decider = Knockout(decider) if decider.profile.max_options < MAX_OPTIONS else decider
    if second := get("CLICKER_SECOND_OPINION"):
        return SecondOpinion(decider, from_env({**env, "CLICKER_DECIDER_MODEL": second, "CLICKER_SECOND_OPINION": ""}))
    return decider


def plugins() -> dict[str, EntryPoint]:
    """The backends installed packages add, by name."""
    return {ep.name.lower(): ep for ep in entry_points(group=GROUP) if ep.name.lower() not in KINDS}


def _tuned(decider: Decider, get) -> Decider:
    profile = decider.profile
    profile = replace(
        profile,
        max_options=int(_number(get, "CLICKER_DECIDER_MAX_OPTIONS", profile.max_options)),
        min_confidence=_number(get, "CLICKER_MIN_CONFIDENCE", profile.min_confidence),
    )
    decider.profile = profile
    return decider


def _number(get, name: str, default: float) -> float:
    raw = get(name)
    if raw is None:
        return default
    try:
        return float(raw)
    except ValueError as e:
        raise ConfigError(f"{name} must be a number, not {raw!r}") from e


def _missing(name: str, kind: str):
    raise ConfigError(f"{name} is not set; CLICKER_DECIDER={kind} needs it (export it or put it in .env)")
