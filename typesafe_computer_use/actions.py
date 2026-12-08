"""Execute one decided action. Every function returns a one-line description for the history."""

from __future__ import annotations

import time
from collections.abc import Callable
from dataclasses import dataclass, field

from .config import SHORTCUTS, SITES
from .decide import OFFSCREEN_PREFIX, Decision, apps_offered, key_criteria, menu_offered, row_mates, verify_typed
from .decider import Decider
from .models import Field, Guidance, Item, MenuItem, Missed, Popup, Screen, WindowRef
from .platform_adapter import desktop
from .policy import Policy
from .writer import Writer, WriterError, compose_text, compose_url

VERIFY_THRESHOLD = 0.5
WAIT_SECONDS = 3.0
CLOSE_SECONDS = 0.5


@dataclass(frozen=True)
class Context:
    """What every action may need besides the decision and the screen.

    `ask` puts the writer's question to the user, and is None when nobody is there to answer. The
    runner replaces the context when the writer or the user adds to its `guidance`. With
    `name_icons`, one writer request per layout names the unlabelled icons, given a writer that
    reads images.
    """

    goal: str
    browser: str
    email: str | None
    decider: Decider
    writer: Writer | None
    history: list[str]
    ask: Callable[[str], str] | None = None
    guidance: Guidance = field(default_factory=Guidance)
    policy: Policy = field(default_factory=Policy.anything)
    name_icons: bool = False


def perform(decision: Decision, screen: Screen, items: list[Item], ctx: Context) -> str:
    """Carry out the decision and describe it.

    A click on an item names the rest of its row. When three rows each end in a Buy, the line must
    say which, or trying one marks them all as tried; with the whole row in it, two rows that open
    alike still get lines of their own.
    """
    desktop.check_abort()
    key = decision.chosen
    kind = decision.kind.choice
    by_index = {str(it.index): it for it in items}
    refused = ctx.policy.refusal(_what(decision, screen, by_index), kind=kind, **_where(decision, screen, ctx))
    if refused:
        return f"{kind} refused by the policy: {refused}"
    if key in by_index:
        what = _CLICKS[kind](by_index[key], screen)
        mates = row_mates(items, limit=None).get(int(key))
        return f"{what} beside {', '.join(repr(m) for m in mates)}" if mates else what
    if key.startswith(OFFSCREEN_PREFIX):
        return press_offscreen(key[len(OFFSCREEN_PREFIX) :], screen)
    handler = _HANDLERS.get(key)
    if handler is None:
        raise ValueError(f"unknown action {key!r}")
    return handler(decision, screen, items, ctx)


def _what(decision: Decision, screen: Screen, by_index: dict[str, Item]) -> str:
    """The action as a confirmation names it: its kind, and the item, key, command, window or app it acts on."""
    kind, key = decision.kind.choice, decision.chosen
    if key in by_index:
        return f"{kind} {by_index[key].text!r}"
    named = _target_name(decision, screen)
    return f"{kind} {named!r}" if named else key


def _target_name(decision: Decision, screen: Screen) -> str | None:
    match decision.kind.choice:
        case "press_menu":
            item = _offered_menu(decision, screen)
            return item.path if item else None
        case "focus_window":
            window = _offered_window(decision, screen)
            return window.title if window else None
        case "press_key" | "open_app":
            return decision.target.choice if decision.target else None
    return None


def _where(decision: Decision, screen: Screen, ctx: Context) -> dict[str, str | None]:
    """The app an action happens in and the page it acts on, as the policy judges them. open_app
    is judged by the app it opens."""
    if decision.kind.choice == "use_browser":
        return {"app": ctx.browser, "url": None}
    if decision.switching and decision.app is not None:
        return {"app": decision.app.choice, "url": None}
    if decision.kind.choice == "open_app" and decision.app_to_open is not None:
        return {"app": decision.app_to_open.choice, "url": None}
    return {"app": screen.app, "url": screen.url}


