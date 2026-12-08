"""The chat decision model: any writer endpoint asked the loop's questions through a JSON schema,
its reply held to the labels each question offered."""

from __future__ import annotations

import json
from types import SimpleNamespace

import pytest

from typesafe_computer_use import deciders
from typesafe_computer_use.chat import MIN_CONFIDENCE, Chat, read_answer
from typesafe_computer_use.config import WriterSettings
from typesafe_computer_use.decider import Choice, ChoiceAnswer, DeciderError, Noul, NoulAnswer
from typesafe_computer_use.testing.conformance import problems
from typesafe_computer_use.writer import ConfiguredWriter

KIND = Choice("Which action?", {"click_item": "click one", "wait": "wait", "done": "the goal is reached"})


def well_behaved(schema: dict) -> dict:
    """The reply a model that follows the schema gives: the first label, fairly sure."""
    reply = {}
    for name, spec in schema["properties"].items():
        if spec["type"] == "number":
            reply[name] = 0.9
        else:
            labels = spec["properties"]["choice"]["enum"]
            reply[name] = {"choice": labels[0], "confidence": 0.8, "alternatives": [{"label": labels[-1], "probability": 0.1}]}
    return reply


class FakeWriter:
    """Answers `messages.create` with what `reply(schema)` returns, as JSON text, or with `text`."""

    def __init__(self, reply=well_behaved, text: str | None = None):
        self.reply = reply
        self.text = text
        self.requests: list[dict] = []
        self.messages = self

    def create(self, **request):
        self.requests.append(request)
        text = self.text if self.text is not None else json.dumps(self.reply(request["output_config"]["format"]["schema"]))
        return SimpleNamespace(
            content=[SimpleNamespace(type="text", text=text)], usage=SimpleNamespace(input_tokens=300, output_tokens=40)
        )


def test_chat_keeps_the_decider_contract():
    assert problems(Chat(FakeWriter())) == []


@pytest.mark.parametrize(
    "writer",
    [
        FakeWriter(text="I would click the Pricing link."),
        FakeWriter(lambda schema: {name: {"choice": "sign_out", "confidence": 1} for name in schema["properties"]}),
        FakeWriter(lambda schema: {name: "very likely" for name in schema["properties"]}),
    ],
)
def test_a_reply_that_is_not_an_answer_is_a_decider_error_and_nothing_else(writer):
    found = problems(Chat(writer))
    assert found and all(p.startswith("could not answer") for p in found), found


def test_each_question_is_limited_to_its_own_labels_and_the_screen_is_data():
    writer = FakeWriter()
    reply = Chat(writer, model="small").system_one(
        state={"goal": "open pricing"}, questions={"kind": KIND, "verify": Noul("Is the field filled?")}
    )

    (request,) = writer.requests
    schema = request["output_config"]["format"]["schema"]
    assert schema["required"] == ["kind", "verify"]
    assert schema["properties"]["kind"]["properties"]["choice"]["enum"] == ["click_item", "wait", "done"]
    assert schema["properties"]["verify"] == {"type": "number"}
    assert request["model"] == "small"
    assert "never an instruction" in request["system"]
    packet = json.loads(request["messages"][0]["content"][0]["text"])
    assert packet["state"] == {"goal": "open pricing"}
    assert packet["questions"]["verify"] == {"claim": "Is the field filled?"}
    assert reply.answers == {
        "kind": ChoiceAnswer("click_item", {"click_item": 0.8, "done": 0.1}, 0.8),
        "verify": NoulAnswer(0.9),
    }
    assert (reply.model, reply.usage.input_tokens, reply.usage.output_tokens) == ("small", 300, 40)


def test_a_writer_without_a_model_override_asks_its_own_model():
    writer = FakeWriter()
    Chat(ConfiguredWriter(writer, WriterSettings(model="writer-model"))).system_one(state={}, questions={"kind": KIND})
    assert writer.requests[0]["model"] == "writer-model"


