from dataclasses import replace
from types import SimpleNamespace

from typesafe_computer_use import decide as decide_module
from typesafe_computer_use.config import SITES
from typesafe_computer_use.decide import (
    Decision,
    apps_offered,
    base_state,
    decide,
    item_criteria,
    key_criteria,
    kind_criteria,
    menu_offered,
    offscreen_criteria,
    row_mates,
    site_criteria,
)
from typesafe_computer_use.decider import ChoiceAnswer, Reply
from typesafe_computer_use.models import AxNode, Field, Guidance, MenuItem, WindowRef, same_app
from typesafe_computer_use.testing.world import Page, World, drive, scripted


def answer(choice, confidence, probabilities=None):
    return ChoiceAnswer(choice=choice, confidence=confidence, probabilities=probabilities or {choice: confidence})


def test_decision_click_uses_item_and_min_confidence():
    d = Decision(kind=answer("click_item", 0.9), item=answer("12", 0.6), site=answer("none", 1.0))
    assert d.clicking and d.chosen == "12" and d.confidence == 0.6 and not d.stops


def test_a_click_kind_without_its_target_has_no_confidence():
    d = Decision(kind=answer("double_click_item", 0.9), item=None, site=answer("none", 1.0))
    assert not d.clicking and d.confidence == 0.0


def test_a_click_the_model_names_no_item_for_stops_the_run(monkeypatch, tmp_path):
    """GPT-6 Luna Decision may refuse the item question while choosing a click."""

    class NoItem:
        def __init__(self, inner):
            self.inner, self.profile = inner, inner.profile

        def system_one(self, **request):
            reply = self.inner.system_one(**request)
            return replace(reply, answers={k: v for k, v in reply.answers.items() if k != "item"})

    world = World([Page(name="home", items=["Shows", "About"])])
    state = drive(world, scripted(("double_click_item", "Shows")), monkeypatch=monkeypatch, tmp_path=tmp_path, decider=NoItem)
    assert state.outcome == "low confidence"


def test_decision_fixed_action_ignores_item():
    d = Decision(kind=answer("use_browser", 0.8), item=answer("3", 0.1), site=answer("github", 0.9))
    assert not d.clicking and d.chosen == "use_browser" and d.confidence == 0.8


def test_decision_use_browser_ignores_a_split_site_answer():
    d = Decision(kind=answer("use_browser", 0.88), item=None, site=answer("other", 0.45))
    assert d.chosen == "use_browser" and d.confidence == 0.88


def test_decision_stops_on_done_or_none():
    assert Decision(kind=answer("done", 0.9), item=None, site=answer("none", 1)).stops
    assert Decision(kind=answer("none", 0.9), item=None, site=answer("none", 1)).stops


def test_decision_press_offscreen_uses_the_offscreen_answer_and_min_confidence():
    d = Decision(kind=answer("press_offscreen", 0.9), item=answer("3", 0.9), site=answer("none", 1.0), offscreen=answer("7", 0.5))
    assert d.pressing_offscreen and not d.clicking and d.chosen == "offscreen:7" and d.confidence == 0.5


def test_decision_ignores_an_offscreen_answer_for_any_other_kind():
    d = Decision(kind=answer("click_item", 0.9), item=answer("3", 0.8), site=answer("none", 1.0), offscreen=answer("7", 0.1))
    assert not d.pressing_offscreen and d.chosen == "3" and d.confidence == 0.8


def test_kind_criteria_offers_press_offscreen_only_when_there_are_offscreen_controls():
    assert "press_offscreen" not in kind_criteria("Google Chrome", None)
    assert "press_offscreen" in kind_criteria("Google Chrome", None, offscreen=True)


