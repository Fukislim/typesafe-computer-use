"""Which OCR reads the screen: the platform's own, or RapidOCR, which runs on any OS.

`native` is the adapter's own reader: Vision on macOS, Windows OCR on Windows. `rapidocr` is
RapidOCR on ONNX Runtime, from the `rapidocr` extra: the reader an OSWorld run on Linux uses, and
one that gives the same text on every machine. `clicker --ocr` and `clicker-inspect --ocr` choose.
"""

from __future__ import annotations

from collections.abc import Callable, Generator
from contextlib import contextmanager
from typing import cast

from PIL import Image

from .platform_adapter import Desktop, OcrLine, current, using

Recognize = Callable[[Image.Image], list[OcrLine]]  # the shape of `Desktop.recognize_text`
CHOICES = ("native", "rapidocr")


class Unavailable(RuntimeError):
    """A known reader that cannot run on this machine."""


def portable() -> Recognize:
    """RapidOCR's reader. It needs the `rapidocr` extra."""
    try:
        from . import ocr_rapid
    except ImportError as error:
        raise Unavailable(
            f"the rapidocr backend cannot load ({error}); install it with: uv sync --extra rapidocr"
            " (or pip install 'typesafe-computer-use[rapidocr]')"
        ) from error
    return ocr_rapid.recognize_text


class ReadingWith:
    """`adapter` in every respect but one: the screen is read with `recognize`."""

    def __init__(self, adapter: Desktop, recognize: Recognize) -> None:
        self._adapter = adapter
        self.recognize_text = recognize

    def __getattr__(self, name: str):
        return getattr(self._adapter, name)


@contextmanager
def reading_with(choice: str) -> Generator[None]:
    """Read the screen with `choice` until the block ends. Raises `Unavailable` before the block
    starts when the reader cannot load here."""
    if choice not in CHOICES:
        raise ValueError(f"unknown OCR {choice!r}; choose {' or '.join(CHOICES)}")
    if choice == "native":
        yield
        return
    with using(cast(Desktop, ReadingWith(current(), portable()))):
        yield
