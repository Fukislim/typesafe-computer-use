"""The decision model seam: the System One wire format, the HTTP and letters backends, and choosing one."""

from __future__ import annotations

import json
import math
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from types import SimpleNamespace

import pytest

from typesafe_computer_use import deciders, letters
from typesafe_computer_use.decider import (
    Choice,
    ChoiceAnswer,
    DeciderError,
    Noul,
    NoulAnswer,
    SystemOne,
    answer_from_wire,
    answer_to_wire,
    question_from_wire,
    question_to_wire,
    retry_after,
)
from typesafe_computer_use.knockout import Knockout
from typesafe_computer_use.letters import Letters
from typesafe_computer_use.testing.world import Page, World, drive, scripted


@pytest.fixture
def server():
    """A local HTTP server whose replies a test sets per path; it records every request."""
    seen: list[dict] = []
    routes: dict = {}

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            seen.append({"path": self.path, "headers": {k.lower(): v for k, v in self.headers.items()}, "body": body})
            status, out, *headers = routes[self.path](body)
            data = json.dumps(out).encode()
            self.send_response(status)
            for name, value in (headers[0] if headers else {}).items():
                self.send_header(name, value)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def log_message(self, format, *args):
            pass

    httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=httpd.serve_forever, kwargs={"poll_interval": 0.01}, daemon=True).start()
    yield SimpleNamespace(url=f"http://127.0.0.1:{httpd.server_port}", seen=seen, routes=routes)
    httpd.shutdown()


QUESTIONS = {
    "kind": Choice(instructions="Which action?", criteria={"click": "Click it", "wait": "Wait"}),
    "ok": Noul(instructions="Is it done?"),
}


def test_questions_and_answers_round_trip_through_the_wire():
    for question in [*QUESTIONS.values(), Noul("Done?", {"true": "Yes", "false": "No"})]:
        assert question_from_wire(question_to_wire(question)) == question
    for answer in [ChoiceAnswer("click", {"click": 0.8, "wait": 0.2}, 0.8), NoulAnswer(0.3)]:
        assert answer_from_wire(answer_to_wire(answer)) == answer


def test_systemone_sends_the_typesafe_request_shape_and_reads_the_reply(server):
    server.routes["/v1/systemone"] = lambda body: (
        200,
        {
            "model": "jev-1",
            "usage": {"input_tokens": 120, "output_tokens": 0},
            "answers": {
                "kind": {"type": "choice", "choice": "wait", "confidence": 0.7, "probabilities": {"click": 0.3, "wait": 0.7}},
                "ok": {"type": "noul", "noul": 0.1},
            },
        },
    )
    decider = SystemOne(server.url + "/v1/systemone/", model="jev-latest", api_key="sk-test")

    reply = decider.system_one(state={"goal": "g"}, questions=QUESTIONS)

    request = server.seen[0]
    assert request["path"] == "/v1/systemone"
    assert request["headers"]["authorization"] == "Bearer sk-test"
    assert request["headers"]["user-agent"].startswith("typesafe-computer-use/")
    assert request["body"] == {
        "state": {"goal": "g"},
        "model": "jev-latest",
        "questions": {
            "kind": {"type": "choice", "instructions": "Which action?", "criteria": {"click": "Click it", "wait": "Wait"}},
            "ok": {"type": "noul", "instructions": "Is it done?"},
        },
    }
    assert reply.answers == {"kind": ChoiceAnswer("wait", {"click": 0.3, "wait": 0.7}, 0.7), "ok": NoulAnswer(0.1)}
    assert (reply.model, reply.usage.input_tokens) == ("jev-1", 120)


def test_a_local_server_gets_no_model_and_no_key(server):
    server.routes["/v1/systemone"] = lambda body: (200, {"answers": {"ok": {"type": "noul", "noul": 0.9}}})

    SystemOne(server.url).system_one(state={}, questions={"ok": QUESTIONS["ok"]})

    assert "model" not in server.seen[0]["body"]
    assert "authorization" not in server.seen[0]["headers"]