def test_offscreen_criteria_and_state_name_the_role_and_say_it_is_not_visible(screen, make_item):
    nodes = [
        AxNode(role="AXLink", label="Register Now", x=0.0, y=-4200.0, w=120.0, h=32.0, pressable=True),
        AxNode(role="AXRow", label="Note 900", x=0.0, y=42718.0, w=280.0, h=68.0, pressable=True),
    ]
    assert offscreen_criteria(nodes) == {
        "0": "link 'Register Now' (not visible)",
        "1": "cell 'Note 900' (not visible)",
    }
    live = replace(screen, offscreen=nodes)
    state = base_state("buy the thing", live, [make_item(0, "Buy")], [])
    assert state["offscreen_controls"] == [
        {"k": 0, "role": "link", "label": "Register Now"},
        {"k": 1, "role": "cell", "label": "Note 900"},
    ]
    assert "offscreen_controls" not in base_state("buy the thing", screen, [make_item(0, "Buy")], [])


def test_kind_criteria_offers_one_browser_action():
    crit = kind_criteria("Google Chrome", None)
    assert "use_browser" in crit
    assert "switch_to_browser" not in crit and "open_site" not in crit
    assert "Google Chrome" in crit["use_browser"] and "address bar" in crit["use_browser"]


def test_site_criteria_covers_the_catalog_a_site_outside_it_and_no_site():
    crit = site_criteria()
    assert crit["github"] == SITES["github"]
    assert "not one of the sites named in this list" in crit["other"]
    assert "already open" in crit["none"]


def test_kind_criteria_offers_email_only_when_set():
    assert "type_email" not in kind_criteria("Google Chrome", None)
    assert "type_email" in kind_criteria("Google Chrome", "user@example.com")
    assert "click_item" in kind_criteria("Google Chrome", None)


def test_kind_criteria_drops_go_back_when_a_labelled_back_button_is_on_screen(make_item):
    """In System Settings 'click_item (Go Back)' and 'go_back' were the same move, and the split
    read as doubt, so go_back is dropped while a real Back button is on screen."""
    back = replace(make_item(0, "Back"), role="button", source="ax")
    assert "go_back" not in kind_criteria("Google Chrome", None, items=[back])


def test_kind_criteria_drops_go_back_for_a_go_back_labelled_button(make_item):
    button = replace(make_item(0, "Go Back"), role="button", source="ax")
    assert "go_back" not in kind_criteria("Google Chrome", None, items=[button])


def test_kind_criteria_keeps_go_back_without_a_real_back_button(make_item):
    assert "go_back" in kind_criteria("Google Chrome", None)
    assert "go_back" in kind_criteria("Google Chrome", None, items=[])
    back_read_by_ocr = make_item(0, "Back")
    assert "go_back" in kind_criteria("Google Chrome", None, items=[back_read_by_ocr])
    other_button = replace(make_item(0, "Save"), role="button", source="ax")
    assert "go_back" in kind_criteria("Google Chrome", None, items=[other_button])


def test_item_criteria_and_state_carry_region_and_dates(screen, make_item):
    items = [make_item(0, "Sale ends Oct 1, 2099", y1=100, y2=130), make_item(1, "Buy", y1=140, y2=170)]
    crit = item_criteria(screen, items)
    assert crit["0"].startswith("'Sale ends Oct 1, 2099' (top-left; dated 2099-10-01")
    assert "near a line dated 2099-10-01" in crit["1"]
    state = base_state("buy the thing", screen, items, ["opened https://example.com/"])
    assert state["goal"] == "buy the thing"
    assert state["previous_actions"] == ["opened https://example.com/"]
    assert state["screen_items_in_reading_order"][1]["when"].startswith("near a line dated")
    assert "today" in state["now"]


def test_date_hints_count_from_the_same_today_as_the_state(screen, make_item, monkeypatch):
    frozen = {"local_time": "2026-06-08 10:00 Monday", "timezone": "CEST", "today": "2026-06-08"}
    monkeypatch.setattr(decide_module, "now_context", lambda: frozen)
    items = [make_item(0, "Order placed 3 May", y1=100, y2=130)]
    state = base_state("find the order", screen, items, [])
    assert state["now"] == frozen
    assert state["screen_items_in_reading_order"][0]["when"] == "dated 2026-05-03 (36 days ago)"
    assert item_criteria(screen, items)["0"].endswith("dated 2026-05-03 (36 days ago))")


