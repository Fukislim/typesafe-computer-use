"""The escape hatch every local desktop shares: the pointer in the top-left corner stops a run."""

from __future__ import annotations

import time
from collections.abc import Callable

from .config import ABORT_CORNER_PX
from .models import Abort

HINT = "Ctrl-C, or slam the mouse into the top-left corner"
POLL_SECONDS = 0.1


def check(location: tuple[float, float]) -> None:
    x, y = location
    if x <= ABORT_CORNER_PX and y <= ABORT_CORNER_PX:
        raise Abort("mouse in top-left corner")


def sleep_watching(seconds: float, check_abort: Callable[[], None]) -> None:
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        check_abort()
        time.sleep(POLL_SECONDS)
