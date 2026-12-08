"""The writer's requests, sent to a signed-in Claude Code (`claude -p`) instead of an API: the
user's own login pays, and no key goes in `.env`.

Screen text reaches the prompt, so the run gets nothing to act with: no built-in tools, no MCP
servers, no skills or slash commands, no settings files, no saved session, and an empty working
folder. The reply is Claude Code's structured output for the request's schema.
"""

from __future__ import annotations

import json
import subprocess
import tempfile
from types import SimpleNamespace

from .writer import WriterError

LOCKED_DOWN = (
    "-p",
    "--tools",
    "",
    "--strict-mcp-config",
    "--disable-slash-commands",
    "--setting-sources",
    "",
    "--no-session-persistence",
    "--input-format",
    "stream-json",
    "--output-format",
    "stream-json",
    "--verbose",
)
TIMEOUT_SECONDS = 180.0


class ClaudeCodeWriter:
    """Claude Code behind the one call the writer makes, `messages.create`."""

    def __init__(self, executable: str = "claude", timeout: float = TIMEOUT_SECONDS):
        self.executable = executable
        self.timeout = timeout
        self.base_url = None
        self.messages = self

    def create(self, *, model: str, system: str, messages: list[dict], output_config=None, **_):
        content = [block for message in messages for block in _blocks(message["content"])]
        request = json.dumps({"type": "user", "message": {"role": "user", "content": content}})
        schema = output_config["format"]["schema"] if output_config else None
        command = [
            self.executable,
            *LOCKED_DOWN,
            "--system-prompt",
            system,
            "--model",
            model,
            *(["--json-schema", json.dumps(schema)] if schema else []),
        ]
        result = final_result(_run(command, request + "\n", self.timeout))
        structured = result.get("structured_output")
        text = json.dumps(structured) if structured is not None else str(result.get("result") or "")
        return SimpleNamespace(content=[SimpleNamespace(type="text", text=text)], usage=None)


def _blocks(content: str | list[dict]) -> list[dict]:
    return [{"type": "text", "text": content}] if isinstance(content, str) else content


def final_result(output: str) -> dict:
    """The `result` event that ends a stream-json run; a failed or missing one is a WriterError."""
    events = [json.loads(line) for line in output.splitlines() if line.strip().startswith("{")]
    result = next((e for e in reversed(events) if e.get("type") == "result"), None)
    if result is None or result.get("is_error") or result.get("subtype") != "success":
        detail = (result or {}).get("result") or output[-300:]
        raise WriterError(f"claude failed: {str(detail)[-300:]}")
    return result


def _run(command: list[str], stdin: str, timeout: float) -> str:
    with tempfile.TemporaryDirectory(prefix="clicker-writer-") as empty:
        try:
            done = subprocess.run(
                command, input=stdin, capture_output=True, text=True, encoding="utf-8", cwd=empty, timeout=timeout
            )
        except (OSError, subprocess.TimeoutExpired) as e:
            raise WriterError(f"claude did not run: {e}") from e
    if done.returncode != 0:
        raise WriterError(f"claude exited {done.returncode}: {(done.stderr or done.stdout)[-300:]}")
    return done.stdout
