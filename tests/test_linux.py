"""The Linux adapter's rules, off Linux: key chords, wheel notches, which window is an app, the
cursor check before a click, and the AT-SPI tree read into the walk's vocabulary."""

from __future__ import annotations

import importlib
from types import SimpleNamespace

import pytest

from typesafe_computer_use import linux, platform_adapter
from typesafe_computer_use.models import Missed


@pytest.mark.parametrize(
    ("key", "command", "expected"),
    [
        ("return", False, "Return"),
        ("escape", False, "Escape"),
        ("a", True, "ctrl+a"),
        ("[", True, "alt+Left"),
        ("]", True, "alt+Right"),
        ("up", True, "ctrl+Home"),
        ("down", False, "Down"),
        ("=", True, "ctrl+equal"),
    ],
)
def test_keys_become_xdotool_chords(key, command, expected):
    assert linux.chord(key, command) == expected


def test_shift_goes_in_front_of_the_chord():
    assert linux.chord("z", command=True, shift=True) == "shift+ctrl+z"
    assert linux.chord("tab", shift=True) == "shift+Tab"


def test_a_double_click_repeats_and_a_right_click_is_button_three():
    assert linux.click_args() == ["click", "1"]
    assert linux.click_args(2) == ["click", "--repeat", "2", "1"]
    assert linux.click_args(right=True) == ["click", "3"]


def test_switch_app_does_what_open_app_and_focus_window_would_so_they_offer_nothing():
    assert linux.installed_apps() == [] and linux.app_windows(7) == [] and linux.menu_items(7) == []


def test_lines_become_wheel_notches_up_or_down():
    assert linux.wheel_clicks(10) == ("4", 3)
    assert linux.wheel_clicks(-10) == ("5", 3)
    assert linux.wheel_clicks(-1) == ("5", 1)


def test_a_window_is_an_app_by_its_class_never_its_title():
    assert linux.app_matches("Google Chrome", "Google-chrome")
    assert linux.app_matches("gedit", "Gedit")
    assert not linux.app_matches("gedit", "Google-chrome")
    assert linux.display_name("chromium") == "Chromium"
    assert linux.display_name("Gedit") == "Gedit"


def test_the_window_class_is_the_second_wm_class_name():
    assert linux.wm_class('WM_CLASS(STRING) = "google-chrome", "Google-chrome"') == "Google-chrome"
    assert linux.wm_class("WM_CLASS:  not found.") == ""


def test_shell_output_reads_as_a_dict():
    assert linux.shell_values("X=12\nY=40\nSCREEN=0\nWINDOW=88") == {"X": "12", "Y": "40", "SCREEN": "0", "WINDOW": "88"}


def test_a_click_lands_only_where_the_cursor_got_to(monkeypatch):
    calls: list[tuple] = []
    monkeypatch.setattr(linux, "xdotool", lambda *args: calls.append(args) or "")
    monkeypatch.setattr(linux, "mouse_location", lambda: (100.0, 200.0))
    linux.click_at((100.2, 199.8))
    assert calls == [("mousemove", "--sync", "100", "200"), ("click", "1")]
    calls.clear()
    with pytest.raises(Missed):
        linux.click_at((300, 300))
    assert ("click", "1") not in calls


def test_no_window_in_front_is_reported_as_nothing(monkeypatch):
    def gone(*args):
        raise linux.subprocess.CalledProcessError(1, ["xdotool", *args])

    monkeypatch.setattr(linux, "xdotool", gone)
    assert linux.frontmost_app_and_pid() == ("", 0)
    assert linux.frontmost_window_bounds() is None
    assert linux.windows() == []


class Node:
    def __init__(self, role, name="", frame=None, states=(), actions=(), kids=(), text=None, pid=0):
        self.role, self.name, self.frame, self.states = role, name, frame, list(states)
        self.actions, self.kids, self.text, self.pid = list(actions), list(kids), text, pid

    def get_process_id(self):
        return self.pid

    def get_component_iface(self):
        return self if self.frame else None