def test_a_duplicated_label_names_its_row_and_a_unique_one_does_not(screen, make_item):
    items = [
        make_item(0, "Bruno Mars", x1=100, x2=300),
        make_item(1, "Sep 25", x1=320, x2=400),
        make_item(2, "Buy", x1=420, x2=480),
        make_item(3, "Coldplay", x1=100, x2=300, y1=200, y2=230),
        make_item(4, "Oct 2", x1=320, x2=400, y1=200, y2=230),
        make_item(5, "Buy", x1=420, x2=480, y1=200, y2=230),
        make_item(6, "Terms", y1=300, y2=330),
    ]
    assert row_mates(items) == {2: ["Bruno Mars", "Sep 25"], 5: ["Coldplay", "Oct 2"]}
    wide = [make_item(i, f"Col {i}", x1=100 + 60 * i, x2=150 + 60 * i) for i in range(5)] + [
        make_item(5, "Buy", x1=420, x2=480),
        make_item(6, "Buy", x1=420, x2=480, y1=200, y2=230),
    ]
    short_for_a_criterion, whole_row_for_a_history_line = row_mates(wide)[5], row_mates(wide, limit=None)[5]
    assert short_for_a_criterion == ["Col 0", "Col 1", "Col 2"]
    assert whole_row_for_a_history_line == [f"Col {i}" for i in range(5)]
    crit = item_criteria(screen, items)
    assert crit["5"].endswith("; in the row of 'Coldplay', 'Oct 2')")
    assert "row" not in crit["3"] and "row" not in crit["6"]
    state = base_state("buy a ticket to Coldplay", screen, items, [])
    rows = state["screen_items_in_reading_order"]
    assert rows[5]["beside"] == ["Coldplay", "Oct 2"] and "beside" not in rows[3]


def test_a_control_parked_far_off_the_display_still_gets_a_region(screen, make_item):
    above = make_item(0, "note row", x1=100, y1=-98_000, x2=400, y2=-97_970)
    below = make_item(1, "scrolled link", x1=3_000, y1=5_000, x2=3_400, y2=5_030)

    assert screen.region(above) == "top-left"
    assert screen.region(below) == "bottom-right"


def test_guidance_reaches_the_state_only_when_there_is_some_right_after_the_goal(screen, make_item):
    items = [make_item(0, "Buy")]
    guided = Guidance().heard("13 or 15 inch?", "15").focused("Click '15 inch'")

    assert not {"current_focus", "user_said"} & set(base_state("buy the thing", screen, items, [], None, Guidance()))
    state = base_state("buy the thing", screen, items, [], None, guided)
    assert state["current_focus"] == "Click '15 inch'"
    assert state["user_said"] == [{"asked": "13 or 15 inch?", "replied": "15"}]
    assert list(state)[:3] == ["goal", "current_focus", "user_said"]


def test_the_item_question_steers_around_what_was_tried_here_as_the_kind_question_does(screen, make_item):
    """Run bb5e4c0d clicked 'Microsoft Bing' three times: each click led back to the same screen, but
    only the kind question was told to steer around what was tried, so the item question chose Bing
    every time."""
    asked = []

    def system_one(state, questions):
        asked.append(questions)
        return SimpleNamespace(answers={"kind": answer("click_item", 0.9), "item": answer("1", 0.9), "site": answer("none", 1.0)})

    items = [make_item(0, "Microsoft Bing"), make_item(1, "Set as default", y1=200, y2=230)]
    tried = ["clicked 'Microsoft Bing'"]
    decide(SimpleNamespace(system_one=system_one), "make Bing the default", screen, items, [], "Google Chrome", None, tried)

    (questions,) = asked
    for key in ("kind", "item"):
        assert "already tried on this screen" in questions[key].instructions
        assert "led straight back here" in questions[key].instructions


