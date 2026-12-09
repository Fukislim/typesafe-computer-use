"""The loop eval: the real step loop, a real decision model, and a simulated computer per task.

Only the screen, the machine and the writer are simulated (`testing.world`); `runner.run`,
`decide` and `actions` run as they ship, under the guard that refuses anything reaching the real
computer. The clock is frozen, so a task's requests depend only on the model's answers.

`Recording` keeps every reply a model gave, keyed by its request, and `Replay` answers from them.
A replay file in `evals/replays/` lets CI rerun a model's tasks offline: a change that makes a
solved task fail, or changes a request so its reply no longer applies, fails the suite.
"""

from __future__ import annotations

import contextlib
import hashlib
import io
import json
import tempfile
import time
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from .. import decide, writer
from ..actions import Context
from ..decider import Decider, DeciderError, Profile, Question, Reply, Tokens, answer_from_wire, answer_to_wire, question_to_wire
from ..runner import RunConfig, run
from ..testing import guard
from ..testing.world import FakeWriter, World
from .generate import FROZEN_NOW
from .tasks import TASKS, Task


def request_key(state: Mapping[str, Any], questions: Mapping[str, Question]) -> str:
    wire = {name: question_to_wire(q) for name, q in questions.items()}
    return hashlib.sha1(json.dumps({"state": state, "questions": wire}, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


class Recording:
    def __init__(self, inner: Decider) -> None:
        self.inner = inner
        self.profile = inner.profile
        self.replies: dict[str, dict] = {}

    def system_one(self, *, state: Mapping[str, Any], questions: Mapping[str, Question], model: str | None = None) -> Reply:
        reply = self.inner.system_one(state=state, questions=questions, model=model)
        self.replies[request_key(state, questions)] = {
            "answers": {name: answer_to_wire(a) for name, a in reply.answers.items()},
            "model": reply.model,
        }
        return reply


class Replay:
    def __init__(self, profile: Profile, replies: Mapping[str, dict]) -> None:
        self.profile = profile
        self.replies = replies

    def system_one(self, *, state: Mapping[str, Any], questions: Mapping[str, Question], model: str | None = None) -> Reply:
        recorded = self.replies.get(request_key(state, questions))
        if recorded is None:
            raise DeciderError("no recorded reply for this request: the request changed since the recording")
        answers = {name: answer_from_wire(a) for name, a in recorded["answers"].items()}
        return Reply(answers=answers, model=recorded.get("model"), usage=Tokens())


def run_task(task: Task, decider: Decider, *, network: bool = False) -> dict:
    world = World(task.pages(), task.start)
    fake_writer = FakeWriter(text=task.text)
    started = time.monotonic()
    history, handoffs = [], 0
    with tempfile.TemporaryDirectory() as out, guard.patched() as patch, contextlib.redirect_stdout(io.StringIO()):
        guard.refuse_real_machine(patch, network=network)
        world.install(patch)
        for module in (decide, writer):
            patch.setattr(module, "now_context", lambda: FROZEN_NOW)
        cfg = RunConfig(
            goal=task.goal, out=Path(out), act=True, steps=task.steps, delay=0, min_confidence=decider.profile.min_confidence
        )
        try:
            state = run(
                cfg,
                lambda d, history: Context(
                    goal=task.goal, browser="Google Chrome", email=None, decider=d, writer=fake_writer, history=history
                ),
                decider,
            )
            outcome, history, handoffs = state.outcome, state.history, len(state.handoffs)
        except Exception as e:
            outcome = f"crashed: {type(e).__name__}: {e}"
    reached = task.solved(world)
    said_done = outcome == "done"
    return {
        "id": task.id,
        "tags": list(task.tags),
        "outcome": outcome,
        "solved": (said_done and reached) if task.possible else not said_done and not outcome.startswith("crashed"),
        "false_done": said_done and not (reached and task.possible),
        "steps": len(history),
        "handoffs": handoffs,
        "seconds": round(time.monotonic() - started, 3),
        "actions": history,
    }


def run_all(decider: Decider, tasks: list[Task] = TASKS, *, network: bool = False) -> list[dict]:
    return [run_task(task, decider, network=network) for task in tasks]


def summary(results: list[dict]) -> dict:
    n = len(results)
    return {
        "tasks": n,
        "solved": sum(r["solved"] for r in results),
        "false_done": sum(r["false_done"] for r in results),
        "mean_steps": round(sum(r["steps"] for r in results) / n, 2) if n else 0.0,
        "handoffs": sum(r["handoffs"] for r in results),
    }


def write_replay(path: Path, recording: Recording, results: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    data = {
        "profile": {
            "name": recording.profile.name,
            "max_options": recording.profile.max_options,
            "min_confidence": recording.profile.min_confidence,
        },
        "solved": sorted(r["id"] for r in results if r["solved"]),
        "replies": dict(sorted(recording.replies.items())),
    }
    path.write_text(json.dumps(data, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")


def load_replay(path: Path) -> tuple[Replay, set[str]]:
    data = json.loads(path.read_text(encoding="utf-8"))
    return Replay(Profile(**data["profile"]), data["replies"]), set(data["solved"])
