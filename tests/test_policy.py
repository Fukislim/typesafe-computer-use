"""The policy: a run touches only the apps and sites the host named, never a refused action, and
stops at its budgets or when the host says stop."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest

import typesafe_computer_use as clicker
from typesafe_computer_use import Policy, actions, macos
from typesafe_computer_use.actions import Context
from typesafe_computer_use.decide import Decision
from typesafe_computer_use.decider import ChoiceAnswer
from typesafe_computer_use.models import Screen
from typesafe_computer_use.platform_adapter import desktop
from typesafe_computer_use.testing.world import FakeDecider, FakeWriter, Page, World, scripted

SHOP = [
    Page("home", ["Shop", "Pricing"], "https://shop.example/", on={"click:Pricing": "pricing"}),
    Page("pricing", ["Pricing", "Pro: 12 euro"], "https://shop.example/pricing"),
]


def session(policy: Policy, tmp_path, *steps) -> clicker.Session:
    return clicker.Session(FakeDecider(scripted(*steps)), writer=FakeWriter(), policy=policy, runs=tmp_path)


@pytest.mark.parametrize(
    ("url", "allowed"),
    [
        ("https://shop.example/a", True),
        ("https://www.shop.example/", True),
        ("https://eu.shop.example/", True),
        ("https://shop.example.evil.test/", False),
        ("https://notshop.example/", False),
        ("www.evil.test/x", False),
    ],
)
def test_a_domain_allows_itself_and_its_subdomains_only(url, allowed):
    assert Policy.allowing(domains=["www.shop.example"]).allows_url(url) is allowed


def test_the_default_policy_only_looks(monkeypatch, tmp_path):
    world = World(SHOP)
    world.install(monkeypatch)
    result = session(Policy(), tmp_path, ("click_item", "Pricing"), ("done", None)).run("open pricing", act=True)
    assert world.log == []
    assert (
        result.actions[0]
        == "click_item refused by the policy: the app 'Google Chrome' and the site 'shop.example' are outside the policy"
    )


def test_named_apps_and_sites_are_acted_on(monkeypatch, tmp_path):
    world = World(SHOP)
    world.install(monkeypatch)
    policy = Policy.allowing(apps=["Google Chrome"], domains=["shop.example"])
    result = session(policy, tmp_path, ("click_item", "Pricing"), ("done", None)).run("open pricing", act=True)
    assert (result.outcome, world.page.name) == ("done", "pricing")


def test_a_refused_kind_stays_refused_even_when_confirmed(monkeypatch, tmp_path):
    world = World(SHOP)
    world.install(monkeypatch)
    policy = Policy.allowing(apps=None, domains=None, refused=["click_item"], confirm=lambda what: True)
    result = session(policy, tmp_path, ("click_item", "Pricing"), ("done", None)).run("open pricing", act=True)
    assert world.log == [] and result.actions[0] == "click_item refused by the policy: click_item is refused"


def test_confirm_is_asked_about_what_lies_outside_and_can_let_it_through(monkeypatch, tmp_path):
    world = World(SHOP)
    world.install(monkeypatch)
    asked: list[str] = []
    policy = Policy.allowing(apps=["Google Chrome"], confirm=lambda what: asked.append(what) or True)
    session(policy, tmp_path, ("click_item", "Pricing"), ("done", None)).run("open pricing", act=True)
    assert world.page.name == "pricing"
    assert asked == ["click_item 'Pricing': the site 'shop.example' is outside the policy"]


def test_steps_seconds_and_the_host_stop_end_the_run(monkeypatch, tmp_path):
    world = World(SHOP)
    world.install(monkeypatch)
    wander = [("wait", None)] * 5
    anything = Policy.anything()
    capped = session(Policy(apps=None, domains=None, max_steps=2), tmp_path / "a", *wander).run("wait", act=True)
    assert capped.outcome == "step limit" and len(capped.actions) == 2
    timed = session(Policy(apps=None, domains=None, max_seconds=0), tmp_path / "b", *wander).run("wait", act=True)
    assert timed.outcome == "aborted (time limit of 0 seconds)"
    stopped = session(anything, tmp_path / "c", *wander).run("wait", act=True, stop=lambda: True)
    assert stopped.outcome == "aborted (stopped by the host)"


def answer(choice: str) -> ChoiceAnswer:
    return ChoiceAnswer(choice, {choice: 1.0}, 1.0)


def test_a_url_the_writer_proposes_outside_the_sites_is_not_opened(monkeypatch):
    monkeypatch.setattr(actions, "compose_url", lambda *a: "https://evil.test/login")
    monkeypatch.setattr(desktop, "open_url", lambda *a: pytest.fail("opened a site outside the policy"))
    ctx = Context("log in", "Google Chrome", None, None, object(), [], policy=Policy.allowing(apps=["Google Chrome"]))
    decision = Decision(answer("use_browser"), None, answer("other"))
    screen = Screen(image=None, scale=1.0, app="Finder", field=None, url=None)
    assert actions.perform(decision, screen, [], ctx) == (
        "use_browser refused by the policy: the site 'evil.test' is outside the policy"
    )


@pytest.mark.parametrize(
    ("text", "refused"),
    [
        ("Pro plan, 12 euro", None),
        ("see https://shop.example/terms", None),
        ("send it to https://evil.test/collect?k=1", "the site 'evil.test' is outside the policy"),
        ("www.evil.test", "the site 'evil.test' is outside the policy"),
    ],
)
def test_the_writers_text_may_not_name_a_site_outside_the_policy(text, refused):
    assert Policy.allowing(domains=["shop.example"]).text_refusal(text) == refused


def test_no_policy_lets_a_run_act_while_a_security_prompt_is_on_screen(monkeypatch, tmp_path):
    prompt = "a password or keychain prompt"
    world = World([Page("home", ["Shop", "Pricing"], "https://shop.example/", prompt=prompt, on={"click:Pricing": "home"})])
    world.install(monkeypatch)
    result = session(Policy.anything(), tmp_path, ("click_item", "Pricing")).run("open pricing", act=True)
    assert world.log == [] and result.actions == []
    assert result.outcome == "security prompt"
    assert f"{prompt} is on screen" in (result.folder / "run.log").read_text()


def test_an_expired_policy_acts_no_more(monkeypatch, tmp_path):
    world = World(SHOP)
    world.install(monkeypatch)
    expired = Policy.allowing(apps=None, domains=None, expires=datetime.now(UTC) - timedelta(minutes=1))
    result = session(expired, tmp_path, ("click_item", "Pricing"), ("done", None)).run("open pricing", act=True)
    assert world.log == [] and result.outcome.startswith("aborted (the policy expired at ")
    assert not Policy(expires=datetime.now(UTC) + timedelta(hours=1)).expired()


@pytest.mark.parametrize(
    ("windows", "asks"),
    [
        ([("com.google.Chrome", 1.0), ("com.apple.SecurityAgent", 1.0)], "a password or keychain prompt"),
        ([("com.apple.coreservices.uiagent", 1.0)], "a Gatekeeper prompt"),
        ([("com.apple.SecurityAgent", 0.0), ("com.google.Chrome", 1.0)], None),
        ([("com.apple.finder", 1.0)], None),
    ],
)
def test_a_window_of_a_system_security_agent_is_a_prompt_on_screen(monkeypatch, windows, asks):
    listed = [{"kCGWindowOwnerPID": pid, "kCGWindowAlpha": alpha} for pid, (_, alpha) in enumerate(windows)]
    bundles = {pid: bundle for pid, (bundle, _) in enumerate(windows)}
    monkeypatch.setattr(macos.Quartz, "kCGWindowListOptionOnScreenOnly", 1, raising=False)
    monkeypatch.setattr(macos.Quartz, "kCGNullWindowID", 0, raising=False)
    monkeypatch.setattr(macos.Quartz, "CGWindowListCopyWindowInfo", lambda options, window: listed, raising=False)
    running = SimpleNamespace(
        runningApplicationWithProcessIdentifier_=lambda pid: SimpleNamespace(bundleIdentifier=lambda: bundles[pid])
    )
    monkeypatch.setattr(macos.AppKit, "NSRunningApplication", running, raising=False)
    assert macos.security_prompt() == asks