def click_item(item: Item, screen: Screen) -> str:
    """Press an item the app declared through the accessibility tree; click the pixel under it otherwise.

    A press goes to the control itself, so it lands even when the center of the box is covered by
    a sticky header, a cookie banner, or a tooltip. An element that refuses still has a location.
    A click there would land on a popup in front of the item, so that popup is closed first.
    """
    ref = screen.ax_refs.get(item.index)
    if ref is not None and desktop.ax_press(ref):
        return f"pressed {item.text!r} via accessibility"
    popup = screen.covered.get(item.index)
    closed = f"{close_popup(popup)} then " if popup is not None else ""
    try:
        desktop.click_at(screen.to_points(item))
    except Missed as e:
        return f"{closed}click refused: {item.text!r} was not clicked, {e}"
    if ref is None:
        return f"{closed}clicked {item.text!r}"
    return f"{closed}clicked {item.text!r} (accessibility press did not take)"


def double_click_item(item: Item, screen: Screen) -> str:
    return _click_pixel(item, screen, "double-clicked", clicks=2)


def right_click_item(item: Item, screen: Screen) -> str:
    return _click_pixel(item, screen, "right-clicked", right=True)


def _click_pixel(item: Item, screen: Screen, done: str, clicks: int = 1, right: bool = False) -> str:
    """A double or right click, always on the pixel: an accessibility press is one activation, and
    neither gesture is that. A popup over the item is closed first, as for a click."""
    popup = screen.covered.get(item.index)
    closed = f"{close_popup(popup)} then " if popup is not None else ""
    try:
        desktop.click_at(screen.to_points(item), clicks=clicks, right=right)
    except Missed as e:
        return f"{closed}click refused: {item.text!r} was not {done}, {e}"
    return f"{closed}{done} {item.text!r}"


_CLICKS = {"click_item": click_item, "double_click_item": double_click_item, "right_click_item": right_click_item}


def close_popup(popup: Popup) -> str:
    """Close a popup with its own close button, or with Escape when it has none or the pointer never
    got there, and give it a moment to leave the screen before the click under it. Never with any of
    its other buttons: those answer it, as 'Restore' restores the last session's tabs."""
    button = popup.close
    if button is not None:
        try:
            desktop.click_at((button.x + button.w / 2, button.y + button.h / 2))
        except Missed:
            button = None
    if button is None:
        desktop.press("escape")
    desktop.sleep_watching(CLOSE_SECONDS)
    return f"closed {popup.title}" if button is not None else f"closed {popup.title} with Escape"


def press_offscreen(key: str, screen: Screen) -> str:
    """Press a control the app exposes but does not show.

    AXPress does not need the element to be visible: a note row scrolled thousands of points down
    and a link the browser parked above the viewport both take it. There is no pixel to fall back
    on, so a refusal is the end of it and reads as a no-op.
    """
    nodes = screen.offscreen
    node = nodes[int(key)] if key.isdigit() and int(key) < len(nodes) else None
    if node is None:
        return f"press_offscreen refused: there is no off-screen control {key!r}"
    if desktop.ax_press(node.ref):
        return f"pressed {node.label!r} (off-screen control) via accessibility"
    return f"press_offscreen refused: {node.label!r} did not accept the press"


def fill_field(field: Field, text: str) -> str:
    """Put text in the focused field, by value if the element accepts one and keystrokes otherwise.

    Setting the value is one message instead of one per character, and it cannot be stolen by a
    page that moves the focus mid-word. It is also widely ignored, so the value is read back and
    only a field that really holds the text counts. Keystrokes land after whatever the field
    holds, including a value the element took but did not read back, so the field is always
    emptied first - but only in the field the step captured. The decision round trip and the
    settle delay sit between the capture and this call, long enough for a page to move the focus,
    so the live focus is checked right before the keystroke path and the whole thing is refused,
    untouched, when it is not that same field. Returns which path ran, for the history.
    """
    ref = field.ref
    if ref is not None:
        desktop.ax_focus(ref)
        if desktop.ax_set_value(ref, text):
            back = desktop.ax_value(ref)
            if back is not None and back.endswith(text):
                return "via accessibility"
    if not field.same_element(desktop.focused_field()):
        return "refused: focus moved to a different field since the step was captured"
    desktop.clear_field()
    desktop.type_text(text)
    return "via keystrokes"


