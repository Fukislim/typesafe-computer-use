import os
from types import SimpleNamespace

import pytest

from typesafe_computer_use.calls import Calls, MeteredWriter
from typesafe_computer_use.config import WriterSettings, load_dotenv
from typesafe_computer_use.writer import (
    WriterError,
    checked,
    compose_url,
    make_writer,
    parse_json,
    provider,
    valid_url,
    writer_from_env,
)


def test_dotenv_sets_only_missing_keys(tmp_path, monkeypatch):
    monkeypatch.setenv("CLICKER_TEST_PRESENT", "keep")
    monkeypatch.delenv("CLICKER_TEST_NEW", raising=False)
    (tmp_path / ".env").write_text('# comment\nCLICKER_TEST_PRESENT=override\nCLICKER_TEST_NEW="quoted value"\nbroken line\n')
    load_dotenv(tmp_path / ".env")
    assert os.environ["CLICKER_TEST_PRESENT"] == "keep"
    assert os.environ["CLICKER_TEST_NEW"] == "quoted value"


def test_dotenv_missing_file_is_fine(tmp_path):
    load_dotenv(tmp_path / "nope.env")


@pytest.mark.parametrize(
    ("given", "expected"),
    [
        ("http://localhost:8081", "http://localhost:8081"),
        ("http://localhost:8081/", "http://localhost:8081"),
        ("http://localhost:8081/v1", "http://localhost:8081"),
        ("http://localhost:8081/v1/messages", "http://localhost:8081"),
        ("https://proxy.example.com/v1/messages/", "https://proxy.example.com"),
    ],
)
def test_the_writer_endpoint_accepts_any_of_its_spellings(given, expected, clean_env):
    clean_env.setenv("CLICKER_WRITER_BASE_URL", given)
    assert WriterSettings.from_env().base_url == expected
    assert WriterSettings(base_url=given).base_url == expected


def test_the_anthropic_base_url_is_left_to_the_sdk(clean_env):
    clean_env.setenv("ANTHROPIC_BASE_URL", "http://localhost:8081")
    assert WriterSettings.from_env().base_url is None


def test_an_endpoint_of_its_own_needs_no_key(clean_env, endpoint):
    clean_env.setenv("CLICKER_WRITER_BASE_URL", f"{endpoint.url}/v1/messages")
    assert compose_url(writer_from_env(), "open example", []) == "https://example.com"
    (request,) = endpoint.seen
    assert request["path"] == "/v1/messages"
    assert request["headers"]["x-api-key"] == "not-needed"


def test_the_endpoint_key_goes_to_the_endpoint_and_no_anthropic_credential_does(clean_env, endpoint):
    clean_env.setenv("CLICKER_WRITER_BASE_URL", endpoint.url)
    clean_env.setenv("CLICKER_WRITER_API_KEY", "proxy-key")
    clean_env.setenv("ANTHROPIC_API_KEY", "sk-ant-real")
    clean_env.setenv("ANTHROPIC_AUTH_TOKEN", "oauth-real")
    compose_url(writer_from_env(), "open example", [])
    headers = endpoint.seen[0]["headers"]
    assert headers["x-api-key"] == "proxy-key"
    assert headers["authorization"] == "Bearer proxy-key"
    assert not any("sk-ant-real" in v or "oauth-real" in v for v in headers.values())


def test_a_bearer_token_still_goes_out_as_a_bearer_token(clean_env, endpoint):
    clean_env.setenv("ANTHROPIC_BASE_URL", endpoint.url)
    clean_env.setenv("ANTHROPIC_AUTH_TOKEN", "oauth-real")
    compose_url(writer_from_env(), "open example", [])
    headers = endpoint.seen[0]["headers"]
    assert headers["authorization"] == "Bearer oauth-real"
    assert "x-api-key" not in headers


def test_the_library_writer_reads_its_settings_and_no_environment(clean_env, endpoint):
    for name, value in {
        "CLICKER_WRITER_MODEL": "env-model",
        "CLICKER_WRITER_API": "openai",
        "ANTHROPIC_API_KEY": "sk-env",
    }.items():
        clean_env.setenv(name, value)
    writer = make_writer(WriterSettings(base_url=endpoint.url, model="gemma3:4b"), api_key="mine")
    assert compose_url(writer, "open example", []) == "https://example.com"
    request = endpoint.seen[0]
    assert (request["path"], request["body"]["model"], request["headers"]["x-api-key"]) == ("/v1/messages", "gemma3:4b", "mine")
    assert make_writer() is None and make_writer(api_key="sk-mine") is not None


