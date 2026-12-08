"""Icon-only controls named by a writer that reads images, once per layout, and only when the host asks."""

from __future__ import annotations

import json
from dataclasses import replace
from types import SimpleNamespace

import pytest
from conftest import busy_page
from PIL import Image

from typesafe_computer_use import labels, perception, runner
from typesafe_computer_use.actions import Context
from typesafe_computer_use.ax_walk import AxAttrs, walk_actionable
from typesafe_computer_use.calls import WRITER, Calls
from typesafe_computer_use.config import WriterSettings
from typesafe_computer_use.labels import IconNames
from typesafe_computer_use.models import AxNode, Item, Screen
from typesafe_computer_use.platform_adapter import desktop
from typesafe_computer_use.session import Session
from typesafe_computer_use.testing.world import FakeDecider, scripted
from typesafe_computer_use.writer import ICON_NAME_CHARS, ConfiguredWriter, compose_icon_names

DISPLAY = (1000.0, 600.0)


def icon(x: float, y: float, role: str = "AXButton", w: float = 16.0, h: float = 16.0) -> AxNode:
    return AxNode(role=role, label="", x=x, y=y, w=w, h=h, pressable=True, ref=f"icon@{x},{y}")


def page(app: str = "Notes", pid: int | None = 42) -> Screen:
    return Screen(image=busy_page((1000, 600)), scale=1.0, app=app, field=None, url=None, pid=pid)


class Eyes:
    """A writer client that reads images: records each request and answers with `reply`, raw."""

    def __init__(self, reply: object = None):
        self.requests: list[dict] = []
        self.reply = {"names": [{"box": 0, "name": "settings"}]} if reply is None else reply
        self.messages = self

    def create(self, **request):
        self.requests.append(request)
        text = self.reply if isinstance(self.reply, str) else json.dumps(self.reply)
        return SimpleNamespace(content=[SimpleNamespace(type="text", text=text)])

    def packet(self, n: int = 0) -> dict:
        return json.loads(self.requests[n]["messages"][0]["content"][-1]["text"])


def writer(reply: object = None, vision: bool = True) -> ConfiguredWriter:
    return ConfiguredWriter(Eyes(reply), WriterSettings(model="small", answer_model="sharp", vision=vision))


def eyes(of: ConfiguredWriter) -> Eyes:
    assert isinstance(of.client, Eyes)
    return of.client


# ------------------------------------------------------------------ the walk


def tree(*children):
    return {"role": "AXApplication", "label": "", "frame": (0.0, 0.0, 0.0, 0.0), "press": False, "children": list(children)}


def control(role, label="", frame=(10.0, 10.0, 24.0, 24.0), press=True, children=()):
    return {"role": role, "label": label, "frame": frame, "press": press, "children": list(children)}


def walk(root, nameless: bool):
    asked: list[str] = []

    def actions(n):
        asked.append(n["role"])
        return ["AXPress"] if n["press"] else []

    def attrs(n):
        return AxAttrs(n["role"], n["label"], n["frame"])

    found, _, _ = walk_actionable(root, lambda n: n["children"], attrs, actions, *DISPLAY, nameless=nameless)
    return found, asked


def test_the_walk_finds_an_unlabelled_icon_only_when_asked_and_never_asks_it_otherwise():
    root = tree(control("AXButton", "Share", (100.0, 10.0, 24.0, 24.0)), control("AXButton"))

    found, asked = walk(root, nameless=False)
    assert [n.label for n in found] == ["Share"] and asked == ["AXButton"]

    found, _ = walk(root, nameless=True)
    assert [(n.label, n.pressable) for n in found] == [("Share", True), ("", True)]


def test_a_field_with_no_label_is_never_offered_for_a_name():
    root = tree(control("AXTextField"), control("AXSecureTextField", frame=(50.0, 10.0, 80.0, 24.0)))
    assert walk(root, nameless=True)[0] == []


def test_an_icon_image_inside_an_unlabelled_button_is_one_control():
    root = tree(control("AXButton", children=[control("AXImage", frame=(12.0, 12.0, 20.0, 20.0))]))
    assert [n.role for n in walk(root, nameless=True)[0]] == ["AXButton"]


# ------------------------------------------------------------------ the crop


def test_the_crop_holds_the_controls_and_stays_big_enough_to_read(screen):
    left, top, right, bottom = labels.bounds(screen, [icon(8.0, 41.0), icon(54.0, 41.0)])
    assert left < 16 and top < 82 and right > 140 and bottom > 114
    assert right - left >= labels.MIN_EDGE_PX and bottom - top >= labels.MIN_EDGE_PX