def restore_field(field: Field, typed: str) -> bool:
    """Undo only our write, through the original element, never through the current focus.

    If the element disappeared or its value changed again, leave it alone. A failed AX restore
    has no keyboard fallback: Select All/Delete could destroy an unrelated field's contents.
    """
    ref = field.ref
    if ref is None or desktop.ax_value(ref) != typed:
        return False
    return desktop.ax_set_value(ref, field.value) and desktop.ax_value(ref) == field.value


def _use_browser(decision: Decision, screen, items, ctx: Context) -> str:
    """Go to the browser, and open the website the site answer named.

    `none` is the page already open there, so bringing the browser forward is the whole action. A
    catalog key is its URL, and `other` is a site outside the catalog, which only the writer can
    name. Opening a URL activates the browser too, so the three cases differ only in the page.
    """
    site = decision.site.choice
    if site == "none":
        if desktop.activate(ctx.browser):
            return f"activated {ctx.browser}"
        return f"use_browser failed: {ctx.browser} did not come to the front"
    url = SITES.get(site)
    if url is None:
        if ctx.writer is None:
            return "use_browser refused: the site is outside the catalog and no writer is available to propose a URL"
        try:
            url = compose_url(ctx.writer, ctx.goal, ctx.history, ctx.guidance)
        except WriterError as e:
            return f"use_browser refused: the writer failed ({e})"
    if not url:
        return "use_browser refused: the writer proposed no usable URL for this goal"
    refused = ctx.policy.refusal(f"opening {url}", kind="use_browser", url=url)
    if refused:
        return f"use_browser refused by the policy: {refused}"
    if desktop.open_url(ctx.browser, url):
        return f"opened {url}"
    return f"use_browser failed: opened {url} but {ctx.browser} did not come to the front"


def _switch_app(decision: Decision, screen, items, ctx: Context) -> str:
    """Bring the window the app answer named to the front, starting its app first for a launch key."""
    if decision.app is None:
        return "switch_app refused: no window or app was offered"
    key = decision.app.choice
    if desktop.switch_to(key):
        return f"switched to {key}"
    return f"switch_app failed: {key} did not come to the front"


def _offered_menu(decision: Decision, screen: Screen) -> MenuItem | None:
    key = decision.menu.choice if decision.menu else ""
    return dict(menu_offered(screen)).get(int(key)) if key.isdigit() else None


def _offered_window(decision: Decision, screen: Screen) -> WindowRef | None:
    key = decision.window.choice if decision.window else ""
    return screen.windows[int(key)] if key.isdigit() and int(key) < len(screen.windows) else None


def _press_key(decision: Decision, screen: Screen, items, ctx: Context) -> str:
    """One named key, only if this screen offered it: never paste into a credential field, and
    backspace only in a text field."""
    name = decision.key.choice if decision.key else ""
    if name not in key_criteria(screen.field):
        return f"press_key refused: {name!r} is not a key on offer here"
    shortcut = SHORTCUTS[name]
    desktop.press(shortcut.key, command=shortcut.command, shift=shortcut.shift)
    return f"pressed {name}"


def _press_menu(decision: Decision, screen: Screen, items, ctx: Context) -> str:
    """Run an offered menu command through accessibility, without the menu opening on screen."""
    item = _offered_menu(decision, screen)
    if item is None:
        return "press_menu refused: that menu command is not on offer here"
    if desktop.ax_press(item.ref):
        return f"ran the menu command {item.path!r}"
    return f"press_menu refused: {item.path!r} did not accept the press"


def _focus_window(decision: Decision, screen: Screen, items, ctx: Context) -> str:
    window = _offered_window(decision, screen)
    if window is None:
        return "focus_window refused: that window is not on offer here"
    if desktop.raise_window(window.ref):
        return f"brought the {window.title!r} window to the front"
    return f"focus_window failed: the {window.title!r} window did not come to the front"


