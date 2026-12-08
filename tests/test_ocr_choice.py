"""`--ocr` on `clicker` and `clicker-inspect`: the platform's own OCR, or RapidOCR on any OS."""

from __future__ import annotations

import pytest

from typesafe_computer_use import cli, ocr
from typesafe_computer_use.platform_adapter import current, desktop


def fake_reader(image):
    return [("portable", 1.0, (0.0, 0.0, 1.0, 1.0))]


def test_native_leaves_the_platform_reader_in_place():
    before = current()
    with ocr.reading_with("native"):
        assert current() is before


def test_rapidocr_reads_with_the_portable_reader_and_does_everything_else_as_before(monkeypatch):
    monkeypatch.setattr(ocr, "portable", lambda: fake_reader)
    before = current()
    with ocr.reading_with("rapidocr"):
        assert desktop.recognize_text is fake_reader
        assert desktop.focused_field == before.focused_field
    assert current() is before


def test_an_unknown_choice_is_refused():
    with pytest.raises(ValueError, match="unknown OCR 'tesseract'; choose native or rapidocr"), ocr.reading_with("tesseract"):
        pass


def test_clicker_exits_with_the_install_hint_when_rapidocr_cannot_load(monkeypatch):
    monkeypatch.setenv("TYPESAFE_API_KEY", "test")

    def missing():
        raise ocr.Unavailable("the rapidocr backend cannot load (no module); install it with: uv sync --extra rapidocr")

    monkeypatch.setattr(ocr, "portable", missing)
    monkeypatch.setattr(cli, "run", lambda *a, **k: pytest.fail("no run without its OCR"))
    with pytest.raises(SystemExit, match="uv sync --extra rapidocr"):
        cli.main(["a goal", "--ocr", "rapidocr"])


def test_clicker_runs_with_the_chosen_reader(monkeypatch):
    monkeypatch.setenv("TYPESAFE_API_KEY", "test")
    monkeypatch.setattr(ocr, "portable", lambda: fake_reader)
    monkeypatch.setattr(cli, "writer_from_env", lambda: None)
    seen = []
    monkeypatch.setattr(
        cli,
        "run",
        lambda cfg, factory, decider, on_event: seen.append(desktop.recognize_text) or type("S", (), {"outcome": "done"}),
    )
    cli.main(["a goal", "--ocr", "rapidocr"])
    assert seen == [fake_reader]
