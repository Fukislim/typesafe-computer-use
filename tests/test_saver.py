"""Step images are written behind the run, in order, and a failed one is reported when the run ends."""

from __future__ import annotations

import threading
from pathlib import Path

from PIL import Image

from typesafe_computer_use import runner
from typesafe_computer_use.report import Saver
from typesafe_computer_use.testing.world import Page, World, drive, scripted


def test_a_save_returns_before_the_image_is_written_and_close_waits_for_it(tmp_path):
    release = threading.Event()
    written: list[str] = []

    def slow(name: str) -> None:
        release.wait(2)
        written.append(name)

    saver = Saver()
    saver.save(slow, "first")
    saver.save(slow, "second")
    assert written == []
    release.set()
    assert saver.close() == []
    assert written == ["first", "second"]


def test_close_hands_back_what_failed_and_the_rest_is_still_written(tmp_path):
    saver = Saver()
    saver.save(Image.new("RGB", (4, 3)).save, tmp_path / "missing" / "step-001-raw.png")
    saver.save(Image.new("RGB", (4, 3)).save, tmp_path / "step-002-raw.png")
    errors = saver.close()
    assert [type(e) for e in errors] == [FileNotFoundError]
    assert Path(tmp_path / "step-002-raw.png").exists()


def test_a_run_writes_its_step_images_before_it_returns_and_logs_one_it_could_not(monkeypatch, tmp_path):
    world = World([Page(name="confirmation", items=["Checkout complete"], url="https://example.com/done")])
    state = drive(world, scripted(("done", None)), monkeypatch=monkeypatch, tmp_path=tmp_path)
    run = tmp_path / "run"
    assert state.outcome == "done"
    assert (run / "step-001-raw.png").exists() and (run / "step-001.png").exists()

    def broken(*args) -> None:
        raise OSError("disk full")

    monkeypatch.setattr(runner, "annotate", broken)
    drive(world, scripted(("done", None)), monkeypatch=monkeypatch, tmp_path=tmp_path / "again")
    assert "a step image was not saved: disk full" in (tmp_path / "again" / "run" / "run.log").read_text()