def test_settings_refuse_an_unknown_api():
    with pytest.raises(ValueError, match="must be one of"):
        WriterSettings(api="grpc")


def test_without_credentials_or_an_endpoint_there_is_no_writer(clean_env):
    assert writer_from_env() is None


def test_a_custom_endpoint_is_told_the_schema_in_the_prompt_and_thinks_not(clean_env, endpoint):
    """The writer is metered, as the runner hands it out. Thinking on by default would spend the
    whole 200-token budget of `compose_url` and leave no text."""
    clean_env.setenv("CLICKER_WRITER_BASE_URL", endpoint.url)
    endpoint.state["reply"] = 'Here you go:\n```json\n{"ok": true, "url": "https://example.com", "reason": "x"}\n```'
    assert compose_url(MeteredWriter(writer_from_env(), Calls()), "open example", []) == "https://example.com"
    assert '"required": ["ok", "url", "reason"]' in endpoint.seen[0]["body"]["system"]
    assert endpoint.seen[0]["body"]["thinking"] == {"type": "disabled"}


@pytest.mark.parametrize(
    ("env", "custom"),
    [
        ({}, False),
        ({"ANTHROPIC_BASE_URL": "https://api.anthropic.com"}, False),
        ({"ANTHROPIC_BASE_URL": "http://localhost:1234"}, True),
        ({"CLICKER_WRITER_BASE_URL": "http://localhost:1234/v1/messages"}, True),
    ],
)
def test_the_endpoint_is_custom_whichever_variable_names_it(clean_env, env, custom):
    for name, value in env.items():
        clean_env.setenv(name, value)
    assert WriterSettings.from_env().custom is custom


def test_anthropic_itself_gets_the_schema_only_through_output_config(clean_env, monkeypatch):
    clean_env.setenv("ANTHROPIC_API_KEY", "sk-ant-test")
    writer = writer_from_env()
    sent = {}

    def create(**kwargs):
        sent.update(kwargs)
        return SimpleNamespace(content=[SimpleNamespace(type="text", text='{"ok": false, "url": "", "reason": ""}')])

    monkeypatch.setattr(writer.messages, "create", create)
    compose_url(writer, "open example", [])
    assert "schema" not in sent["system"]
    assert "thinking" not in sent
    assert sent["output_config"]["format"]["schema"]["required"] == ["ok", "url", "reason"]


def test_the_startup_line_leaves_credentials_out_of_the_url(clean_env):
    clean_env.setenv("CLICKER_WRITER_BASE_URL", "https://user:secret@proxy.example.com/v1/messages")
    line = provider(writer_from_env())
    assert line.startswith("https://proxy.example.com (anthropic API)  models:")
    assert "secret" not in line


@pytest.mark.parametrize(
    ("reply", "expected"),
    [
        ('{"fill": true}', {"fill": True}),
        ('```json\n{"fill": false}\n```', {"fill": False}),
        ('Sure thing:\n{"fill": true, "text": "hi"}\nHope that helps.', {"fill": True, "text": "hi"}),
    ],
)
def test_the_writer_reply_is_read_whether_or_not_it_came_plain(reply, expected):
    assert parse_json(reply) == expected


FILL = {"fill": {"type": "boolean"}, "text": {"type": "string"}}


def test_a_reply_wrapped_in_the_schema_it_was_shown_is_read_from_inside():
    echoed = {"type": "object", "properties": {"fill": True, "text": "canal cruise"}, "required": ["fill", "text"]}
    assert checked(echoed, FILL) == {"fill": True, "text": "canal cruise"}
    with pytest.raises(WriterError, match="no boolean 'fill'"):
        checked({"type": "object", "properties": {"fill": {"type": "boolean"}}}, FILL)


def test_a_null_string_reads_as_empty_and_a_null_flag_does_not():
    assert checked({"fill": True, "text": None}, FILL) == {"fill": True, "text": ""}
    with pytest.raises(WriterError, match="no boolean 'fill'"):
        checked({"fill": None, "text": "x"}, FILL)


def test_a_reply_without_any_json_says_so():
    with pytest.raises(WriterError, match="without usable JSON"):
        parse_json("I am not able to help with that.")


def test_valid_url():
    assert valid_url("https://www.cnn.com")
    assert valid_url("https://news.ycombinator.com/newest")
    assert not valid_url("http://www.cnn.com")
    assert not valid_url("https://localhost")
    assert not valid_url("https://www.cnn.com/a b")
    assert not valid_url("")