def test_systemone_retries_a_busy_server_and_reports_a_refusal(server):
    replies = iter([(503, {}), (200, {"answers": {"ok": {"type": "noul", "noul": 0.5}}}), (400, {"error": "bad criteria"})])
    server.routes["/v1/systemone"] = lambda body: next(replies)
    decider = SystemOne(server.url, backoff=0)

    assert decider.system_one(state={}, questions={"ok": QUESTIONS["ok"]}).answers["ok"].noul == 0.5
    with pytest.raises(DeciderError, match=r"400.*bad criteria"):
        decider.system_one(state={}, questions={"ok": QUESTIONS["ok"]})
    assert len(server.seen) == 3


def test_systemone_waits_as_long_as_a_rate_limit_asks(server, monkeypatch):
    waits: list[float] = []
    monkeypatch.setattr("typesafe_computer_use.decider.time.sleep", waits.append)
    replies = iter([(429, {}, {"Retry-After": "7"}), (200, {"answers": {"ok": {"type": "noul", "noul": 0.5}}})])
    server.routes["/v1/systemone"] = lambda body: next(replies)

    SystemOne(server.url).system_one(state={}, questions={"ok": QUESTIONS["ok"]})

    assert waits == [7.0]


@pytest.mark.parametrize(
    ("header", "seconds"), [(None, None), ("2", 2.0), ("3600", 60.0), ("Wed, 21 Oct 2026 07:28:00 GMT", None)]
)
def test_retry_after_reads_seconds_and_caps_them(header, seconds):
    assert retry_after(header) == seconds


def test_systemone_settles_one_option_choices_itself_and_drops_refusals(server):
    server.routes["/v1/systemone"] = lambda body: (
        200,
        {
            "answers": {
                "kind": {"type": "choice", "choice": "click", "probabilities": {"click": 0.9, "wait": 0.1}, "confidence": 0.9},
                "key": {"type": "refusal"},
            }
        },
    )
    questions = {
        "kind": QUESTIONS["kind"],
        "key": Choice("Which key?", {"return": "Return", "escape": "Escape"}),
        "item": Choice("Which item?", {"0": "Buy"}),
    }

    reply = SystemOne(server.url).system_one(state={}, questions=questions)

    assert set(server.seen[0]["body"]["questions"]) == {"kind", "key"}
    assert reply.answers == {
        "kind": ChoiceAnswer("click", {"click": 0.9, "wait": 0.1}, 0.9),
        "item": ChoiceAnswer("0", {"0": 1.0}, 1.0),
    }


def test_a_scenario_runs_end_to_end_through_the_http_backend(server, monkeypatch, tmp_path):
    """The loop as it ships, its decisions crossing a real HTTP hop in the System One wire format."""

    def serve(fake):
        def answer(body):
            questions = {name: question_from_wire(q) for name, q in body["questions"].items()}
            reply = fake.system_one(state=body["state"], questions=questions)
            return 200, {"model": "fake", "answers": {k: answer_to_wire(a) for k, a in reply.answers.items()}}

        server.routes["/v1/systemone"] = answer
        return SystemOne(server.url)

    world = World(
        [
            Page(name="home", items=["Shows", "About"], on={"click:Shows": "shows"}),
            Page(name="shows", items=["Next show: Friday"], url="https://example.com/shows"),
        ]
    )
    state = drive(
        world, scripted(("click_item", "Shows"), ("done", None)), monkeypatch=monkeypatch, tmp_path=tmp_path, decider=serve
    )

    assert state.outcome == "done"
    assert world.page.name == "shows"
    request = json.loads((tmp_path / "run" / "step-001-request.json").read_text())
    assert request["questions"]["kind"]["type"] == "choice"
    assert server.seen[0]["body"]["questions"] == request["questions"]