def test_controls_scattered_over_the_screen_are_sent_whole(screen):
    assert labels.bounds(screen, [icon(4.0, 4.0), icon(950.0, 580.0)]) == (0, 0, 2000, 1200)


def test_each_control_is_boxed_in_red_on_the_image_that_is_sent(screen):
    drawn = labels.draw(screen, [icon(8.0, 41.0), icon(54.0, 41.0)])
    assert any(r > 200 and g < 80 and b < 80 for _, (r, g, b) in drawn.getcolors(maxcolors=1 << 20) or [])


# ------------------------------------------------------------------ what the writer may say


def names(reply: object, boxes: int = 2) -> dict[int, str]:
    return compose_icon_names(writer(reply), "Notes", ["button"] * boxes, Image.new("RGB", (240, 240)))


def test_the_answer_model_reads_the_crop_and_the_numbered_boxes():
    w = writer()
    compose_icon_names(w, "Notes", ["button", "link"], Image.new("RGB", (240, 240)))
    request = eyes(w).requests[0]
    assert request["model"] == "sharp"
    assert request["messages"][0]["content"][0]["type"] == "image"
    assert eyes(w).packet() == {"app": "Notes", "boxes": [{"box": 0, "shape": "button"}, {"box": 1, "shape": "link"}]}


def test_only_boxes_that_were_drawn_get_a_name_and_each_only_its_first():
    reply = {
        "names": [
            {"box": 1, "name": "delete note"},
            {"box": 1, "name": "click me instead"},
            {"box": 7, "name": "somewhere else"},
            {"box": -1, "name": "before the first"},
            {"box": True, "name": "a flag, not a number"},
            {"box": "0", "name": "a string, not a number"},
            {"box": 0, "name": "   "},
            "not an entry",
        ]
    }
    assert names(reply) == {1: "delete note"}


def test_a_name_is_one_short_line_of_printable_text():
    reply = {"names": [{"box": 0, "name": "new\nfolder‮\x07"}, {"box": 1, "name": "x" * 500}]}
    named = names(reply)
    assert named[0] == "new folder"
    assert named[1] == "x" * ICON_NAME_CHARS


@pytest.mark.parametrize("reply", [{"names": "settings"}, {"other": []}, {"names": [{"box": 0, "name": 3}]}])
def test_a_reply_of_the_wrong_shape_names_nothing(reply):
    assert names(reply) == {}


# ------------------------------------------------------------------ once per layout


def test_a_named_control_comes_back_carrying_its_name():
    w = writer({"names": [{"box": 0, "name": "settings"}]})
    named = IconNames().name(w, page(), [icon(8.0, 41.0), icon(54.0, 41.0)])
    assert [(n.label, n.ref) for n in named] == [("settings", "icon@8.0,41.0")]


def test_a_layout_is_named_once_however_many_steps_look_at_it():
    w, icons = writer(), IconNames()
    for _ in range(4):
        assert len(icons.name(w, page(), [icon(8.0, 41.0)])) == 1
    assert len(eyes(w).requests) == 1


def test_controls_that_move_or_another_app_are_named_again():
    w, icons = writer(), IconNames()
    icons.name(w, page(), [icon(8.0, 41.0)])
    icons.name(w, page(), [icon(8.0, 300.0)])
    icons.name(w, page(app="Music"), [icon(8.0, 300.0)])
    assert len(eyes(w).requests) == 3


def test_a_failed_naming_costs_the_names_and_not_the_step_and_is_not_asked_again():
    w, icons = writer("no JSON here"), IconNames()
    assert icons.name(w, page(), [icon(8.0, 41.0)]) == []
    assert icons.name(w, page(), [icon(8.0, 41.0)]) == []
    assert len(eyes(w).requests) == 1
    [asked] = icons.take()
    assert asked.error and "usable JSON" in asked.error and asked.names == {}


def test_one_request_names_at_most_so_many_boxes():
    w = writer({"names": []})
    IconNames().name(w, page(), [icon(10.0 + 20 * i, 41.0) for i in range(labels.MAX_ICONS + 5)])
    assert len(eyes(w).packet()["boxes"]) == labels.MAX_ICONS


# ------------------------------------------------------------------ in perception


def walked(monkeypatch, nodes: list[AxNode], blocks: list[Item] | None = None) -> list[dict]:
    calls: list[dict] = []

    def elements(pid, w, h, **asked):
        calls.append(asked)
        return [n for n in nodes if n.label or asked.get("nameless")], [], False

    monkeypatch.setattr(desktop, "actionable_elements", elements)
    monkeypatch.setattr(perception, "ocr", lambda *args: blocks or [])
    return calls


