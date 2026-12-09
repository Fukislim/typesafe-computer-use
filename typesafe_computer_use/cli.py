"""Command-line entry points: `clicker` and `clicker-inspect`."""

from __future__ import annotations

import argparse
import sys
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path

from . import config, deciders, events, ocr
from .actions import Context
from .decide import ask
from .decider import Decider
from .perception import capture, perceive
from .platform_adapter import desktop
from .policy import Policy
from .report import annotate, ax_count, render_payload
from .runner import RunConfig, run
from .timing import format_timing
from .writer import provider, writer_from_env

DOTENV = Path.cwd() / ".env"


def _prepare() -> Decider:
    config.load_dotenv(DOTENV)
    try:
        return deciders.from_env()
    except deciders.ConfigError as e:
        sys.exit(str(e))


def add_policy_arguments(parser: argparse.ArgumentParser, *, max_steps: int, max_seconds: float) -> None:
    parser.add_argument("--allow-app", action="append", default=[], metavar="APP", help="an app runs may act in; repeat")
    parser.add_argument("--allow-domain", action="append", default=[], metavar="DOMAIN", help="a site runs may open; repeat")
    parser.add_argument("--refuse", action="append", default=[], metavar="KIND", help="an action kind never carried out")
    parser.add_argument("--max-steps", type=int, default=max_steps)
    parser.add_argument("--max-seconds", type=float, default=max_seconds)
    parser.add_argument("--expires-in", type=float, metavar="HOURS", help="no run acts once this many hours have passed")


def policy_from(args: argparse.Namespace) -> Policy:
    return Policy.allowing(
        apps=args.allow_app,
        domains=args.allow_domain,
        refused=args.refuse,
        max_steps=args.max_steps,
        max_seconds=args.max_seconds,
        expires=None if args.expires_in is None else datetime.now(UTC) + timedelta(hours=args.expires_in),
    )


def ask_user(question: str) -> str:
    """Read the user's reply to a question the run has just printed. An empty reply declines to answer.

    The bell is for a user who is watching the browser, not this terminal.
    """
    try:
        return input("\a  > ")
    except EOFError:
        return ""


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(
        prog="clicker",
        description="Drive this computer toward a goal: accessibility tree and OCR, a decision model, deterministic actions.",
    )
    parser.add_argument("goal", help="what you want done on this computer")
    parser.add_argument("--act", action="store_true", help="actually click and type (default: dry run, one step)")
    parser.add_argument("--steps", type=int, default=config.DEFAULT_STEPS, help="max actions before stopping")
    parser.add_argument("--min-confidence", type=float, help="stop below this confidence (default: the decision model's own)")
    parser.add_argument("--delay", type=float, default=config.DEFAULT_DELAY, help="seconds to wait after each action")
    parser.add_argument(
        "--handoffs",
        type=int,
        default=config.DEFAULT_HANDOFFS,
        help="times the writer may send a stopped run back to the classifier with a new focus (0: every stop is final)",
    )
    parser.add_argument("--out", type=Path, default=Path("runs") / time.strftime("%Y%m%d-%H%M%S"), help="run folder")
    parser.add_argument("--image", type=Path, help="replay a saved capture instead of the live screen (never acts)")
    parser.add_argument("--app", help="frontmost app to report during replay")
    parser.add_argument("--url", help="browser URL to report during replay")
    parser.add_argument(
        "--ocr",
        choices=ocr.CHOICES,
        default="native",
        help="native: the platform's own OCR (macOS Vision, Windows OCR); rapidocr: RapidOCR, on any OS (uv sync --extra rapidocr)",
    )
    parser.add_argument(
        "--name-icons",
        action="store_true",
        help="have the writer's answer model name controls with no label and no text: one request per new layout, sending a crop of the screen",
    )
    args = parser.parse_args(argv)

    decider = _prepare()
    if args.act and not desktop.accessibility_trusted():
        sys.exit("this terminal lacks Accessibility permission; grant it in System Settings > Privacy & Security")
    try:
        writer = writer_from_env()
    except ValueError as e:
        sys.exit(str(e))
    if writer is None:
        print(
            "writer disabled: no ANTHROPIC_API_KEY or CLICKER_WRITER_BASE_URL; type_text, writer-proposed URLs and the final answer need one"
        )
    else:
        print(f"writer: {provider(writer)}")

    cfg = RunConfig(
        goal=args.goal,
        out=args.out,
        act=args.act,
        steps=args.steps,
        min_confidence=decider.profile.min_confidence if args.min_confidence is None else args.min_confidence,
        delay=args.delay,
        handoffs=args.handoffs,
        image=args.image,
        app=args.app,
        url=args.url,
    )

    def ctx_factory(decider, history):
        return Context(
            goal=args.goal,
            browser=config.browser(),
            email=config.email(),
            decider=decider,
            writer=writer,
            history=history,
            ask=ask_user if sys.stdin.isatty() else None,
            name_icons=args.name_icons,
        )

    try:
        with ocr.reading_with(args.ocr):
            state = run(cfg, ctx_factory, decider, events.printer)
    except ocr.Unavailable as e:
        sys.exit(str(e))
    if state.outcome.startswith("aborted"):
        sys.exit(130)


def inspect(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(
        prog="clicker-inspect",
        description="Count down, capture the screen, and show exactly what the clicker would send to the decision model.",
    )
    parser.add_argument("goal", nargs="?", default="(no goal given)")
    parser.add_argument("--countdown", type=int, default=3)
    parser.add_argument("--no-open", action="store_true", help="write files without opening them")
    parser.add_argument("--out", type=Path, default=Path("inspections") / time.strftime("%Y%m%d-%H%M%S"))
    parser.add_argument(
        "--ocr",
        choices=ocr.CHOICES,
        default="native",
        help="native: the platform's own OCR (macOS Vision, Windows OCR); rapidocr: RapidOCR, on any OS (uv sync --extra rapidocr)",
    )
    args = parser.parse_args(argv)
    config.load_dotenv(DOTENV)
    args.out.mkdir(parents=True, exist_ok=True)

    for n in range(args.countdown, 0, -1):
        print(f"{n}...", end=" ", flush=True)
        time.sleep(1)
    print("capture")

    browser = config.browser()
    timing: dict[str, float] = {}
    try:
        with ocr.reading_with(args.ocr):
            screen = capture(browser=browser, timing=timing)
            items = perceive(screen, config.MAX_OPTIONS, args.goal, timing)
    except ocr.Unavailable as e:
        sys.exit(str(e))
    annotated = args.out / "annotated.png"
    text = args.out / "state.txt"
    screen.image.save(args.out / "raw.png")
    annotate(screen, items, chosen="", out=annotated)
    request = ask(args.goal, screen, items, [], browser, config.email()).request()
    text.write_text(render_payload(request, screen, items), encoding="utf-8")

    print(
        f"app={screen.app!r} url={screen.url!r} items={len(items)} ax={ax_count(items)} "
        f"offscreen={len(screen.offscreen)} field={screen.field.role if screen.field else None}"
    )
    print(format_timing(timing))
    print(f"  {annotated}\n  {text}")
    if not args.no_open:
        desktop.open_path(annotated)
        desktop.open_path(text, as_text=True)
