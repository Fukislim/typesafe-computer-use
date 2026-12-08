"""The macOS reads behind the new actions, off the real machine: the menu bar, an app's other
windows, the installed and running apps, and bringing an app forward by its name."""

from types import SimpleNamespace

import pytest

from typesafe_computer_use import macos
from typesafe_computer_use.models import MenuItem

SEP = " ▸ "


def element(title=None, role="AXMenuItem", children=(), enabled=True, char=None, modifiers=0, main=False):
    return {
        "AXTitle": title,
        "AXRole": role,
        "children": list(children),
        "AXEnabled": enabled,
        "AXMenuItemCmdChar": char,
        "AXMenuItemCmdModifiers": modifiers,
        "AXMain": main,
    }


def menu(*items):
    return element(role="AXMenu", children=items)


def fake_tree(monkeypatch, app: dict) -> None:
    monkeypatch.setattr(
        macos,
        "AS",
        SimpleNamespace(
            AXUIElementCreateApplication=lambda pid: app,
            AXUIElementSetMessagingTimeout=lambda element, timeout: None,
            kAXMenuBarAttribute="AXMenuBar",
            kAXTitleAttribute="AXTitle",
            kAXRoleAttribute="AXRole",
        ),
    )
    monkeypatch.setattr(macos, "_ax_attr", lambda node, name: node.get(name))
    monkeypatch.setattr(macos, "_ax_children", lambda node: node["children"] if node else [])


@pytest.mark.parametrize(
    ("char", "modifiers", "chord"),
    [
        ("Z", 0, ("z", True, False)),
        ("Z", macos.MENU_SHIFT, ("z", True, True)),
        ("K", macos.MENU_OPTION, None),
        ("K", macos.MENU_CONTROL | macos.MENU_SHIFT, None),
        ("a", macos.MENU_NO_COMMAND, ("a", False, False)),
        ("", 0, None),
        (None, 0, None),
    ],
)
def test_a_menu_shortcut_reads_as_its_chord_when_command_and_shift_make_it(char, modifiers, chord):
    assert macos.menu_chord(char, modifiers) == chord


def test_the_menu_bar_reads_as_enabled_command_paths_one_submenu_deep(monkeypatch):
    recent = element("Open Recent", children=[menu(element("notes.txt"), element("Deeper", children=[menu(element("x"))]))])
    file = element(
        "File",
        role="AXMenuBarItem",
        children=[menu(element("New", char="N"), element("Print…", enabled=False), element(""), recent)],
    )
    edit = element("Edit", role="AXMenuBarItem", children=[menu(element("Redo", char="Z", modifiers=macos.MENU_SHIFT))])
    fake_tree(monkeypatch, {"AXMenuBar": element(role="AXMenuBar", children=[file, edit])})

    found = macos.menu_items(42)

    assert found == [
        MenuItem(f"File{SEP}New", ("n", True, False)),
        MenuItem(f"File{SEP}Open Recent{SEP}notes.txt"),
        MenuItem(f"Edit{SEP}Redo", ("z", True, True)),
    ]
    assert found[0].ref is file["children"][0]["children"][0]


def test_a_long_menu_gives_its_first_few_dozen_and_the_bar_stops_at_the_limit(monkeypatch):
    history = element("History", role="AXMenuBarItem", children=[menu(*(element(f"Page {n}") for n in range(300)))])
    bar = element(role="AXMenuBar", children=[history] * 5)
    fake_tree(monkeypatch, {"AXMenuBar": bar})
    found = macos.menu_items(42)
    assert len(found) == macos.MENU_LIMIT
    assert found[macos.MENU_PER_TOP - 1].path == f"History{SEP}Page {macos.MENU_PER_TOP - 1}"
    assert found[macos.MENU_PER_TOP].path == f"History{SEP}Page 0"


def test_the_apple_menu_and_services_are_skipped_before_the_limit_is_counted(monkeypatch):
    apple = element("Apple", role="AXMenuBarItem", children=[menu(*(element(f"Recent {n}") for n in range(60)))])
    services = element("Services", children=[menu(*(element(f"Service {n}") for n in range(60)))])
    finder = element("Finder", role="AXMenuBarItem", children=[menu(services, element("Hide Finder"))])
    help_menu = element("Help", role="AXMenuBarItem", children=[menu(element("Mac User Guide"))])
    fake_tree(monkeypatch, {"AXMenuBar": element(role="AXMenuBar", children=[apple, finder, help_menu])})
    assert [item.path for item in macos.menu_items(42)] == [f"Finder{SEP}Hide Finder", f"Help{SEP}Mac User Guide"]


def test_an_app_without_a_menu_bar_has_no_commands(monkeypatch):
    fake_tree(monkeypatch, {"AXMenuBar": None})
    assert macos.menu_items(42) == []


def test_the_other_windows_are_the_titled_ones_that_are_not_main(monkeypatch):
    windows = [element("Report.txt", main=True), element("Draft.txt"), element(""), element(None), element(" Notes ")]
    fake_tree(monkeypatch, {"AXWindows": windows})
    found = macos.app_windows(42)
    assert [w.title for w in found] == ["Draft.txt", "Notes"]
    assert found[0].ref is windows[1]


def test_apps_are_the_bundles_one_level_down_plus_what_runs_elsewhere(tmp_path, monkeypatch):
    (tmp_path / "Applications" / "Notes.app").mkdir(parents=True)
    (tmp_path / "Applications" / "Utilities" / "Terminal.app").mkdir(parents=True)
    (tmp_path / "Applications" / "readme.txt").write_text("")
    (tmp_path / "Other" / "zoom.app").mkdir(parents=True)
    folders = (str(tmp_path / "Applications"), str(tmp_path / "Applications" / "Utilities"), str(tmp_path / "Missing"))
    monkeypatch.setattr(macos, "APP_DIRECTORIES", folders)
    monkeypatch.setattr(macos, "_running_apps", lambda: {"Finder", "Terminal"})

    assert macos.installed_apps() == [("Finder", True), ("Terminal", True), ("Notes", False)]
    assert macos.listed_apps(["zoom", "Calendar", "Mail"], {"Mail"}) == [("Mail", True), ("Calendar", False), ("zoom", False)]


def test_an_app_comes_forward_by_its_name_even_when_its_process_is_named_otherwise(monkeypatch):
    launched = []
    monkeypatch.setattr(macos, "_launch", lambda app: launched.append(app) or True)
    monkeypatch.setattr(macos, "frontmost_app", lambda: "Code")
    assert macos.activate("Visual Studio Code") is True
    assert launched == ["Visual Studio Code"]


def test_an_app_that_will_not_launch_is_not_forced_forward(monkeypatch):
    monkeypatch.setattr(macos, "_launch", lambda app: False)
    monkeypatch.setattr(macos, "osascript", lambda script: pytest.fail("no script for an app that is not there"))
    assert macos.activate("Nope") is False


def test_an_app_name_never_breaks_out_of_its_applescript_string():
    assert macos.applescript_string('Evil" to do shell script "x\\') == '"Evil\\" to do shell script \\"x\\\\"'
