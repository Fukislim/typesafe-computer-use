"""The public surface: every export resolves, and a host drives a run through `Session` alone,
hearing about it through events and never through stdout."""

from __future__ import annotations

from pathlib import Path

import typesafe_computer_use as clicker
from typesafe_computer_use.testing.world import FakeDecider, FakeWriter, Page, World, scripted


def test_every_export_resolves():
    missing = [name for name in clicker.__all__ if getattr(clicker, name, None) is None]
    assert not missing
    assert clicker.act is clicker.__getattr__("act")


def test_a_session_runs_a_goal_and_reports_through_events_only(monkeypatch, tmp_path, capsys):
    world = World(
        [
            Page("home", ["Acme", "Pricing", "Docs"], "https://acme.example/", on={"click:Pricing": "pricing"}),
            Page("pricing", ["Pricing", "Pro: 12 euro a month"], "https://acme.example/pricing"),
        ]
    )
    world.install(monkeypatch)
    heard: list[clicker.Event] = []
    session = clicker.Session(
        FakeDecider(scripted(("click_item", "Pricing"), ("done", None))),
        writer=FakeWriter(),
        on_event=heard.append,
        policy=clicker.Policy.allowing(apps=["Google Chrome"], domains=["acme.example"]),
        runs=tmp_path,
    )

    result = session.run("open the pricing page", act=True)

    assert (result.outcome, result.actions, result.achieved) == ("done", ["clicked 'Pricing'"], True)
    assert result.folder.parent == tmp_path and (result.folder / "run.json").exists()
    assert world.page.name == "pricing"
    kinds = [type(e).__name__ for e in heard if not isinstance(e, clicker.Message)]
    assert kinds == ["Decided", "Acted", "Decided", "Stopped"]
    assert heard[-1] == clicker.Stopped("done", 1, result.answer, True)
    assert capsys.readouterr().out == ""


def test_without_act_nothing_on_the_machine_is_touched(monkeypatch, tmp_path):
    world = World(
        [
            Page("home", ["Acme", "Pricing"], "https://acme.example/", on={"click:Pricing": "pricing"}),
            Page("pricing", ["Pricing"]),
        ]
    )
    world.install(monkeypatch)
    result = clicker.Session(FakeDecider(scripted(("click_item", "Pricing"))), runs=tmp_path).run("open pricing")
    assert (result.outcome, result.actions, world.log) == ("dry run", [], [])


def test_the_export_list_names_every_export_and_shadows_no_submodule():
    assert clicker.__all__ == sorted(clicker.EXPORTS)
    package = Path(clicker.__file__).parent
    submodules = {p.stem for p in package.glob("*.py")} | {p.name for p in package.iterdir() if (p / "__init__.py").exists()}
    assert not submodules & set(clicker.EXPORTS)