def test_switch_app_is_offered_only_with_windows_to_switch_to(screen):
    asked = []

    def system_one(state, questions):
        asked.append((state, questions))
        return SimpleNamespace(answers={"kind": answer("none", 0.9), "site": answer("none", 1.0)})

    client = SimpleNamespace(system_one=system_one)
    decide(client, "compute 6 times 7", screen, [], [], "Google Chrome", None)
    windows = [("window:7", "the 'Calculator' window (ApplicationFrameHost.exe)"), ("launch:Notepad", "start Notepad")]
    decide(client, "compute 6 times 7", screen, [], [], "Google Chrome", None, windows=windows)

    (bare_state, bare), (state, offered) = asked
    assert "switch_app" not in bare["kind"].criteria and "app" not in bare
    assert "other_windows_and_apps" not in bare_state
    assert "switch_app" in offered["kind"].criteria
    assert offered["app"].criteria == dict(windows)
    assert state["other_windows_and_apps"] == [d for _, d in windows]


def test_decision_switch_app_takes_the_lower_of_kind_and_app():
    d = Decision(kind=answer("switch_app", 0.9), item=None, site=answer("none", 1.0), app=answer("window:7", 0.6))
    assert d.switching and d.chosen == "switch_app" and d.confidence == 0.6 and not d.stops


def text_field(label="Notes", subrole="") -> Field:
    return Field(role="AXTextField", label=label, placeholder="", value="", x=0, y=0, w=100, h=20, subrole=subrole)


def test_the_stop_kinds_come_first_and_a_click_is_one_kind(make_item):
    offered = list(kind_criteria("Google Chrome", None, items=[make_item(0, "a")]))
    assert offered[:2] == ["done", "none"]
    assert "click_item" in offered and not {"double_click_item", "right_click_item"} & set(offered)


def test_the_click_question_turns_a_click_into_a_double_or_right_click(make_item, screen):
    class Says:
        profile = None

        def __init__(self, click: str) -> None:
            self.click = click

        def system_one(self, *, state, questions, model=None):
            assert questions["click"].criteria.keys() == {"single", "double", "right"}
            return Reply(
                answers={
                    "kind": ChoiceAnswer("click_item", {"click_item": 0.9}, 0.9),
                    "site": ChoiceAnswer("none", {"none": 1.0}, 1.0),
                    "item": ChoiceAnswer("0", {"0": 0.8}, 0.8),
                    "click": ChoiceAnswer(self.click, {self.click: 0.7}, 0.7),
                }
            )

    for click, kind in (("single", "click_item"), ("double", "double_click_item"), ("right", "right_click_item")):
        d = decide(Says(click), "open the report", screen, [make_item(0, "Report.pdf")], [], "Google Chrome", None)
        assert d.kind.choice == kind and d.clicking and d.chosen == "0"


def test_a_target_kind_is_offered_only_when_its_question_has_options():
    bare = kind_criteria("Google Chrome", None)
    assert not {"press_key", "press_menu", "focus_window", "open_app"} & set(bare)
    offered = kind_criteria("Google Chrome", None, targets=["key", "menu", "window", "app_to_open"])
    assert {"press_key", "press_menu", "focus_window", "open_app"} <= set(offered)


def test_paste_and_backspace_follow_the_focused_field():
    assert {"paste", "save", "undo"} <= set(key_criteria(None)) and "backspace" not in key_criteria(None)
    assert {"paste", "backspace"} <= set(key_criteria(text_field()))
    for secret in (
        text_field(subrole="AXSecureTextField"),
        text_field(label="Password"),
        replace(text_field(), placeholder="PIN"),
    ):
        assert not {"paste", "backspace"} & set(key_criteria(secret))


def test_the_key_catalog_repeats_no_fixed_action():
    assert not {"back", "go_back", "page_up", "page_down", "enter", "escape"} & set(key_criteria(text_field()))


def test_the_menu_withholds_the_apple_menu_destructive_and_credential_commands_and_keyed_chords(screen):
    menu = [
        MenuItem("Apple \u25b8 Shut Down\u2026"),
        MenuItem("Finder \u25b8 Empty Trash\u2026"),
        MenuItem("Edit \u25b8 AutoFill \u25b8 Passwords\u2026"),
        MenuItem("Edit \u25b8 Undo", ("z", True, False)),
        MenuItem("Edit \u25b8 Redo", ("z", True, True)),
        MenuItem("History \u25b8 Back", ("[", True, False)),
        MenuItem("Edit \u25b8 Paste and Match Style", ("v", True, True)),
        MenuItem("Format \u25b8 Make Plain Text", ("t", True, True)),
    ]
    live = replace(screen, menu=menu)
    assert [item.path for _, item in menu_offered(live)] == [
        "Edit \u25b8 Paste and Match Style",
        "Format \u25b8 Make Plain Text",
    ]
    secret = replace(live, field=text_field(label="Password"))
    assert [i for i, _ in menu_offered(secret)] == [7]


