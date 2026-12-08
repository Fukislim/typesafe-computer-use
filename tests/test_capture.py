"""What one capture asks the desktop: the browser's address only while the browser is in front."""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace

import pytest
from PIL import Image

from typesafe_computer_use import macos, session
from typesafe_computer_use.perception import ax_nodes, capture
from typesafe_computer_use.platform_adapter import using


def desktop(front: str, asked: list[str]) -> SimpleNamespace:
    def browser_url(browser: str) -> str:
        asked.append(browser)
        return "https://example.com/cart"

    return SimpleNamespace(
        screenshot=lambda: Image.new("RGB", (100, 80)),
        display_scale=lambda image: 1.0,
        frontmost_app_and_pid=lambda: (front, 7),
        frontmost_window_bounds=lambda pid: (0.0, 0.0, 100.0, 80.0),
        focused_field=lambda: None,
        browser_url=browser_url,
        menu_items=lambda pid: [],
        app_windows=lambda pid: [],
        installed_apps=lambda: [],
    )


@pytest.mark.parametrize(("front", "url"), [("Google Chrome", "https://example.com/cart"), ("Finder", None)])
def test_the_address_is_read_only_while_the_browser_is_in_front(front, url):
    asked: list[str] = []
    with using(desktop(front, asked)):
        screen = capture(browser="Google Chrome")
    assert screen.url == url
    assert asked == (["Google Chrome"] if url else [])


@pytest.mark.parametrize(
    ("walk", "flag"),
    [(lambda *a, **k: ([], [], True), "ax_capped"), (lambda *a, **k: (_ for _ in ()).throw(RuntimeError("AX")), "ax_failed")],
)
def test_a_walk_that_is_cut_short_or_fails_is_recorded_on_the_step(screen, walk, flag):
    timing: dict[str, float] = {}
    with using(SimpleNamespace(actionable_elements=walk)):
        assert ax_nodes(replace(screen, pid=7), 50, timing=timing) == ([], [], [])
    assert timing == {flag: 1.0}


def test_a_screenshot_leaves_no_file_behind(monkeypatch, tmp_path):
    made: list[Path] = []

    def screencapture(command, **kwargs):
        made.append(Path(command[-1]))
        Image.new("RGB", (4, 3)).save(command[-1])

    monkeypatch.setattr(macos.subprocess, "run", screencapture)
    assert macos._capture(1).size == (4, 3)
    assert not made[0].parent.exists()


def test_two_runs_in_one_second_get_folders_of_their_own(tmp_path, monkeypatch):
    monkeypatch.setattr(session.time, "strftime", lambda fmt: "20261208-101500")
    first = session.new_folder(tmp_path)
    first.mkdir()
    assert first.name == "20261208-101500"
    assert session.new_folder(tmp_path).name == "20261208-101500-2"
