"""The decision side: state, criteria, and the one multi-Choice request."""

from __future__ import annotations

from collections import Counter
from collections.abc import Iterable
from dataclasses import dataclass, field, replace
from datetime import date
from typing import NamedTuple, NotRequired, TypedDict

from .config import SHORTCUTS, SITES
from .dates import date_hints, now_context
from .decider import Choice, ChoiceAnswer, Decider, Noul, Question, WireQuestion, choice, maybe_choice, noul, question_to_wire
from .models import APPLE_MENU, MENU_SEPARATOR, SERVICES_MENU, AxNode, Field, Guidance, Item, MenuItem, Screen, same_app
from .writer import looks_credential

STOP_KINDS = ("done", "none")
CLICK_KINDS = ("click_item", "double_click_item", "right_click_item")
OFFSCREEN_PREFIX = "offscreen:"
BACK_BUTTON_LABELS = {"back", "go back"}
PRESS_OFFSCREEN = (
    "Activate a labelled control that the app exposes but that is not currently visible on screen "
    "(chosen in the offscreen question). Use when the needed control is known to exist but is "
    "scrolled out of view or not yet shown."
)
SWITCH_APP = (
    "Bring another open window to the front, or start a common app (chosen in the app question). "
    "Use when the goal needs a different app than the frontmost one. To reach a website, use "
    "use_browser instead."
)

CLICK_TYPES = {"single": "click_item", "double": "double_click_item", "right": "right_click_item"}
CLICK_CRITERIA = {
    "single": "A plain click: follow a link, press a button, choose or focus an item.",
    "double": "A double-click, to open a file or folder.",
    "right": "A right-click, for the item's context menu.",
}


class Target(NamedTuple):
    """An action that acts on what its own question names, offered only while that question has options."""

    kind: str
    criterion: str
    instructions: str


TARGETS = {
    "key": Target(
        "press_key",
        "Press a named keyboard shortcut (chosen in the key question), such as save, undo, copy or paste.",
        "If pressing a keyboard shortcut is the right move, which one?",
    ),
    "menu": Target(
        "press_menu",
        "Run a command from the frontmost app's menu bar (chosen in the menu question). The menu holds "
        "what the app can do, commands with no button on screen among them, and runs without opening.",
        "If running a command from the app's menu bar is the right move, which command? These are the "
        "frontmost app's commands, by their menu path.",
    ),
    "window": Target(
        "focus_window",
        "Bring another of the frontmost app's own windows to the front (chosen in the window question). "
        "Use it when the work belongs in a window of this app that is behind the one in front.",
        "If another window of this app is where the work belongs, which window?",
    ),
    "app_to_open": Target(
        "open_app",
        "Open another application, or switch to it when it is already running (chosen in the "
        "app_to_open question). This is the way to an app that is not on screen. For a website, use "
        "use_browser instead.",
        "If opening or switching to another application is the right move, which one? Prefer one "
        "already running when it suits the goal, since its windows are as the user left them.",
    ),
}
TAKEN_CHORDS = {(s.key, s.command, s.shift) for s in SHORTCUTS.values() if len(s.key) == 1} | {("[", True, False)}
NEVER_FROM_MENU = (
    "autofill", "password", "passkey", "erase", "empty trash", "empty bin", "move to trash", "move to bin", "startup disk",
)  # fmt: skip

FOCUS_RULE = (
    " The current focus is the next step on the way to the goal, set by a reviewer that read the "
    "screen when you last stopped: work toward it. 'done' still means the goal itself, not the focus."
)


def fixed_actions(browser: str, email: str | None) -> dict[str, str]:
    """Deterministic actions offered alongside click_item. Keep them mutually exclusive."""
    actions = {
        "use_browser": (
            f"Work in {browser}: bring it to the front, and open a website there if one is needed. The "
            "site question says which website, or says that the page already open there is the one to "
            "continue with. This is the only way to reach a website: never click the address bar, a URL, "
            "or a search box to get there. Works from any app, including this one."
        ),
        "type_text": (
            "Type free text into the focused text field. A writing model composes the text from the "
            "goal and the field's label. Only valid when a text field is focused and needs content."
        ),
        "press_enter": "Press Return to submit the focused form or field.",
        "press_escape": "Press Escape to dismiss a dialog, menu, or popup.",
        "go_back": (
            "Go back to the previous page or screen, as the browser's Back button does. Use when the last "
            "click led somewhere that does not help and the page before it did."
        ),
        "scroll_down": "Scroll down to reveal more of the page.",
        "scroll_up": "Scroll up.",
        "wait": "Nothing to do yet; the screen is still loading or changing.",
        "done": "The goal is already achieved.",
        "none": "Nothing on screen or in this list helps with the goal.",
    }
    if email:
        actions["type_email"] = (
            "Type the user's email address into the focused text field. Use this, not type_text, "
            "whenever the field wants an email or username."
        )
    return actions