def test_the_payload_text_shows_every_question_the_step_sent(monkeypatch, tmp_path):
    world = World(
        [
            Page(name="home", items=["Shows", "About"], on={"click:Shows": "shows"}, offscreen=("Settings",)),
            Page(name="shows", items=["Next show: Friday"]),
        ]
    )
    drive(world, scripted(("click_item", "Shows"), ("done", None)), monkeypatch=monkeypatch, tmp_path=tmp_path)

    request = json.loads((tmp_path / "run" / "step-001-request.json").read_text())
    payload = (tmp_path / "run" / "step-001-payload.txt").read_text()
    assert {"kind", "site", "item", "offscreen"} <= set(request["questions"])
    assert json.dumps(request["state"], indent=2) in payload
    for name, question in request["questions"].items():
        assert f"QUESTION {name}  ({question['type']})" in payload
        assert question["instructions"] in payload
        assert json.dumps(question["criteria"], indent=2) in payload


def llama(server, logprobs: dict[str, float]):
    server.routes["/tokenize"] = lambda body: (200, {"tokens": list(range(len(body["content"]) // 10))})
    server.routes["/completion"] = lambda body: (
        200,
        {"completion_probabilities": [{"top_logprobs": [{"token": t, "logprob": lp} for t, lp in logprobs.items()]}]},
    )


def test_letters_reads_the_option_letters_probabilities(server):
    """A letter missing from the top logprobs ranks below the lowest one listed."""
    llama(server, {"A": math.log(0.2), "B": math.log(0.6), "C": math.log(0.1)})
    decider = Letters(server.url)

    reply = decider.system_one(
        state={"goal": "g"}, questions={"pick": Choice("Which?", {"x": "X", "y": "Y", "z": "Z", "w": "W"}), "ok": Noul("Done?")}
    )

    pick = reply.answers["pick"]
    assert pick.choice == "y"
    assert pick.probabilities["y"] == pytest.approx(0.6 / (0.2 + 0.6 + 0.1 + 0.1 * math.exp(-2)))
    assert pick.probabilities["w"] < pick.probabilities["z"]
    assert reply.answers["ok"].noul == pytest.approx(0.2 / 0.8)
    prompt = server.seen[0]["body"]["content"]
    assert '"letter": "D", "description": "w: W"' in prompt and "<think>\n\n</think>" in prompt
    assert server.seen[0]["body"]["parse_special"] is True
    assert server.seen[1]["body"]["n_predict"] == 1


def test_letters_sends_the_api_key_only_when_one_is_set(server):
    llama(server, {"A": 0.0})
    question = {"pick": Choice("Which?", {"x": "X", "y": "Y"})}
    Letters(server.url).system_one(state={}, questions=question)
    Letters(server.url, api_key="sk-test").system_one(state={}, questions=question)
    assert "authorization" not in server.seen[0]["headers"]
    assert {s["headers"]["authorization"] for s in server.seen[2:]} == {"Bearer sk-test"}


def test_letters_temperature_flattens_the_distribution():
    sharp = letters.distribution({"A": 0.0, "B": -2.0}, ["a", "b"], 1.0)
    flat = letters.distribution({"A": 0.0, "B": -2.0}, ["a", "b"], 2.0)
    assert flat["a"] < sharp["a"] and sum(flat.values()) == pytest.approx(1.0)


def test_letters_refuses_more_options_than_it_has_letters_for(server):
    llama(server, {"A": 0.0})
    with pytest.raises(DeciderError, match="17 options"):
        Letters(server.url).system_one(state={}, questions={"pick": Choice("Which?", {str(i): str(i) for i in range(17)})})


@pytest.mark.parametrize(
    ("env", "kind", "base", "model"),
    [
        ({"TYPESAFE_API_KEY": "k"}, SystemOne, "https://api.typesafe.ai", "jev-latest"),
        ({"CLICKER_DECIDER": "liquid", "LIQUID_API_KEY": "k"}, SystemOne, "https://api.liquid.ai/decisions", "d1.2"),
        (
            {"CLICKER_DECIDER": "opencode", "OPENCODE_API_KEY": "k"},
            SystemOne,
            "https://opencode.ai/inference/go/systemone",
            "jev-1.14",
        ),
        (
            {"CLICKER_DECIDER": "opencode", "OPENCODE_API_KEY": "k", "CLICKER_DECIDER_MODEL": "gemini-decision-1"},
            SystemOne,
            "https://opencode.ai/inference/go/systemone",
            "gemini-decision-1",
        ),
        (
            {"CLICKER_DECIDER": "systemone", "CLICKER_DECIDER_BASE_URL": "http://127.0.0.1:9931"},
            SystemOne,
            "http://127.0.0.1:9931",
            None,
        ),
        ({"CLICKER_DECIDER": "letters"}, Letters, "http://127.0.0.1:8080", None),
    ],
)
def test_the_environment_picks_the_backend(env, kind, base, model):
    decider = deciders.from_env(env)
    decider = decider.inner if isinstance(decider, Knockout) else decider
    assert isinstance(decider, kind)
    assert decider.base_url == base
    assert getattr(decider, "model", None) == model


def test_the_environment_tunes_the_profile():
    decider = deciders.from_env(
        {"CLICKER_DECIDER": "letters", "CLICKER_DECIDER_TEMPERATURE": "1.22", "CLICKER_MIN_CONFIDENCE": "0.55"}
    )
    assert isinstance(decider, Knockout)
    assert decider.inner.temperature == 1.22
    assert (decider.inner.profile.max_options, decider.inner.profile.min_confidence) == (16, 0.55)
    assert (decider.profile.max_options, decider.profile.min_confidence) == (255, 0.55)


@pytest.mark.parametrize(
    ("env", "threshold"),
    [
        ({"CLICKER_DECIDER_MODEL": "gemini-decision-1"}, 0.28),
        ({}, 0.36),
        ({"CLICKER_DECIDER_MODEL": "gpt-6-luna-decision"}, 0.24),
        ({"CLICKER_DECIDER_MODEL": "a-new-model"}, 0.4),
        ({"CLICKER_DECIDER_MODEL": "gemini-decision-1", "CLICKER_MIN_CONFIDENCE": "0.5"}, 0.5),
    ],
)
def test_an_opencode_model_gets_the_threshold_fitted_for_it(env, threshold):
    decider = deciders.from_env({"CLICKER_DECIDER": "opencode", "OPENCODE_API_KEY": "k", **env})
    assert decider.profile.min_confidence == threshold


def test_a_model_that_takes_every_option_is_not_wrapped():
    env = {"CLICKER_DECIDER": "systemone", "CLICKER_DECIDER_BASE_URL": "http://127.0.0.1:9931"}
    assert isinstance(deciders.from_env(env), SystemOne)
    assert isinstance(deciders.from_env(env | {"CLICKER_DECIDER_MAX_OPTIONS": "32"}), Knockout)


@pytest.mark.parametrize(
    ("env", "message"),
    [
        ({}, "TYPESAFE_API_KEY is not set"),
        ({"CLICKER_DECIDER": "liquid"}, "LIQUID_API_KEY is not set"),
        ({"CLICKER_DECIDER": "opencode", "TYPESAFE_API_KEY": "k"}, "OPENCODE_API_KEY is not set"),
        ({"CLICKER_DECIDER": "systemone"}, "CLICKER_DECIDER_BASE_URL is not set"),
        ({"CLICKER_DECIDER": "magic"}, "must be one of"),
        ({"CLICKER_DECIDER": "letters", "CLICKER_MIN_CONFIDENCE": "high"}, "must be a number"),
    ],
)
def test_a_bad_environment_says_what_is_missing(env, message):
    with pytest.raises(deciders.ConfigError, match=message):
        deciders.from_env(env)