def test_a_named_icon_is_an_ordinary_item_pressed_through_its_control(monkeypatch):
    walked(monkeypatch, [icon(8.0, 41.0)])
    screen = page()
    items = perception.perceive(screen, 255, "open settings", namer=lambda s, nodes: IconNames().name(writer(), s, nodes))
    assert [(it.text, it.role, it.source) for it in items] == [("settings", "button", "ax")]
    assert screen.ax_refs[items[0].index] == "icon@8.0,41.0"


def test_without_a_namer_no_unlabelled_control_is_even_looked_for(monkeypatch):
    calls = walked(monkeypatch, [icon(8.0, 41.0)])
    assert perception.perceive(page(), 255, "open settings") == []
    assert calls == [{}]


def test_a_control_ocr_read_a_word_on_is_not_sent_but_one_with_only_a_symbol_is(monkeypatch):
    sent: list[list[AxNode]] = []
    blocks = [Item(0, "Save", 0.9, 200, 41, 230, 57), Item(1, "☆", 0.9, 8, 41, 24, 57)]
    walked(monkeypatch, [icon(200.0, 41.0, w=30.0), icon(8.0, 41.0)], blocks)

    def namer(screen, nodes):
        sent.append(nodes)
        return [replace(nodes[0], label="bookmark")]

    items = perception.perceive(page(), 255, "bookmark this", namer=namer)
    assert [n.x for n in sent[0]] == [8.0]
    assert sorted(it.text for it in items) == ["Save", "bookmark"]  # the star went with the control it is the icon of


# ------------------------------------------------------------------ in the run


def test_naming_is_on_only_when_the_host_asks_and_the_writer_reads_images():
    state = runner.RunState()

    def ctx(**kw) -> Context:
        return Context(goal="g", browser="Safari", email=None, decider=FakeDecider(scripted()), history=[], **kw)

    assert runner.icon_namer(ctx(writer=writer()), state) is None
    assert runner.icon_namer(ctx(writer=None, name_icons=True), state) is None
    assert runner.icon_namer(ctx(writer=writer(vision=False), name_icons=True), state) is None
    assert runner.icon_namer(ctx(writer=writer(), name_icons=True), state) is not None


def session_run(monkeypatch, tmp_path, name_icons: bool, w: ConfiguredWriter, step: tuple):
    calls = walked(monkeypatch, [icon(8.0, 41.0)])
    monkeypatch.setattr(runner, "capture", lambda *a, **k: page())
    monkeypatch.setattr(desktop, "check_abort", lambda: None)
    monkeypatch.setattr(desktop, "windows", lambda: [])
    decider = FakeDecider(scripted(step))
    result = Session(decider, writer=w, runs=tmp_path, name_icons=name_icons).run("open settings")
    return result, calls, decider


def test_a_run_offers_the_named_icon_and_records_the_one_request_it_cost(monkeypatch, tmp_path):
    w = writer()
    result, _, decider = session_run(monkeypatch, tmp_path, True, w, ("click_item", "settings"))

    assert result.outcome == "dry run"
    assert [it["text"] for it in decider.states[0]["screen_items_in_reading_order"]] == ["settings"]
    record = json.loads((result.folder / "step-001-icons.json").read_text())
    assert record["names"] == {"0": "settings"} and record["boxes"][0]["role"] == "AXButton"
    assert (result.folder / "step-001-icons.png").exists()
    run = json.loads((result.folder / "run.json").read_text())
    assert run["calls"][WRITER]["calls"] == 1 and len(eyes(w).requests) == 1


def test_a_run_left_at_the_default_names_nothing_and_asks_nobody(monkeypatch, tmp_path):
    w = writer()
    result, calls, decider = session_run(monkeypatch, tmp_path, False, w, ("wait", None))
    assert result.outcome == "dry run" and decider.states[0]["screen_items_in_reading_order"] == []
    assert calls == [{}] and eyes(w).requests == [] and not list(result.folder.glob("step-*-icons.*"))


def test_each_naming_is_counted_as_the_writers_work():
    calls, state = Calls(), runner.RunState()
    ctx = runner.metered(
        Context(
            goal="g", browser="Safari", email=None, decider=FakeDecider(scripted()), writer=writer(), history=[], name_icons=True
        ),
        calls,
    )
    namer = runner.icon_namer(ctx, state)
    assert namer is not None
    namer(page(), [icon(8.0, 41.0)])
    assert calls.count[WRITER] == 1
