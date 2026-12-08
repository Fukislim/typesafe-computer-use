"""`clicker-listen`: hold the key to say a goal, release to run it under the command's policy, press
during a run to stop it; the microphone, the keyboard tap and the system voice stay off the machine."""

from __future__ import annotations

import threading
from pathlib import Path

import pytest

from typesafe_computer_use import listen, voice_macos
from typesafe_computer_use.cli import policy_from
from typesafe_computer_use.session import Result


class Recorder:
    """A session whose runs block until `finish` and end aborted when asked to stop."""

    def __init__(self, answer: str | None = "Sep 19 in Miami."):
        self.answer = answer
        self.goals: list[tuple[str, bool, int]] = []
        self.started = threading.Event()
        self.finish = threading.Event()

    def run(self, goal, *, act, steps, stop):
        self.goals.append((goal, act, steps))
        self.started.set()
        while not self.finish.wait(0.01):
            if stop():
                return Result("aborted (stopped by the host)", None, None, [], Path("runs/x"))
        return Result("done", self.answer, True, [], Path("runs/x"))


def listener(session: Recorder, heard: str = "find the concert") -> tuple[listen.Listener, list[str]]:
    said: list[str] = []

    def hear(released: threading.Event) -> str:
        assert released.wait(2)
        return heard

    return listen.Listener(session, hear, said.append, steps=7, log=lambda _: None), said


def finish(lst: listen.Listener) -> None:
    assert lst.worker is not None
    lst.worker.join(2)
    assert not lst.worker.is_alive()


def test_a_held_goal_runs_and_acts_once_released_and_the_answer_is_spoken():
    session = Recorder()
    lst, said = listener(session)
    lst.press()
    lst.release()
    assert session.started.wait(2)
    session.finish.set()
    finish(lst)
    assert session.goals == [("find the concert", True, 7)]
    assert said == ["Working on find the concert", "Sep 19 in Miami."]


def test_pressing_during_a_run_stops_it():
    session = Recorder()
    lst, said = listener(session)
    lst.press()
    lst.release()
    assert session.started.wait(2)
    lst.press()
    finish(lst)
    assert said[-1] == "Stopped"
    assert len(session.goals) == 1


def test_nothing_heard_runs_nothing_and_a_failure_is_spoken():
    session = Recorder()
    lst, said = listener(session, heard="  ")
    lst.press()
    lst.release()
    finish(lst)

    def deaf(_released):
        raise voice_macos.SpeechError("microphone access is off")

    lst.hear = deaf
    lst.press()
    finish(lst)
    assert session.goals == []
    assert said == ["microphone access is off"]


def test_a_finished_run_without_an_answer_says_how_it_ended():
    assert listen.spoken(Result("step limit", None, None, [], Path("x"))) == "Finished: step limit"


def test_the_command_runs_under_the_policy_it_was_given():
    args = listen.parse(["--allow-app", "Safari", "--allow-domain", "www.example.com", "--refuse", "type_text"])
    policy = policy_from(args)
    assert policy.apps == {"Safari"} and policy.domains == {"example.com"} and policy.refused == {"type_text"}
    assert (policy.max_steps, policy.max_seconds) == (20, 300.0)
    assert policy_from(listen.parse([])).refusal("click", kind="click", app="Finder") is not None


@pytest.mark.parametrize("name", ["listen_utterance", "speak", "beep", "_tap", "_ensure_microphone", "_ensure_speech"])
def test_the_microphone_keyboard_tap_and_voice_refuse_under_test(name):
    with pytest.raises(RuntimeError, match=f"voice_macos.{name}"):
        getattr(voice_macos, name)()
