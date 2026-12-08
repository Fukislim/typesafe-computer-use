"""`clicker-listen`: hold a key, say a goal, let go, and a run drives the screen under the policy the
command was started with. The answer is spoken. Pressing the key during a run stops it. macOS only.
"""

from __future__ import annotations

import argparse
import sys
import threading
from collections.abc import Callable
from pathlib import Path

from . import config, deciders
from .cli import add_policy_arguments, policy_from
from .platform_adapter import desktop
from .session import Result, Session
from .writer import writer_from_env

DEFAULT_HOTKEY = "right_option"
DEFAULT_STEPS = 20


class Listener:
    """Idle until the key goes down, recording while it is held, then running the goal; the key
    pressed during a run stops it. `hear` returns what was said while `released` was not set."""

    def __init__(
        self,
        session: Session,
        hear: Callable[[threading.Event], str],
        say: Callable[[str], None],
        *,
        steps: int = DEFAULT_STEPS,
        log: Callable[[str], None] = print,
    ):
        self.session, self.hear, self.say, self.steps, self.log = session, hear, say, steps, log
        self.released = threading.Event()
        self.stopping = threading.Event()
        self.worker: threading.Thread | None = None
        self._lock = threading.Lock()
        self._state = "idle"

    def press(self) -> None:
        with self._lock:
            state = self._state
            if state == "idle":
                self._state = "recording"
                self.released.clear()
                self.stopping.clear()
                self.worker = threading.Thread(target=self._turn, name="clicker-listen", daemon=True)
                self.worker.start()
        if state == "running":
            self.log("stopping the run")
            self.stopping.set()

    def release(self) -> None:
        self.released.set()

    def _turn(self) -> None:
        try:
            goal = self.hear(self.released).strip()
            self.log(f"heard: {goal!r}")
            if goal:
                self._set("running")
                self.say(spoken(self._run(goal)))
        except Exception as e:
            self.log(f"failed: {e}")
            self.say(str(e))
        finally:
            self._set("idle")

    def _run(self, goal: str) -> Result:
        self.say(f"Working on {goal}")
        result = self.session.run(goal, act=True, steps=self.steps, stop=self.stopping.is_set)
        self.log(f"{result.outcome}; run folder {result.folder}")
        return result

    def _set(self, state: str) -> None:
        with self._lock:
            self._state = state


def spoken(result: Result) -> str:
    if result.answer:
        return result.answer
    return "Stopped" if result.outcome.startswith("aborted") else f"Finished: {result.outcome}"


def parse(argv: list[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(prog="clicker-listen", description="Say a goal; a run carries it out.")
    add_policy_arguments(parser, max_steps=DEFAULT_STEPS, max_seconds=300.0)
    parser.add_argument("--hotkey", default=DEFAULT_HOTKEY, choices=("right_option", "left_option"))
    parser.add_argument("--runs", type=Path, default=Path("runs"), help="where run folders go")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> None:
    args = parse(argv)
    if sys.platform != "darwin":
        sys.exit("clicker-listen runs on macOS only")
    try:
        from . import voice_macos
    except ImportError:
        sys.exit("clicker-listen needs the voice extra: uv sync --extra voice")
    if not desktop.accessibility_trusted():
        sys.exit("this terminal lacks Accessibility permission; grant it in System Settings > Privacy & Security")
    config.load_dotenv(Path.cwd() / ".env")
    try:
        decider = deciders.from_env()
        voice_macos.ensure_permissions()
    except (deciders.ConfigError, voice_macos.SpeechError) as e:
        sys.exit(str(e))
    session = Session(
        decider,
        writer=writer_from_env(),
        browser=config.browser(),
        email=config.email(),
        policy=policy_from(args),
        runs=args.runs,
    )
    listener = Listener(session, voice_macos.listen_utterance, voice_macos.speak, steps=args.max_steps)

    def press() -> None:
        voice_macos.beep()
        listener.press()

    print(f"hold {args.hotkey} and speak; let go to start; press it during a run to stop. Ctrl-C quits.")
    try:
        voice_macos.run_hotkey_tap(args.hotkey, press, listener.release)
    except (ValueError, RuntimeError) as e:
        sys.exit(str(e))
    except KeyboardInterrupt:
        pass