def has_back_button(items: list[Item]) -> bool:
    """Whether a real, labelled Back/Go Back control is on screen. go_back is then the same move as
    clicking it, and offering both splits the vote and reads as doubt (see CONTRIBUTING.md)."""
    return any(it.from_ax and it.role == "button" and it.text.strip().lower() in BACK_BUTTON_LABELS for it in items)


def kind_criteria(
    browser: str,
    email: str | None,
    offscreen: bool = False,
    items: list[Item] | None = None,
    switching: bool = False,
    targets: Iterable[str] = (),
) -> dict[str, str]:
    """Every action on offer, the stop kinds first: a small model leans toward the last option, and
    a stop there ended runs that a click would have carried on. `targets` names the target questions
    that have options this step; whether a click is single, double or right is the click question's."""
    clicks = {"click_item": "Click one of the on-screen text items (chosen in the item question)."}
    if offscreen:
        clicks["press_offscreen"] = PRESS_OFFSCREEN
    if switching:
        clicks["switch_app"] = SWITCH_APP
    clicks |= {TARGETS[name].kind: TARGETS[name].criterion for name in targets}
    actions = {**clicks, **fixed_actions(browser, email)}
    if has_back_button(items or []):
        actions.pop("go_back", None)
    return {k: actions[k] for k in STOP_KINDS} | {k: v for k, v in actions.items() if k not in STOP_KINDS}


def credential_field(field: Field | None) -> bool:
    """Whether the focused field takes a secret: the platform says so, or its label or placeholder does."""
    return field is not None and (field.is_secure or looks_credential(field.label) or looks_credential(field.placeholder))


def key_criteria(field: Field | None) -> dict[str, str]:
    """The named keys that could do something now. Paste never goes into a credential field, and
    backspace needs a text field that is not one."""
    secret = credential_field(field)
    withheld = {"paste"} if secret else set()
    if secret or field is None or not field.is_text:
        withheld.add("backspace")
    return {name: shortcut.description for name, shortcut in SHORTCUTS.items() if name not in withheld}


def menu_offered(screen: Screen) -> list[tuple[int, MenuItem]]:
    """The menu commands worth offering, with their place in `screen.menu`. Never the Apple menu, a
    service (it hands the selection to another app, past the policy), a destructive command, or one
    that fills in a saved credential; not one a named key already sends; and no paste into a
    credential field."""
    credential = credential_field(screen.field)
    out = []
    for i, item in enumerate(screen.menu):
        title, path = item.path.casefold(), item.path.split(MENU_SEPARATOR)
        if path[0] == APPLE_MENU or SERVICES_MENU in path[1:-1] or any(word in title for word in NEVER_FROM_MENU):
            continue
        if item.chord in TAKEN_CHORDS or (credential and "paste" in title):
            continue
        out.append((i, item))
    return out


def apps_offered(screen: Screen, browser: str) -> list[tuple[str, bool]]:
    """The apps open_app may bring up: not the browser, which is use_browser's, and not the app
    already in front, which choosing would leave as it is."""
    return [(name, running) for name, running in screen.apps if not same_app(name, browser) and not same_app(screen.app, name)]


def target_criteria(screen: Screen, browser: str) -> dict[str, dict[str, str]]:
    """The criteria of each target question that has options this step, by question name."""
    found = {
        "key": key_criteria(screen.field),
        "menu": {str(i): item.path for i, item in menu_offered(screen)},
        "window": {str(i): f"the {window.title!r} window" for i, window in enumerate(screen.windows)},
        "app_to_open": {
            name: "running: switches to it" if running else "not running: starts it"
            for name, running in apps_offered(screen, browser)
        },
    }
    return {name: criteria for name, criteria in found.items() if criteria}