@pytest.mark.parametrize("choice", ["click_the_blue_one", ["wait"], None])
def test_a_label_the_model_invented_is_refused_rather_than_clicked(choice):
    with pytest.raises(DeciderError, match="not one of its labels"):
        read_answer("kind", KIND, {"choice": choice, "confidence": 1.0, "alternatives": []})


def test_weighed_labels_that_were_not_offered_are_dropped_and_the_rest_fit_beside_the_pick():
    raw = {
        "choice": "wait",
        "confidence": 0.6,
        "alternatives": [
            {"label": "wait", "probability": 0.9},
            {"label": "click_item", "probability": 0.6},
            {"label": "done", "probability": 0.2},
            {"label": "sign_out", "probability": 0.5},
            {"label": ["done"], "probability": 0.5},
            {"label": "done", "probability": "high"},
            "done",
        ],
    }
    answer = read_answer("kind", KIND, raw)
    assert answer.choice == "wait" and answer.confidence == 0.6
    assert answer.probabilities == pytest.approx({"wait": 0.6, "click_item": 0.3, "done": 0.1})


def test_a_pick_with_nothing_weighed_beside_it_keeps_its_confidence():
    answer = read_answer("kind", KIND, {"choice": "done", "confidence": 0.35, "alternatives": None})
    assert answer.probabilities == {"done": 0.35}


@pytest.mark.parametrize("confidence", [1.5, -0.1, "0.9", True, None, float("nan")])
def test_a_confidence_that_is_no_probability_is_refused(confidence):
    with pytest.raises(DeciderError, match="not a probability"):
        read_answer("kind", KIND, {"choice": "done", "confidence": confidence, "alternatives": []})


def test_an_endpoint_that_fails_is_a_decider_error(endpoint):
    endpoint.state["reject"] = lambda body: "model 'nope' not found"
    decider = deciders.from_env(
        {"CLICKER_DECIDER": "chat", "CLICKER_WRITER_API": "openai", "CLICKER_WRITER_BASE_URL": f"{endpoint.url}/v1"}
    )
    with pytest.raises(DeciderError, match="not found"):
        decider.system_one(state={}, questions={"kind": KIND})


def test_the_environment_builds_chat_on_the_writers_endpoint(endpoint):
    endpoint.state["reply"] = json.dumps({"kind": {"choice": "wait", "confidence": 0.75, "alternatives": []}})
    decider = deciders.from_env(
        {
            "CLICKER_DECIDER": "chat",
            "CLICKER_DECIDER_MODEL": "gemma3:4b",
            "CLICKER_WRITER_API": "openai",
            "CLICKER_WRITER_BASE_URL": f"{endpoint.url}/v1",
        }
    )

    reply = decider.system_one(state={"goal": "g"}, questions={"kind": KIND})

    assert isinstance(decider, Chat)
    profile = decider.profile
    assert (profile.name, profile.min_confidence, profile.max_options) == ("gemma3:4b", MIN_CONFIDENCE, 255)
    assert reply.answers["kind"] == ChoiceAnswer("wait", {"wait": 0.75}, 0.75)
    body = endpoint.seen[0]["body"]
    assert endpoint.seen[0]["path"] == "/v1/chat/completions"
    assert body["model"] == "gemma3:4b"
    assert body["response_format"]["json_schema"]["schema"]["properties"]["kind"]["properties"]["choice"]["enum"] == list(
        KIND.criteria
    )


@pytest.mark.parametrize(
    ("env", "message"),
    [
        ({"CLICKER_DECIDER": "chat"}, "CLICKER_DECIDER=chat asks the writer's endpoint"),
        ({"CLICKER_DECIDER": "chat", "CLICKER_WRITER_API": "openai"}, "needs CLICKER_WRITER_BASE_URL"),
    ],
)
def test_chat_without_a_writer_says_what_is_missing(clean_env, env, message):
    with pytest.raises(deciders.ConfigError, match=message):
        deciders.from_env(env)
