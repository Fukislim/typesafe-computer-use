"""Tunables, the site catalog, and environment loading.

MAX_OPTIONS is the TypeSafe Choice ceiling. Each handoff is a call to the answer model, a few
seconds and a few cents. The answer model reads screenshots, at each stop and to name unlabelled
icons, so it is worth a stronger reader. The classifier can pick a site in SITES by name; anything
else goes through the writer.
"""

from __future__ import annotations

import os
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlparse

MIN_OCR_CONFIDENCE = 0.3
MAX_OPTIONS = 255
ABORT_CORNER_PX = 4
DEFAULT_MIN_CONFIDENCE = 0.4
DEFAULT_STEPS = 100
DEFAULT_DELAY = 2.0
DEFAULT_HANDOFFS = 10
DEFAULT_WRITER_MODEL = "claude-haiku-4-5"
DEFAULT_ANSWER_MODEL = "claude-sonnet-5"
DEFAULT_BROWSER = "Google Chrome"
ANTHROPIC_HOST = "api.anthropic.com"
WRITER_APIS = ("anthropic", "openai", "claude-code")


@dataclass(frozen=True)
class Shortcut:
    """A keystroke press_key sends, named by what it does. The chord is the Mac's; each adapter
    spells it the way its platform does, Command as Control off the Mac.

    `SHORTCUTS` repeats no fixed action: Back is go_back, a page at a time is scroll_down and
    scroll_up, and Return and Escape are press_enter and press_escape.
    """

    key: str
    description: str
    command: bool = False
    shift: bool = False


SHORTCUTS: dict[str, Shortcut] = {
    "save": Shortcut("s", "Save the document.", command=True),
    "undo": Shortcut("z", "Undo the last change.", command=True),
    "redo": Shortcut("z", "Redo what was undone.", command=True, shift=True),
    "copy": Shortcut("c", "Copy the selection.", command=True),
    "cut": Shortcut("x", "Cut the selection.", command=True),
    "paste": Shortcut("v", "Paste into the focused field.", command=True),
    "select_all": Shortcut("a", "Select all in the field or document.", command=True),
    "find": Shortcut("f", "Open the find bar.", command=True),
    "new": Shortcut("n", "New document, note, message or window.", command=True),
    "new_tab": Shortcut("t", "Open a new tab.", command=True),
    "close": Shortcut("w", "Close the front tab or window.", command=True),
    "forward": Shortcut("]", "Go forward after going back.", command=True),
    "reload": Shortcut("r", "Reload the page.", command=True),
    "next_field": Shortcut("tab", "Tab to the next field."),
    "previous_field": Shortcut("tab", "Shift-Tab to the previous field.", shift=True),
    "backspace": Shortcut("delete", "Delete the character before the caret."),
    "up": Shortcut("up", "Arrow up."),
    "down": Shortcut("down", "Arrow down."),
    "left": Shortcut("left", "Arrow left."),
    "right": Shortcut("right", "Arrow right."),
    "to_top": Shortcut("up", "Jump to the top.", command=True),
    "to_bottom": Shortcut("down", "Jump to the bottom.", command=True),
    "zoom_in": Shortcut("=", "Zoom in.", command=True),
    "zoom_out": Shortcut("-", "Zoom out.", command=True),
}

SITES: dict[str, str] = {
    "github": "https://github.com/",
    "gmail": "https://mail.google.com/",
    "google_calendar": "https://calendar.google.com/",
    "launchdarkly": "https://app.launchdarkly.com/",
    "linear": "https://linear.app/",
    "notion": "https://www.notion.so/",
    "slack": "https://app.slack.com/",
    "typesafe_console": "https://console.typesafe.ai/",
}


def load_dotenv(path: Path) -> None:
    """Set KEY=VALUE lines from a .env file into the environment unless already set."""
    if not path.is_file():
        return
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        os.environ.setdefault(key.strip(), value.strip().strip("'\""))


def browser() -> str:
    return os.environ.get("CLICKER_BROWSER", DEFAULT_BROWSER)


@dataclass(frozen=True)
class WriterSettings:
    """Where the writer sends its requests and what it asks for. A writer carries its settings, so
    the library reads none of this from the environment; `from_env` is for the command line.

    `base_url` takes the full request URL as well as the root: `.../v1/messages` comes off for the
    Anthropic API, `.../chat/completions` for the OpenAI one, which keeps its `/v1`. `vision` sends
    the answer model images, the capture at a stop and the icons to name; turn it off for a model
    that reads text only. The reasoning
    efforts go to an OpenAI-API model; None leaves them to the model. `custom` is any endpoint but
    Anthropic's own, which may ignore structured output, so the schema is spelled out in the prompt.
    """

    api: str = "anthropic"
    base_url: str | None = None
    model: str = DEFAULT_WRITER_MODEL
    answer_model: str = DEFAULT_ANSWER_MODEL
    vision: bool = True
    reasoning: str | None = None
    answer_reasoning: str | None = None
    custom: bool = False

    def __post_init__(self) -> None:
        if self.api not in WRITER_APIS:
            raise ValueError(f"the writer API must be one of {', '.join(WRITER_APIS)}, not {self.api!r}")
        base_url = _endpoint(self.base_url, self.api)
        object.__setattr__(self, "base_url", base_url)
        if self.api == "openai" or (self.api == "anthropic" and base_url and urlparse(base_url).hostname != ANTHROPIC_HOST):
            object.__setattr__(self, "custom", True)

    @classmethod
    def from_env(cls, env: Mapping[str, str] | None = None) -> WriterSettings:
        """The CLICKER_WRITER_* and CLICKER_ANSWER_* variables. ANTHROPIC_BASE_URL stays out of
        `base_url`: `writer.writer_from_env` hands it to the Anthropic client together with the
        ANTHROPIC_* credentials, so a key and the endpoint it was meant for always travel as a pair.
        Here it only marks the endpoint as custom."""
        env = os.environ if env is None else env

        def get(name: str) -> str | None:
            return (env.get(name) or "").strip() or None

        api = (get("CLICKER_WRITER_API") or "anthropic").lower()
        if api not in WRITER_APIS:
            raise ValueError(f"CLICKER_WRITER_API must be one of {', '.join(WRITER_APIS)}, not {api!r}")
        vision = (get("CLICKER_WRITER_VISION") or "true").lower()
        if vision not in ("true", "false", "1", "0", "yes", "no"):
            raise ValueError(f"CLICKER_WRITER_VISION must be true or false, not {vision!r}")
        sdk_url = get("ANTHROPIC_BASE_URL")
        return cls(
            api=api,
            base_url=get("CLICKER_WRITER_BASE_URL"),
            model=get("CLICKER_WRITER_MODEL") or DEFAULT_WRITER_MODEL,
            answer_model=get("CLICKER_ANSWER_MODEL") or DEFAULT_ANSWER_MODEL,
            vision=vision in ("true", "1", "yes"),
            reasoning=get("CLICKER_WRITER_REASONING"),
            answer_reasoning=get("CLICKER_ANSWER_REASONING"),
            custom=bool(sdk_url) and urlparse(sdk_url).hostname != ANTHROPIC_HOST,
        )


def _endpoint(raw: str | None, api: str) -> str | None:
    if not raw:
        return None
    base = raw.strip().rstrip("/")
    suffixes = ("/chat/completions",) if api == "openai" else ("/v1/messages", "/messages", "/v1")
    for suffix in suffixes:
        if base.endswith(suffix):
            base = base[: -len(suffix)]
            break
    return base.rstrip("/") or None


def email() -> str | None:
    return os.environ.get("CLICKER_EMAIL") or None