ROW_MATES = 3


def row_mates(items: list[Item], limit: int | None = ROW_MATES) -> dict[int, list[str]]:
    """Item index -> the texts sharing its row, left to right, for every item whose text another item repeats.

    Three rows of events each end in a 'Buy'. The label says nothing about which; the row does,
    and the row is a fact the layout holds, so the code reads it and hands it over. `limit`
    keeps a criterion short; None takes the whole row, for a line that has to identify it.
    """
    counts = Counter(it.text for it in items)
    out: dict[int, list[str]] = {}
    for it in items:
        if counts[it.text] < 2:
            continue
        cy, half = it.center[1], max(1.0, it.y2 - it.y1) / 2
        mates = sorted((o for o in items if o is not it and abs(o.center[1] - cy) < half), key=lambda o: o.x1)
        if mates:
            out[it.index] = [o.text for o in mates[:limit]]
    return out


def today() -> date:
    """The date the state's `now` names, so the hints and the state agree on it."""
    return date.fromisoformat(now_context()["today"])


def item_criteria(screen: Screen, items: list[Item]) -> dict[str, str]:
    """Each item as one line. A role prefix marks the ones the app itself declared, a
    duplicated label carries its row, and one under a popup says which."""
    hints = date_hints(items, screen, today())
    mates = row_mates(items)
    return {
        str(it.index): (
            f"{it.role + ' ' if it.from_ax and it.role else ''}{it.text!r} "
            f"({screen.region(it)}"
            f"{'; ' + hints[it.index] if it.index in hints else ''}"
            f"{'; in the row of ' + ', '.join(repr(t) for t in mates[it.index]) if it.index in mates else ''}"
            f"{'; under ' + screen.covered[it.index].title if it.index in screen.covered else ''})"
        )
        for it in items
    }


def offscreen_criteria(nodes: list[AxNode]) -> dict[str, str]:
    """Each off-screen control as one line, keyed by its position in `screen.offscreen`."""
    return {str(i): f"{node.role_word} {node.label!r} (not visible)" for i, node in enumerate(nodes)}


def offscreen_records(nodes: list[AxNode]) -> list[dict]:
    """The same controls as state, with the key the offscreen question answers with."""
    return [{"k": i, "role": node.role_word, "label": node.label} for i, node in enumerate(nodes)]


def site_criteria() -> dict[str, str]:
    """Which website use_browser opens. The catalog, plus one key for anything else and one for nothing."""
    return {
        **SITES,
        "other": "A website is needed to progress the goal, but it is not one of the sites named in this list.",
        "none": "No website needs to be opened: the page already open in the browser is the one to continue with.",
    }


class ItemRecord(TypedDict):
    i: int
    text: str
    where: str
    role: NotRequired[str]
    when: NotRequired[str]
    beside: NotRequired[list[str]]
    under: NotRequired[str]


class State(TypedDict):
    """The `state` of the step's request, in the order the classifier reads it."""

    goal: str
    current_focus: NotRequired[str]
    user_said: NotRequired[list[dict[str, str]]]
    now: dict[str, str]
    frontmost_app: str
    browser_active_tab_url: str | None
    focused_field: dict | None
    previous_actions: list[str]
    already_tried_on_this_screen: list[str]
    screen_items_in_reading_order: list[ItemRecord]
    offscreen_controls: NotRequired[list[dict]]
    other_windows_of_this_app: NotRequired[list[str]]
    other_windows_and_apps: NotRequired[list[str]]


class Request(TypedDict):
    state: State
    questions: dict[str, WireQuestion]


class Asked(NamedTuple):
    state: State
    questions: dict[str, Question]

    def request(self) -> Request:
        return {"state": self.state, "questions": {name: question_to_wire(q) for name, q in self.questions.items()}}


