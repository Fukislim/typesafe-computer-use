"""Exercise the real input adapter with OS calls replaced; no synthetic input reaches the host."""

from types import SimpleNamespace

import pytest

from typesafe_computer_use import actions, macos
from typesafe_computer_use.models import Abort


@pytest.fixture
def input_events(monkeypatch):
    events = []
    quartz = SimpleNamespace(
        kCGEventMouseMoved="move",
        kCGEventLeftMouseDown="down",
        kCGEventLeftMouseUp="up",
        kCGEventRightMouseDown="right down",
        kCGEventRightMouseUp="right up",
        kCGMouseButtonLeft=0,
        kCGMouseButtonRight=1,
        kCGMouseEventClickState="click state",
        CGEventCreateMouseEvent=lambda _, kind, point, button: [kind, point],
        CGEventSetIntegerValueField=lambda event, field, value: event.append((field, value)),
        CGEventCreateKeyboardEvent=lambda _, code, down: {"down": down},
        CGEventKeyboardSetUnicodeString=lambda event, length, text: event.update(text=text),
        kCGEventFlagMaskCommand="command",
        kCGEventFlagMaskShift="shift",
        CGEventSetFlags=lambda event, flags: event.update(flags=flags),
        kCGScrollEventUnitLine="line",
        CGEventCreateScrollWheelEvent=lambda _, unit, count, lines: ("scroll", lines),
    )
    monkeypatch.setattr(macos, "Quartz", quartz)
    monkeypatch.setattr(macos, "_post", events.append)
    return events


def test_corner_abort_prevents_the_click_from_moving_the_pointer(input_events, monkeypatch):
    monkeypatch.setattr(macos, "mouse_location", lambda: (0, 0))
    with pytest.raises(Abort):
        macos.click_at((200, 200))
    assert input_events == []


def test_typing_checks_abort_between_characters_and_releases_the_key(input_events, monkeypatch):
    monkeypatch.setattr(macos, "mouse_location", lambda: (0, 0) if input_events else (500, 500))
    with pytest.raises(Abort):
        macos.type_text("abc")
    assert input_events == [{"down": True, "text": "a", "flags": 0}, {"down": False, "text": "a", "flags": 0}]


def test_click_releases_the_button_when_interrupted_after_mouse_down(input_events, monkeypatch):
    def post(event):
        input_events.append(event)
        if event[0] == "down":
            raise KeyboardInterrupt

    monkeypatch.setattr(macos, "_post", post)
    with pytest.raises(KeyboardInterrupt):
        macos.click_at((200, 200))
    assert [event[0] for event in input_events] == ["move", "down", "up"]


def test_a_double_click_carries_the_click_count_on_its_second_press(input_events):
    macos.click_at((200, 200), clicks=2)
    assert input_events == [
        ["move", (200, 200)],
        ["down", (200, 200)],
        ["up", (200, 200)],
        ["down", (200, 200), ("click state", 2)],
        ["up", (200, 200), ("click state", 2)],
    ]


def test_a_right_click_presses_the_right_button(input_events):
    macos.click_at((200, 200), right=True)
    assert [event[0] for event in input_events] == ["move", "right down", "right up"]


def test_the_corner_abort_is_checked_before_the_second_press_of_a_double_click(input_events, monkeypatch):
    monkeypatch.setattr(macos, "mouse_location", lambda: (0, 0) if len(input_events) >= 3 else (500, 500))
    with pytest.raises(Abort):
        macos.click_at((200, 200), clicks=2)
    assert [event[0] for event in input_events] == ["move", "down", "up"]


def test_a_plain_key_goes_back_up_when_interrupted_after_key_down(input_events, monkeypatch):
    def post(event):
        input_events.append(dict(event))
        if event["down"]:
            raise KeyboardInterrupt

    monkeypatch.setattr(macos, "_post", post)
    with pytest.raises(KeyboardInterrupt):
        macos.press("a")
    assert input_events == [{"down": True, "flags": 0}, {"down": False, "flags": 0}]