def _open_app(decision: Decision, screen: Screen, items, ctx: Context) -> str:
    """Bring up the app the app_to_open answer named, starting it when it is not running. An app
    this screen did not offer is refused rather than guessed at."""
    name = decision.app_to_open.choice if decision.app_to_open else ""
    if name not in dict(apps_offered(screen, ctx.browser)):
        return f"open_app refused: {name!r} is not an app on offer"
    if desktop.activate(name):
        return f"opened {name}"
    return f"open_app failed: {name} did not come to the front"


def _type_email(decision, screen: Screen, items, ctx: Context) -> str:
    if not (screen.field and screen.field.is_text):
        return "type_email refused: no text field is focused"
    if screen.field.is_secure:
        return "type_email refused: the focused field is a password field"
    how = fill_field(screen.field, ctx.email or "")
    if how.startswith("refused"):
        return f"type_email {how}"
    return f"typed email {how}"


def _type_text(decision, screen: Screen, items, ctx: Context) -> str:
    """Fill the focused field with the writer's text, and check it, or submit it with Return.

    Text the writer submits is not checked: Return usually takes the field away (a dialog closes, a
    search runs), so a read after it no longer shows the field, and a read before it would split
    the keystrokes and the Return into two OSWorld steps. The next screen says whether it took.
    """
    if not (screen.field and screen.field.is_text):
        return "type_text refused: no text field is focused"
    if screen.field.is_secure:
        return "type_text refused: the focused field is a password field"
    if ctx.writer is None:
        return "type_text refused: no writer available"
    try:
        fill = compose_text(ctx.writer, ctx.goal, screen, items, ctx.history, ctx.guidance)
    except WriterError as e:
        return f"type_text refused: the writer failed ({e})"
    text = fill.text
    if not text:
        return "type_text refused: writer declined to fill this field"
    refused = ctx.policy.text_refusal(text)
    if refused:
        return f"type_text refused by the policy: {refused}"
    how = fill_field(screen.field, text)
    if how.startswith("refused"):
        return f"type_text {how}"
    if fill.submit:
        desktop.press("return")
        return f"typed {text!r} into {screen.field.label!r} {how} and pressed Return"
    time.sleep(0.3)
    p = verify_typed(ctx.decider, ctx.goal, screen.field, text, desktop.focused_field())
    if p < VERIFY_THRESHOLD:
        recovery = "restored previous value" if restore_field(screen.field, text) else "could not safely restore previous value"
        return f"typed {text!r} into {screen.field.label!r} {how} but verification failed ({p:.2f}); {recovery}"
    return f"typed {text!r} into {screen.field.label!r} {how} (verified {p:.2f})"


def _key(name: str, description: str, command: bool = False):
    def handler(decision, screen, items, ctx) -> str:
        desktop.press(name, command)
        return description

    return handler


def _scroll(lines: int, description: str):
    def handler(decision, screen, items, ctx) -> str:
        desktop.scroll(lines)
        return description

    return handler


def _wait(decision, screen, items, ctx) -> str:
    """Give a loading page time. The step's own settle delay follows, so a wait is worth both, and
    three of them cover a slow page."""
    desktop.sleep_watching(WAIT_SECONDS)
    return "waited"


_HANDLERS = {
    "use_browser": _use_browser,
    "switch_app": _switch_app,
    "press_key": _press_key,
    "press_menu": _press_menu,
    "focus_window": _focus_window,
    "open_app": _open_app,
    "type_email": _type_email,
    "type_text": _type_text,
    "press_enter": _key("return", "pressed Return"),
    "press_escape": _key("escape", "pressed Escape"),
    "go_back": _key("[", "went back", command=True),
    "scroll_down": _scroll(-10, "scrolled down"),
    "scroll_up": _scroll(10, "scrolled up"),
    "wait": _wait,
}