def base_state(
    goal: str,
    screen: Screen,
    items: list[Item],
    history: list[str],
    tried: list[str] | None = None,
    guidance: Guidance | None = None,
) -> State:
    """The facts the classifier reads. `tried` lists the actions already taken on this same screen
    earlier in the run, each of which led back here: a fact the code knows and the model cannot.
    `guidance` is what the writer and the user added to the goal when the classifier last stopped."""
    hints = date_hints(items, screen, today())
    mates = row_mates(items)
    return {
        "goal": goal,
        **(guidance.state() if guidance else {}),
        "now": now_context(),
        "frontmost_app": screen.app,
        "browser_active_tab_url": screen.url,
        "focused_field": screen.field.summary() if screen.field else None,
        "previous_actions": history[-8:],
        "already_tried_on_this_screen": list(tried or []),
        "screen_items_in_reading_order": [
            {
                "i": it.index,
                "text": it.text,
                "where": screen.region(it),
                **({"role": it.role} if it.role else {}),
                **({"when": hints[it.index]} if it.index in hints else {}),
                **({"beside": mates[it.index]} if it.index in mates else {}),
                **({"under": screen.covered[it.index].title} if it.index in screen.covered else {}),
            }
            for it in items
        ],
        **({"offscreen_controls": offscreen_records(screen.offscreen)} if screen.offscreen else {}),
        **({"other_windows_of_this_app": [w.title for w in screen.windows]} if screen.windows else {}),
    }


@dataclass(frozen=True)
class Decision:
    """One step's answers, and in `request` the exact state and questions, for replay."""

    kind: ChoiceAnswer
    item: ChoiceAnswer | None
    site: ChoiceAnswer
    offscreen: ChoiceAnswer | None = None
    app: ChoiceAnswer | None = None
    key: ChoiceAnswer | None = None
    menu: ChoiceAnswer | None = None
    window: ChoiceAnswer | None = None
    app_to_open: ChoiceAnswer | None = None
    request: Request | None = field(default=None, compare=False)

    @property
    def switching(self) -> bool:
        return self.kind.choice == "switch_app" and self.app is not None

    @property
    def clicking(self) -> bool:
        return self.kind.choice in CLICK_KINDS and self.item is not None

    def _targets(self) -> dict[str, ChoiceAnswer | None]:
        return {
            **dict.fromkeys(CLICK_KINDS, self.item),
            "press_offscreen": self.offscreen,
            "switch_app": self.app,
            "press_key": self.key,
            "press_menu": self.menu,
            "focus_window": self.window,
            "open_app": self.app_to_open,
        }

    @property
    def target(self) -> ChoiceAnswer | None:
        """The answer naming what this kind of action acts on, for a kind that acts on one."""
        return self._targets().get(self.kind.choice)

    @property
    def pressing_offscreen(self) -> bool:
        return self.kind.choice == "press_offscreen" and self.offscreen is not None

    @property
    def chosen(self) -> str:
        if self.clicking and self.item is not None:
            return self.item.choice
        if self.kind.choice == "press_offscreen" and self.offscreen is not None:
            return f"{OFFSCREEN_PREFIX}{self.offscreen.choice}"
        return self.kind.choice

    @property
    def confidence(self) -> float:
        """The kind's confidence, lowered by the target's for every kind with a target except
        open_app: a click, a press, a key, a menu command or a window lands somewhere, and the wrong
        somewhere is not undone. The site answer of use_browser leaves it alone, since every outcome
        is a page the next step can leave, so a split there must not stop the run. open_app's answer
        does too: the wrong app is left by opening another, and spread over every app on the machine
        it would stop nearly every run. A kind whose target went unanswered, as when the model
        refuses that question, has no confidence at all."""
        if self.kind.choice in self._targets() and self.target is None:
            return 0.0
        target = None if self.kind.choice == "open_app" else self.target
        return min(self.kind.confidence, target.confidence) if target is not None else self.kind.confidence

    @property
    def stops(self) -> bool:
        return self.kind.choice in STOP_KINDS