def test_a_command_shortcut_sends_the_command_key_down_before_and_up_after_the_key(input_events):
    """Command's own key carries no flag of its own, so without a key-down for it the system keeps
    Command held after the press and every later key and click arrives as a Command one too."""
    macos.press("a", command=True)
    assert [(event["down"], event.get("flags")) for event in input_events] == [
        (True, "command"),  # Command key down
        (True, "command"),  # "a" down, with the Command flag set
        (False, "command"),  # "a" up
        (False, 0),  # Command key up, releasing it
    ]


def test_shift_and_command_are_each_held_around_the_key_and_let_go_in_reverse(input_events, monkeypatch):
    monkeypatch.setattr(macos.Quartz, "kCGEventFlagMaskCommand", 1 << 20)
    monkeypatch.setattr(macos.Quartz, "kCGEventFlagMaskShift", 1 << 17)
    macos.press("z", command=True, shift=True)
    both = (1 << 20) | (1 << 17)
    assert [(event["down"], event.get("flags")) for event in input_events] == [
        (True, 1 << 20),
        (True, 1 << 17),
        (True, both),
        (False, both),
        (False, 0),
        (False, 0),
    ]


def test_the_command_key_goes_back_up_even_when_posting_it_is_interrupted(input_events, monkeypatch):
    def post(event):
        input_events.append(dict(event))
        if event["down"]:
            raise KeyboardInterrupt

    monkeypatch.setattr(macos, "_post", post)
    with pytest.raises(KeyboardInterrupt):
        macos.press("a", command=True)
    # The interrupt lands on the Command key-down itself, so "a" is never reached, but the
    # Command key-up in the `finally` still goes out and Command is not left held.
    assert input_events == [{"down": True, "flags": "command"}, {"down": False, "flags": 0}]


def test_corner_abort_stops_a_scroll_before_the_pointer_is_parked(input_events, monkeypatch):
    monkeypatch.setattr(macos, "frontmost_window_center", lambda: (300.0, 300.0))
    monkeypatch.setattr(macos, "mouse_location", lambda: (0, 0))
    with pytest.raises(Abort):
        macos.scroll(-10)
    assert input_events == []


@pytest.mark.parametrize(
    "action", [lambda: macos.open_url("Google Chrome", "https://example.com"), lambda: macos.activate("Finder")]
)
def test_corner_abort_stops_an_app_switch_before_any_applescript(action, monkeypatch):
    monkeypatch.setattr(macos, "mouse_location", lambda: (0, 0))
    with pytest.raises(Abort):
        action()


def test_pending_abort_after_a_decision_prevents_dispatch(screen, monkeypatch):
    monkeypatch.setattr(macos, "mouse_location", lambda: (0, 0))
    monkeypatch.setattr(macos, "press", lambda *a: pytest.fail("must not submit after abort"))
    with pytest.raises(Abort):
        actions.perform(SimpleNamespace(chosen="press_enter"), screen, [], None)


@pytest.mark.parametrize(
    "action", [lambda: macos.ax_press(object()), lambda: macos.ax_focus(object()), lambda: macos.ax_set_value(object(), "text")]
)
def test_accessibility_helpers_do_not_swallow_abort(action, monkeypatch):
    monkeypatch.setattr(macos, "mouse_location", lambda: (0, 0))
    with pytest.raises(Abort):
        action()


def test_a_url_reaches_the_browser_as_an_argument_never_inside_a_script(monkeypatch):
    launched = []
    monkeypatch.setattr(macos, "_launch", lambda *args: launched.append(args) or True)
    monkeypatch.setattr(macos, "activate", lambda app: True)
    hostile = 'https://example.com/"&quit&"'
    assert macos.open_url("Google Chrome", hostile)
    assert launched == [("Google Chrome", hostile)]


@pytest.mark.parametrize("act", [lambda: macos.type_text("1a"), lambda: macos.press("return")])
def test_keys_go_out_with_no_modifier_but_their_own_so_a_held_option_cannot_reach_a_hotkey(input_events, act):
    """A key event posted without flags takes on the modifiers held on the keyboard: a user holding
    Option, such as to stop a run, would turn a typed "1" into AeroSpace's Option-1."""
    act()
    assert input_events and all(event.get("flags") == 0 for event in input_events)
