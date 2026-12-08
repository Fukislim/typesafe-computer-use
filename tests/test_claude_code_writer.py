"""The writer through a signed-in Claude Code: every tool off, the schema enforced by the CLI, the
screenshot passed as an image block, and a failed run refused like any writer failure."""

from __future__ import annotations

import json

import pytest

from typesafe_computer_use import WriterSettings, make_writer
from typesafe_computer_use import claude_code_writer as ccw
from typesafe_computer_use.writer import WriterError, compose_answer, compose_url, provider, writer_from_env

ANSWER = {"achieved": True, "answer": "Sep 19 in Miami.", "focus": "", "question": ""}


def stream(*events: dict) -> str:
    return "\n".join(json.dumps(e) for e in events) + "\n"


def success(structured: dict) -> str:
    init = {"type": "system", "subtype": "init", "tools": ["StructuredOutput"], "mcp_servers": []}
    return stream(init, {"type": "result", "subtype": "success", "is_error": False, "structured_output": structured})


class Runs:
    """Every `claude` run the writer starts, answered from `replies` in order."""

    def __init__(self):
        self.seen: list[tuple[list[str], dict]] = []
        self.replies: list[str] = []

    def __call__(self, command: list[str], stdin: str, timeout: float) -> str:
        self.seen.append((command, json.loads(stdin)))
        return self.replies.pop(0)


@pytest.fixture
def runs(monkeypatch) -> Runs:
    fake = Runs()
    monkeypatch.setattr(ccw, "_run", fake)
    return fake


def flag(command: list[str], name: str) -> str:
    return command[command.index(name) + 1]


def test_a_request_runs_claude_with_nothing_to_act_with_and_the_schema_enforced(runs):
    runs.replies.append(success({"ok": True, "url": "https://example.com", "reason": "the site"}))
    writer = make_writer(WriterSettings(api="claude-code", model="claude-haiku-4-5"))
    assert compose_url(writer, "open example", []) == "https://example.com"
    ((command, request),) = runs.seen
    assert command[0] == "claude"
    assert flag(command, "--tools") == "" and flag(command, "--setting-sources") == ""
    assert {"--strict-mcp-config", "--disable-slash-commands", "--no-session-persistence"} <= set(command)
    assert flag(command, "--model") == "claude-haiku-4-5"
    assert json.loads(flag(command, "--json-schema"))["required"] == ["ok", "url", "reason"]
    assert "schema" not in flag(command, "--system-prompt")
    assert request["message"]["content"][0]["type"] == "text"


def test_the_answer_reads_the_screenshot_on_the_answer_model(runs, screen, make_item):
    runs.replies.append(success(ANSWER))
    writer = make_writer(WriterSettings(api="claude-code", answer_model="claude-sonnet-5"))
    answer = compose_answer(writer, "find the concert", screen, [make_item(0, "SEP 19")], [], "the goal is achieved")
    assert answer.text == "Sep 19 in Miami."
    ((command, request),) = runs.seen
    assert flag(command, "--model") == "claude-sonnet-5"
    assert [block["type"] for block in request["message"]["content"]] == ["image", "text"]


@pytest.mark.parametrize(
    "output",
    [
        stream({"type": "result", "subtype": "error_max_turns", "is_error": True, "result": "too many turns"}),
        stream({"type": "system", "subtype": "init"}),
        "",
    ],
)
def test_a_failed_run_is_a_writer_error(output):
    with pytest.raises(WriterError, match="claude failed"):
        ccw.final_result(output)


def test_the_command_line_picks_it_by_name_and_says_so(clean_env):
    clean_env.setenv("CLICKER_WRITER_API", "claude-code")
    writer = writer_from_env()
    assert writer is not None and isinstance(writer.client, ccw.ClaudeCodeWriter)
    assert provider(writer).startswith("the claude command (claude-code API)  models: claude-haiku-4-5 (writing)")
    assert not writer.settings.custom
