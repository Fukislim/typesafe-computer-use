"""clicker-mcp: dry run by default, acting only when the server and the call both allow it, every
call under the policy, and a stop that ends the run in progress."""

from __future__ import annotations

import asyncio

import pytest

from typesafe_computer_use import Policy, Session, mcp_server
from typesafe_computer_use.mcp_server import Clicker
from typesafe_computer_use.testing.world import FakeDecider, FakeWriter, Page, World, scripted

pytest.importorskip("mcp.server.mcpserver")

SHOP = [
    Page("home", ["Shop", "Pricing"], "https://shop.example/", on={"click:Pricing": "pricing"}),
    Page("pricing", ["Pricing", "Pro: 12 euro"], "https://shop.example/pricing"),
]
ALLOWED = Policy.allowing(apps=["Google Chrome"], domains=["shop.example"])


@pytest.fixture
def world(monkeypatch) -> World:
    world = World(SHOP)
    world.install(monkeypatch)
    monkeypatch.setattr(mcp_server, "capture", lambda **k: world.capture())
    monkeypatch.setattr(mcp_server, "perceive", lambda screen, *a: world.perceive(screen))
    return world


def clicker(policy_fn, tmp_path, *, may_act=True, policy=ALLOWED) -> Clicker:
    return Clicker(Session(FakeDecider(policy_fn), writer=FakeWriter(), policy=policy, runs=tmp_path), may_act=may_act)


def test_a_dry_run_touches_nothing(world, tmp_path):
    reply = clicker(scripted(("click_item", "Pricing")), tmp_path).run_task("open pricing")
    assert (reply["outcome"], reply["actions"], world.log) == ("dry run", [], [])
    assert any("click_item" in line for line in reply["log"])


def test_acting_needs_the_server_to_allow_it(world, tmp_path):
    refused = clicker(scripted(("click_item", "Pricing")), tmp_path, may_act=False).run_task("open pricing", act=True)
    assert refused == {"outcome": "refused: this server was started without --allow-act"} and world.log == []
    done = clicker(scripted(("click_item", "Pricing"), ("done", None)), tmp_path).run_task("open pricing", act=True)
    assert (done["outcome"], done["actions"], done["achieved"]) == ("done", ["clicked 'Pricing'"], True)


def test_stop_ends_the_run_in_progress_and_a_second_run_waits_its_turn(world, tmp_path):
    seen: list = []

    def wander(state, questions):
        seen.append(server.run_task("another goal"))
        seen.append(server.stop())
        return ("wait", None)

    server = clicker(wander, tmp_path)
    reply = server.run_task("wait around", act=True)
    assert reply["outcome"] == "aborted (stopped by the host)"
    assert seen == [{"outcome": "refused: a run is already in progress; call stop first"}, "stopping before the next step"]
    assert server.stop() == "no run in progress"


def test_inspect_screen_reads_only_what_the_policy_allows(world, tmp_path):
    allowed = clicker(scripted(), tmp_path).inspect_screen()
    assert (allowed["app"], allowed["url"]) == ("Google Chrome", "https://shop.example/")
    assert {"Shop", "Pricing"} <= set(allowed["items"])
    refused = clicker(scripted(), tmp_path, policy=Policy()).inspect_screen()
    assert refused == {"refused": "the app 'Google Chrome' and the site 'shop.example' are outside the policy"}


def test_the_server_offers_the_three_tools(tmp_path):
    server = mcp_server.build(clicker(scripted(), tmp_path))
    tools = {tool.name: tool for tool in asyncio.run(server.list_tools())}
    assert set(tools) == {"run_task", "inspect_screen", "stop"}
    assert set(tools["run_task"].input_schema["properties"]) == {"goal", "act", "steps"}


def test_the_command_line_names_the_policy_and_starts_on_stdio(monkeypatch, tmp_path):
    started: list = []
    monkeypatch.setattr(mcp_server.config, "load_dotenv", lambda path: None)
    monkeypatch.setattr(mcp_server.deciders, "from_env", lambda: FakeDecider(scripted()))
    monkeypatch.setattr(mcp_server, "writer_from_env", lambda: None)
    monkeypatch.setattr(
        mcp_server, "build", lambda c: started.append(c) or type("S", (), {"run": lambda self, t: started.append(t)})()
    )
    mcp_server.main(
        ["--allow-app", "Safari", "--allow-domain", "www.example.com", "--refuse", "type_text", "--runs", str(tmp_path)]
    )
    server, transport = started
    assert transport == "stdio" and not server.may_act
    policy = server.session.policy
    assert (policy.apps, policy.domains, policy.refused) == ({"Safari"}, {"example.com"}, {"type_text"})
    assert (policy.max_steps, policy.max_seconds) == (30, 300.0)


def test_inspecting_waits_for_no_run_so_it_never_moves_a_run_off_its_display(world, tmp_path, monkeypatch):
    server = clicker(scripted(("done", None)), tmp_path)
    monkeypatch.setattr(mcp_server, "capture", lambda **k: pytest.fail("read the screen during a run"))
    with server._running:
        assert server.inspect_screen() == {"refused": "a run is in progress; inspect after it ends"}