class FakeApi:
    def __init__(self, apps):
        self._apps = apps
        self.done: list[tuple] = []
        self.atspi = SimpleNamespace(
            Action=SimpleNamespace(do_action=lambda node, i: self.done.append((node.name, i)) or True),
            Component=SimpleNamespace(
                get_extents=lambda node, coords: SimpleNamespace(
                    **dict(zip(("x", "y", "width", "height"), node.frame, strict=True))
                )
            ),
            CoordType=SimpleNamespace(WINDOW="window"),
        )

    def apps(self):
        return self._apps

    def role(self, node):
        return node.role

    def name(self, node):
        return node.name

    def states(self, node):
        return node.states

    def children(self, node):
        return iter(node.kids)

    def extents(self, node):
        return node.frame

    def text(self, node):
        return node.text

    def actions(self, node):
        return node.actions

    def attributes(self, node):
        return {"placeholder-text": "Search"} if node.role == "entry" else {}


def gedit_tree():
    search = Node("entry", "Find", (20, 40, 200, 24), states=["focused", "editable"], text="needle")
    save = Node("button", "Save", (300, 40, 60, 24), actions=["click"])
    tab = Node("page tab", "notes.txt", (20, 80, 120, 24), actions=["switch"])
    label = Node("text", "Line 1, Col 1", (20, 600, 120, 20))
    window = Node("frame", "notes.txt - gedit", (0, 0, 800, 640), states=["active"], kids=[search, save, tab, label])
    return Node("application", "gedit", kids=[window], pid=42)


def test_the_tree_reads_in_the_walks_vocabulary(monkeypatch):
    monkeypatch.setattr(linux, "_atspi", lambda: FakeApi([gedit_tree()]))
    monkeypatch.setattr(linux, "frontmost_window_bounds", lambda pid=None: (100.0, 50.0, 800.0, 640.0))
    visible, offscreen, _ = linux.actionable_elements(42, 1440, 900)
    found = {(n.role, n.label, n.pressable) for n in visible}
    assert next((n.x, n.y) for n in visible if n.label == "Save") == (400.0, 90.0)
    assert {("AXTextField", "Find", False), ("AXButton", "Save", True), ("AXTab", "notes.txt", False)} <= found
    assert offscreen == []
    assert linux.actionable_elements(7, 1440, 900) == ([], [], False)


def test_the_focused_field_and_a_press_go_through_at_spi(monkeypatch):
    api = FakeApi([gedit_tree()])
    monkeypatch.setattr(linux, "_atspi", lambda: api)
    monkeypatch.setattr(linux, "frontmost_app_and_pid", lambda: ("Gedit", 42))
    monkeypatch.setattr(linux, "frontmost_window_bounds", lambda pid=None: (0.0, 0.0, 800.0, 640.0))
    field = linux.focused_field()
    assert field is not None
    assert (field.role, field.label, field.value, field.placeholder, field.x) == ("AXTextField", "Find", "needle", "Search", 20.0)
    save = gedit_tree().kids[0].kids[1]
    assert linux.ax_press(save) and api.done == [("Save", 0)]
    assert not linux.ax_press(gedit_tree().kids[0].kids[3])


def test_without_at_spi_every_element_comes_from_ocr(monkeypatch):
    monkeypatch.setattr(linux, "_atspi", lambda: None)
    assert linux.actionable_elements(42, 1440, 900) == ([], [], False)
    assert linux.focused_field() is None
    assert linux.browser_url("Chromium") is None
    assert not linux.ax_press(object())


def test_linux_with_an_x11_display_picks_the_linux_adapter(monkeypatch):
    real = importlib.import_module

    def without_macos(name, *args):
        if name.endswith(".macos"):
            raise ImportError("no Quartz here")
        return real(name, *args)

    monkeypatch.setattr(platform_adapter.importlib, "import_module", without_macos)
    monkeypatch.setattr(platform_adapter.sys, "platform", "linux")
    monkeypatch.setattr(platform_adapter.shutil, "which", lambda name: f"/usr/bin/{name}")
    monkeypatch.setenv("DISPLAY", ":99")
    assert platform_adapter.pick_host() is linux
    monkeypatch.delenv("DISPLAY")
    assert isinstance(platform_adapter.pick_host(), platform_adapter.NoDesktop)