def test_the_menu_withholds_services_and_what_a_british_mac_calls_its_bin(screen):
    menu = [
        MenuItem("Finder \u25b8 Empty Bin\u2026"),
        MenuItem("Finder \u25b8 Empty Bin"),
        MenuItem("File \u25b8 Move to Bin"),
        MenuItem("Finder \u25b8 Services \u25b8 Activity Monitor"),
        MenuItem("Go \u25b8 Select Startup Disk"),
        MenuItem("Edit \u25b8 Erase\u2026"),
        MenuItem("Go \u25b8 Downloads"),
    ]
    assert [item.path for _, item in menu_offered(replace(screen, menu=menu))] == ["Go \u25b8 Downloads"]


def test_open_app_leaves_out_the_browser_and_the_app_in_front(screen):
    apps = [("Google Chrome", True), ("Code", True), ("Visual Studio Code", True), ("Xcode", False), ("Notes", False)]
    live = replace(screen, app="Code", apps=apps)
    assert apps_offered(live, "Chrome") == [("Xcode", False), ("Notes", False)]


def test_an_app_name_matches_its_process_by_whole_last_words():
    assert same_app("Code", "Visual Studio Code") and same_app("Google Chrome", "chrome")
    assert not same_app("Code", "Xcode") and not same_app("", "Notes")


def test_each_target_question_is_asked_only_when_the_screen_has_one(screen, make_item):
    asked = []

    def system_one(state, questions):
        asked.append((state, questions))
        return SimpleNamespace(answers={"kind": answer("none", 0.9), "site": answer("none", 1.0)})

    client = SimpleNamespace(system_one=system_one)
    decide(client, "make it plain text", screen, [], [], "Google Chrome", None)
    live = replace(
        screen,
        app="TextEdit",
        menu=[MenuItem("Format \u25b8 Make Plain Text")],
        windows=[WindowRef("Draft.txt")],
        apps=[("Notes", False), ("TextEdit", True)],
    )
    decide(client, "make it plain text", live, [make_item(0, "Report.pdf")], [], "Google Chrome", None)

    (bare_state, bare), (state, offered) = asked
    assert set(bare) == {"kind", "site", "key"} and "other_windows_of_this_app" not in bare_state
    assert {"press_menu", "focus_window", "open_app", "click_item"} <= set(offered["kind"].criteria)
    assert offered["menu"].criteria == {"0": "Format \u25b8 Make Plain Text"}
    assert offered["window"].criteria == {"0": "the 'Draft.txt' window"}
    assert offered["app_to_open"].criteria == {"Notes": "not running: starts it"}
    assert state["other_windows_of_this_app"] == ["Draft.txt"]


def test_a_key_menu_or_window_gates_on_its_target_and_open_app_does_not():
    for kind, target in (("press_key", "key"), ("press_menu", "menu"), ("focus_window", "window")):
        d = Decision(kind=answer(kind, 0.9), item=None, site=answer("none", 1.0), **{target: answer("0", 0.3)})
        assert d.chosen == kind and d.confidence == 0.3
    opening = Decision(kind=answer("open_app", 0.9), item=None, site=answer("none", 1.0), app_to_open=answer("Notes", 0.05))
    assert opening.confidence == 0.9


def test_a_double_or_right_click_chooses_its_item_and_gates_on_it():
    for kind in ("double_click_item", "right_click_item"):
        d = Decision(kind=answer(kind, 0.9), item=answer("4", 0.5), site=answer("none", 1.0))
        assert d.clicking and d.chosen == "4" and d.confidence == 0.5