def ask(
    goal: str,
    screen: Screen,
    items: list[Item],
    history: list[str],
    browser: str,
    email: str | None,
    tried: list[str] | None = None,
    guidance: Guidance | None = None,
    windows: list[tuple[str, str]] | None = None,
) -> Asked:
    """The state and questions of one step's request. `windows` is the platform's (key,
    description) list of other windows and startable apps; switch_app is offered only when it is not
    empty. A key, a menu command, another window of the app and another app are offered only when
    the screen has one to act on. `FOCUS_RULE` joins the
    kind question only while a focus is set, so a run the writer never steered asks the question it
    always asked."""
    targets = target_criteria(screen, browser)
    questions: dict[str, Question] = {
        "kind": Choice(
            instructions=(
                "You are driving this computer one action at a time. Which kind of action "
                "makes the most progress toward the goal right now? Do not repeat an action "
                "that was just taken unless the screen changed, and never one listed as already "
                "tried on this screen: each of those led straight back here."
                + (FOCUS_RULE if guidance and guidance.focus else "")
            ),
            criteria=kind_criteria(browser, email, bool(screen.offscreen), items, bool(windows), targets),
        ),
        "site": Choice(
            instructions=(
                "If the browser is used this step, which website should it show? Name a site from the "
                "list when the goal calls for that one, 'other' when the goal calls for a site the list "
                "does not name, and 'none' to stay on the page that is already open in the browser."
            ),
            criteria=site_criteria(),
        ),
    }
    if items:
        questions["item"] = Choice(
            instructions=(
                "If clicking an on-screen item is the right move, which item? Items marked with a "
                "role come from the app's accessibility tree and are real controls; plain items are "
                "text read from the screen. Never pick an item that an action listed as already tried "
                "on this screen clicked or pressed: each of those led straight back here."
            ),
            criteria=item_criteria(screen, items),
        )
        questions["click"] = Choice(
            instructions="If clicking an on-screen item is the right move, which kind of click?",
            criteria=CLICK_CRITERIA,
        )
    if screen.offscreen:
        questions["offscreen"] = Choice(
            instructions=(
                "If activating a control that is not on screen is the right move, which control? "
                "These are real controls of the app, reachable without the mouse, but nothing on "
                "the capture points at them."
            ),
            criteria=offscreen_criteria(screen.offscreen),
        )
    for name, criteria in targets.items():
        questions[name] = Choice(instructions=TARGETS[name].instructions, criteria=criteria)
    state = base_state(goal, screen, items, history, tried, guidance)
    if windows:
        questions["app"] = Choice(
            instructions=(
                "If switching to another app is the right move, which window should come to the front, "
                "or which app should start? Prefer an open window over starting the same app again."
            ),
            criteria=dict(windows),
        )
        state["other_windows_and_apps"] = [description for _, description in windows]
    return Asked(state, questions)


def decide(
    client: Decider,
    goal: str,
    screen: Screen,
    items: list[Item],
    history: list[str],
    browser: str,
    email: str | None,
    tried: list[str] | None = None,
    guidance: Guidance | None = None,
    windows: list[tuple[str, str]] | None = None,
) -> Decision:
    return answer(client, ask(goal, screen, items, history, browser, email, tried, guidance, windows))


def answer(client: Decider, asked: Asked) -> Decision:
    answers = client.system_one(state=asked.state, questions=asked.questions).answers
    kind, click = choice(answers, "kind"), maybe_choice(answers, "click")
    if kind.choice == "click_item" and click is not None and click.choice in CLICK_TYPES:
        kind = replace(kind, choice=CLICK_TYPES[click.choice])
    return Decision(
        kind=kind,
        item=maybe_choice(answers, "item"),
        site=choice(answers, "site"),
        offscreen=maybe_choice(answers, "offscreen"),
        app=maybe_choice(answers, "app"),
        key=maybe_choice(answers, "key"),
        menu=maybe_choice(answers, "menu"),
        window=maybe_choice(answers, "window"),
        app_to_open=maybe_choice(answers, "app_to_open"),
        request=asked.request(),
    )


def verify_typed(client: Decider, goal: str, field_before: Field, typed: str, field_after: Field | None) -> float:
    """Probability that the field now holds a sensible value for its purpose."""
    state = {
        "goal": goal,
        "field": field_before.summary(),
        "text_typed": typed,
        "field_value_now": field_after.value[:300] if field_after else None,
        "field_still_focused": bool(
            field_after and field_after.role == field_before.role and field_after.label == field_before.label
        ),
    }
    question = Noul(
        instructions=(
            "Did the typing succeed: does the field now contain the typed text, and is that "
            "text a sensible value for what this field asks for, given the goal?"
        )
    )
    return noul(client.system_one(state=state, questions={"ok": question}).answers, "ok").noul
