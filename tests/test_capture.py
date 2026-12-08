"""What one capture asks the desktop and records: the browser's address only while the browser is
in front, with the reads overlapping where the desktop allows it."""

from __future__ import annotations

import threading
import time
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace

import pytest
from PIL import Image

from typesafe_computer_use import macos, perception, session
from typesafe_computer_use.models import Screen
from typesafe_computer_use.perception import ax_nodes, capture
from typesafe_computer_use.platform_adapter import using


def desktop(front: str, asked: list[str], parallel: bool = False) -> SimpleNamespace:
    def browser_url(browser: str) -> str:
        asked.append(browser)
        return "https://example.com/cart"

    return SimpleNamespace(
        reads_in_parallel=lambda: parallel,
        screenshot=lambda: Image.new("RGB", (100, 80)),
        display_scale=lambda image: 1.0,
        frontmost_app_and_pid=lambda: (front, 7),
        frontmost_window_bounds=lambda pid: (0.0, 0.0, 100.0, 80.0),
        focused_field=lambda: None,
        security_prompt=lambda: None,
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


class InFlight:
    def __init__(self) -> None:
        self.now = self.most = 0
        self.lock = threading.Lock()

    def slow(self, value):
        def read(*args):
            with self.lock:
                self.now += 1
                self.most = max(self.most, self.now)
            time.sleep(0.05)
            with self.lock:
                self.now -= 1
            return value

        return read


@pytest.mark.parametrize(("parallel", "most"), [(True, 6), (False, 1)])
def test_the_reads_overlap_where_the_desktop_allows_it_and_keep_their_results(parallel, most):
    flight = InFlight()
    fake = desktop("Google Chrome", [], parallel)
    for name, value in [
        ("frontmost_window_bounds", (1.0, 2.0, 3.0, 4.0)),
        ("focused_field", None),
        ("browser_url", "https://example.com/"),
        ("menu_items", ["File > Close"]),
        ("app_windows", ["Downloads"]),
        ("installed_apps", [("Finder", True)]),
    ]:
        setattr(fake, name, flight.slow(value))
    timing: dict[str, float] = {}
    with using(fake):
        screen = capture(browser="Google Chrome", timing=timing)
    assert flight.most == most
    assert (screen.window, screen.url, screen.menu, screen.windows, screen.apps) == (
        (1.0, 2.0, 3.0, 4.0),
        "https://example.com/",
        ["File > Close"],
        ["Downloads"],
        [("Finder", True)],
    )
    assert {"window", "field", "url", "menu", "windows", "apps"} <= timing.keys()


@pytest.mark.parametrize(("parallel", "most"), [(True, 2), (False, 1)])
def test_the_front_app_is_looked_up_while_the_screen_is_taken(parallel, most):
    flight = InFlight()
    fake = desktop("Finder", [], parallel)
    fake.screenshot = flight.slow(Image.new("RGB", (100, 80)))
    fake.frontmost_app_and_pid = flight.slow(("Finder", 7))
    timing: dict[str, float] = {}
    with using(fake):
        screen = capture(browser="Google Chrome", timing=timing)
    assert flight.most == most
    assert (screen.app, screen.pid) == ("Finder", 7) and {"screenshot", "app"} <= timing.keys()


@pytest.mark.parametrize("parallel", [True, False])
def test_a_read_that_fails_fails_the_capture(parallel):
    fake = desktop("Finder", [], parallel)
    fake.menu_items = lambda pid: (_ for _ in ()).throw(RuntimeError("stopped"))
    with using(fake), pytest.raises(RuntimeError, match="stopped"):
        capture(browser="Google Chrome")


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
    assert made[0].suffix == ".tiff" and not made[0].parent.exists()


def test_two_runs_in_one_second_get_folders_of_their_own(tmp_path, monkeypatch):
    monkeypatch.setattr(session.time, "strftime", lambda fmt: "20261208-101500")
    first = session.new_folder(tmp_path)
    first.mkdir()
    assert first.name == "20261208-101500"
    assert session.new_folder(tmp_path).name == "20261208-101500-2"


@pytest.mark.parametrize(("parallel", "most"), [(True, 2), (False, 1)])
def test_the_text_is_read_while_the_app_is_walked_where_the_desktop_allows_it(monkeypatch, parallel, most):
    flight = InFlight()
    monkeypatch.setattr(perception, "ocr", flight.slow([]))
    fake = SimpleNamespace(reads_in_parallel=lambda: parallel, actionable_elements=flight.slow(([], [], False)))
    timing: dict[str, float] = {}
    with using(fake):
        perception.perceive(Screen(Image.new("RGB", (40, 30)), 1.0, "TextEdit", None, None, pid=7), 50, "goal", timing)
    assert flight.most == most
    assert {"ocr", "ax"} <= timing.keys()


def test_a_security_prompt_on_screen_is_on_the_capture(tmp_path):
    fake = desktop("Finder", [])
    fake.security_prompt = lambda: "a Gatekeeper prompt"
    with using(fake):
        assert capture(browser="Google Chrome").prompt == "a Gatekeeper prompt"
        saved = tmp_path / "step.png"
        Image.new("RGB", (100, 80)).save(saved)
        assert capture(saved, app="Finder", url="", browser="Google Chrome").prompt is None
