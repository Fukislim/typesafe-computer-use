"""macOS adapter: synthetic input, app control, screen capture, and the focused accessibility element.

This is the only module that touches Quartz, ApplicationServices, AppleScript, or Vision OCR.
windows.py provides the same functions for Windows; platform_adapter.py picks one. The bounded tree
walk itself lives in ax_walk.py, shared by both.
"""

from __future__ import annotations

import dis
import operator
import subprocess
import sys
import tempfile
import time
from collections.abc import Callable, Iterable
from contextlib import ExitStack
from dataclasses import replace
from functools import partial, reduce
from itertools import pairwise
from pathlib import Path
from types import CodeType, FunctionType

import AppKit
import ApplicationServices as AS
import Quartz
from ocrmac import ocrmac
from PIL import Image

from .ax_walk import AX_PRESS, AxAttrs, Frame, walk_actionable
from .config import ABORT_CORNER_PX
from .models import APPLE_MENU, MENU_SEPARATOR, SERVICES_MENU, Abort, AxNode, Field, MenuItem, WindowRef, same_app

KEYCODES = {
    "return": 36, "tab": 48, "escape": 53, "delete": 51, "[": 33, "]": 30, "=": 24, "-": 27,
    "a": 0, "c": 8, "f": 3, "n": 45, "r": 15, "s": 1, "t": 17, "v": 9, "w": 13, "x": 7, "z": 6,
    "left": 123, "right": 124, "down": 125, "up": 126,
}  # fmt: skip
MIN_WINDOW_SIDE_PT = 50.0  # anything smaller is a palette or a shadow, not the window being worked in
MAX_DISPLAYS = 16
BROWSER_SECONDS = 3.0
FRAMEWORKS = {"AppKit": AppKit, "AS": AS, "Quartz": Quartz}
SHAPE_TOLERANCE = 0.02  # how far a capture's aspect ratio may stray from its display's and still be that display

# The display the last capture came from, when it is not the main one: screencapture's -D number and
# the display's bounds in global points. Everything read for that capture (the window, the focused
# field, the accessibility frames) is in that display's points, with its top-left corner at 0, 0, as
# a capture of the main display always was; a click adds the corner back. None is the main display.
_display: tuple[int, Frame] | None = None

# ------------------------------------------------------------------ escape hatch


def mouse_location() -> tuple[float, float]:
    loc = Quartz.CGEventGetLocation(Quartz.CGEventCreate(None))
    return loc.x, loc.y


def check_abort() -> None:
    x, y = mouse_location()
    if x <= ABORT_CORNER_PX and y <= ABORT_CORNER_PX:
        raise Abort("mouse in top-left corner")


def abort_hint() -> str:
    return "Ctrl-C, or slam the mouse into the top-left corner"


def sleep_watching(seconds: float) -> None:
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        check_abort()
        time.sleep(0.1)


def reads_in_parallel() -> bool:
    """AX, Quartz and AppleScript queries are answered from any thread, so one capture asks them at once.
    PyObjC looks a framework name up on its first use, and two threads doing that at once race, so
    `_resolve_framework_names` looks up every name this module reads off them when it loads."""
    return True


def accessibility_trusted() -> bool:
    return bool(AS.AXIsProcessTrusted())


# ------------------------------------------------------------------ input


def _post(event) -> None:
    Quartz.CGEventPost(Quartz.kCGHIDEventTap, event)
    time.sleep(0.04)


def _down_then_up(event: Callable[[bool], object]) -> None:
    """Post the down event, then the up event even when the down is interrupted, so nothing stays held."""
    try:
        _post(event(True))
    finally:
        _post(event(False))


def click_at(point: tuple[float, float], clicks: int = 1, right: bool = False) -> None:
    """Click once or more with either button. Each press after the first carries its click count,
    without which the system sees separate clicks and a list opens nothing on a double click."""
    ox, oy = _origin()
    point = (point[0] + ox, point[1] + oy)
    # Check before moving: the synthetic move would otherwise take the pointer out of the abort corner.
    check_abort()
    button = Quartz.kCGMouseButtonRight if right else Quartz.kCGMouseButtonLeft
    _post(Quartz.CGEventCreateMouseEvent(None, Quartz.kCGEventMouseMoved, point, button))
    if right:
        kinds = {True: Quartz.kCGEventRightMouseDown, False: Quartz.kCGEventRightMouseUp}
    else:
        kinds = {True: Quartz.kCGEventLeftMouseDown, False: Quartz.kCGEventLeftMouseUp}
    for count in range(1, clicks + 1):
        check_abort()
        _down_then_up(partial(_mouse_button, kinds, point, button, count))


def _mouse_button(kinds: dict[bool, object], point: tuple[float, float], button: object, count: int, down: bool):
    event = Quartz.CGEventCreateMouseEvent(None, kinds[down], point, button)
    if count > 1:
        Quartz.CGEventSetIntegerValueField(event, Quartz.kCGMouseEventClickState, count)
    return event


MODIFIER_KEYS = {"command": (55, "kCGEventFlagMaskCommand"), "shift": (56, "kCGEventFlagMaskShift")}


def _modifier_key(code: int, flag: object, down: bool):
    e = Quartz.CGEventCreateKeyboardEvent(None, code, down)
    Quartz.CGEventSetFlags(e, flag if down else 0)
    return e


def press(key: str, command: bool = False, shift: bool = False) -> None:
    """Press a key, holding Command and Shift when asked and no other modifier, also not one held on
    the keyboard.

    A modifier's own key carries no flag of its own; without a key-down for it, the system keeps
    the modifier held after this press and every later key and click arrives with it. Each one
    goes back up from a finally, so an interrupted press still lets go of it.
    """
    check_abort()
    code = KEYCODES[key]
    held = [MODIFIER_KEYS[name] for name, on in (("command", command), ("shift", shift)) if on]
    flags = [getattr(Quartz, flag) for _, flag in held]

    def event(down: bool):
        e = Quartz.CGEventCreateKeyboardEvent(None, code, down)
        Quartz.CGEventSetFlags(e, reduce(operator.or_, flags) if flags else 0)
        return e

    with ExitStack() as release:
        for (modifier, _), flag in zip(held, flags, strict=True):
            release.callback(lambda m=modifier, f=flag: _post(_modifier_key(m, f, False)))
            _post(_modifier_key(modifier, flag, True))
        _down_then_up(event)


def _unicode_key(ch: str, down: bool):
    event = Quartz.CGEventCreateKeyboardEvent(None, 0, down)
    Quartz.CGEventKeyboardSetUnicodeString(event, len(ch), ch)
    Quartz.CGEventSetFlags(event, 0)
    return event


def type_text(text: str) -> None:
    """One character at a time, checking the abort corner before each."""
    for ch in text:
        check_abort()
        _down_then_up(partial(_unicode_key, ch))


def clear_field() -> None:
    press("a", command=True)
    press("delete")


def scroll(lines: int) -> None:
    """Scroll events go to the view under the cursor, so park it over the frontmost window first."""
    center = frontmost_window_center()
    check_abort()
    if center is not None:
        _post(Quartz.CGEventCreateMouseEvent(None, Quartz.kCGEventMouseMoved, center, Quartz.kCGMouseButtonLeft))
    _post(Quartz.CGEventCreateScrollWheelEvent(None, Quartz.kCGScrollEventUnitLine, 1, lines))


# ------------------------------------------------------------------ apps and windows


def osascript(script: str, timeout: float | None = None) -> str:
    return subprocess.run(["osascript", "-e", script], capture_output=True, text=True, check=True, timeout=timeout).stdout.strip()


def _frontmost_display_name(process_name: str) -> str:
    """Safari web apps all run as Web App; use their displayed names to tell them apart."""
    if process_name != "Web App":
        return process_name
    try:
        return (
            osascript(
                'tell application "System Events" to get displayed name of first application process whose frontmost is true'
            )
            or process_name
        )
    except subprocess.CalledProcessError:
        return process_name


def frontmost_app() -> str:
    name = osascript('tell application "System Events" to get name of first application process whose frontmost is true')
    return _frontmost_display_name(name)


def frontmost_app_and_pid() -> tuple[str, int]:
    """Frontmost process name and pid; only Safari web apps need a displayed-name lookup."""
    name, _, pid = osascript(
        'tell application "System Events" to tell (first application process whose frontmost is true) to get {name, unix id}'
    ).rpartition(", ")
    return _frontmost_display_name(name), int(pid)


def frontmost_pid() -> int:
    return int(osascript('tell application "System Events" to get unix id of first application process whose frontmost is true'))


def _launch(app: str, *documents: str) -> bool:
    """`open -a`: start an app, or bring it forward, by the name the Finder shows, opening any
    `documents` in it. Each is an argument, never spliced into a script, since app names come off
    the disk and URLs from the writer."""
    return subprocess.run(["open", "-a", app, *documents], capture_output=True, check=False).returncode == 0


def applescript_string(value: str) -> str:
    """One AppleScript string literal, escaped rather than trusted."""
    escaped = value.replace("\\", "\\\\").replace('"', '\\"')
    return f'"{escaped}"'


def activate(app: str, timeout: float = 3.0) -> bool:
    """Bring an app to the front, starting it when it is not running, and confirm it got there.

    The process may go by another name than the app (Visual Studio Code runs as Code), so arrival
    is judged by `same_app`. System Events is the last resort for an app that came up behind another.
    """
    check_abort()
    if not _launch(app):
        return False
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        check_abort()
        if same_app(frontmost_app(), app):
            return True
        time.sleep(0.1)
    check_abort()
    try:
        osascript(f'tell application "System Events" to set frontmost of process {applescript_string(app)} to true')
    except subprocess.CalledProcessError:
        return False
    time.sleep(0.3)
    return same_app(frontmost_app(), app)


def windows() -> list[tuple[str, str]]:
    """No switch_app on macOS: open_app and focus_window do its work, so it stays off the menu."""
    return []


def switch_to(key: str, timeout: float = 3.0) -> bool:
    return False


def open_url(browser: str, url: str) -> bool:
    check_abort()
    return _launch(browser, url) and activate(browser)


def browser_url(browser: str) -> str | None:
    try:
        script = f'tell application "{browser}" to get URL of active tab of front window'
        return osascript(script, timeout=BROWSER_SECONDS) or None
    except (subprocess.CalledProcessError, subprocess.TimeoutExpired):
        return None


def open_path(path: Path, as_text: bool = False) -> None:
    """Show a file to the user; `as_text` opens it in the default text editor."""
    subprocess.run(["open", *(["-t"] if as_text else []), str(path)], check=False)


def _topmost_window(pid: int | None) -> Frame | None:
    """The topmost on-screen app window, of `pid` or of any process, in global points."""
    options = Quartz.kCGWindowListOptionOnScreenOnly | Quartz.kCGWindowListExcludeDesktopElements
    for window in Quartz.CGWindowListCopyWindowInfo(options, Quartz.kCGNullWindowID) or []:
        if (pid is None or window.get("kCGWindowOwnerPID") == pid) and window.get("kCGWindowLayer") == 0:
            b = window["kCGWindowBounds"]
            if b["Width"] > MIN_WINDOW_SIDE_PT and b["Height"] > MIN_WINDOW_SIDE_PT:
                return float(b["X"]), float(b["Y"]), float(b["Width"]), float(b["Height"])
    return None


def frontmost_window_bounds(pid: int | None = None) -> tuple[float, float, float, float] | None:
    """The frontmost app's topmost on-screen window as x, y, w, h in the captured display's points.
    Pure Quartz, no AX needed.

    Pass the pid when the caller already has it; looking it up costs an AppleScript round trip.
    """
    bounds = _topmost_window(frontmost_pid() if pid is None else pid)
    if bounds is None:
        return None
    ox, oy = _origin()
    x, y, w, h = bounds
    return x - ox, y - oy, w, h


APP_DIRECTORIES = (
    "/Applications",
    "/Applications/Utilities",
    "/System/Applications",
    "/System/Applications/Utilities",
    "~/Applications",
)


def installed_apps() -> list[tuple[str, bool]]:
    """Every app on this Mac by the name the Finder shows, each with whether it runs now, running ones
    first. Read off the disk, plus whatever runs from elsewhere, such as the Finder itself."""
    running = _running_apps()
    return listed_apps(scan_apps(APP_DIRECTORIES) | running, running)


def scan_apps(directories: Iterable[str]) -> set[str]:
    """The `.app` bundles one level down each folder; a folder that is not there holds none."""
    names: set[str] = set()
    for directory in directories:
        try:
            names.update(entry.stem for entry in Path(directory).expanduser().iterdir() if entry.suffix == ".app")
        except OSError:
            continue
    return names


def listed_apps(names: Iterable[str], running: set[str]) -> list[tuple[str, bool]]:
    return [(name, name in running) for name in sorted(names, key=lambda name: (name not in running, name.casefold()))]


def _running_apps() -> set[str]:
    """The apps with a Dock icon running now, by their bundle's name. Background agents are no app
    a person switches to."""
    running = AppKit.NSWorkspace.sharedWorkspace().runningApplications()
    return {
        Path(str(app.bundleURL().path())).stem
        for app in running
        if app.activationPolicy() == AppKit.NSApplicationActivationPolicyRegular and app.bundleURL() is not None
    }


MAX_WINDOWS = 20


def app_windows(pid: int) -> list[WindowRef]:
    """One app's titled windows other than its main one, in the order it lists them. An untitled
    window is a panel or a sheet."""
    app = AS.AXUIElementCreateApplication(pid)
    AS.AXUIElementSetMessagingTimeout(app, AX_MESSAGE_TIMEOUT)
    found = (
        (_ax_attr(window, AS.kAXTitleAttribute), bool(_ax_attr(window, "AXMain")), window)
        for window in list(_ax_attr(app, "AXWindows") or [])[:MAX_WINDOWS]
    )
    return other_windows(found)


def other_windows(windows: Iterable[tuple[object, bool, object]]) -> list[WindowRef]:
    """(title, main, element) as the windows a person could switch to: titled, and not the main one."""
    return [
        WindowRef(title.strip(), ref) for title, main, ref in windows if isinstance(title, str) and title.strip() and not main
    ]


def raise_window(ref) -> bool:
    """Bring one window of the frontmost app in front of its others, out of the Dock if minimized."""
    check_abort()
    try:
        AS.AXUIElementSetAttributeValue(ref, "AXMinimized", False)
        raised = AS.AXUIElementPerformAction(ref, "AXRaise") == 0
        AS.AXUIElementSetAttributeValue(ref, "AXMain", True)
    except Exception:
        return False
    return raised


def frontmost_window_center(pid: int | None = None) -> tuple[float, float] | None:
    """Center of the frontmost app's topmost on-screen window, in global points (where the pointer goes)."""
    bounds = _topmost_window(frontmost_pid() if pid is None else pid)
    if bounds is None:
        return None
    x, y, w, h = bounds
    return x + w / 2, y + h / 2


# ------------------------------------------------------------------ capture and accessibility


def _frame(rect) -> Frame:
    return float(rect.origin.x), float(rect.origin.y), float(rect.size.width), float(rect.size.height)


def _origin() -> tuple[float, float]:
    """The captured display's top-left corner in global points."""
    return (0.0, 0.0) if _display is None else (_display[1][0], _display[1][1])


def displays() -> list[Frame]:
    """Every active display's bounds in global points, main display first: screencapture's -D order."""
    err, ids, count = Quartz.CGGetActiveDisplayList(MAX_DISPLAYS, None, None)
    if err or not ids:
        return [_frame(Quartz.CGDisplayBounds(Quartz.CGMainDisplayID()))]
    return [_frame(Quartz.CGDisplayBounds(display)) for display in list(ids)[:count]]


def frontmost_display() -> tuple[int, Frame] | None:
    """screencapture's -D number and the bounds of the display under the frontmost window's center,
    or None for the main display (also when there is no window, or it sits on no display)."""
    window = _topmost_window(None)
    if window is None:
        return None
    cx, cy = window[0] + window[2] / 2, window[1] + window[3] / 2
    for number, (x, y, w, h) in enumerate(displays(), start=1):
        if x <= cx < x + w and y <= cy < y + h:
            return None if number == 1 else (number, (x, y, w, h))
    return None


def _capture(number: int) -> Image.Image:
    with tempfile.TemporaryDirectory(prefix="clicker-") as folder:
        path = Path(folder) / "screen.tiff"
        subprocess.run(["screencapture", "-x", "-t", "tiff", "-D", str(number), str(path)], check=True, capture_output=True)
        return Image.open(path).convert("RGB")


def screenshot() -> Image.Image:
    """The display the frontmost window is on: the main display, unless that window is on another.

    Every later read for this capture is in that display's points (see `_display`). A capture whose
    shape is not that display's means screencapture numbered the displays differently from Quartz,
    and the main display is captured instead.
    """
    global _display
    _display = None
    chosen = frontmost_display()
    if chosen is not None:
        image = _capture(chosen[0])
        _, _, w, h = chosen[1]
        if abs(image.width / image.height - w / h) <= SHAPE_TOLERANCE * (w / h):
            _display = chosen
            return image
    return _capture(1)


def display_scale(image: Image.Image) -> float:
    points_wide = _display[1][2] if _display is not None else Quartz.CGDisplayBounds(Quartz.CGMainDisplayID()).size.width
    return image.width / points_wide


def recognize_text(image: Image.Image) -> list[tuple[str, float, tuple[float, float, float, float]]]:
    """Vision OCR lines as text, confidence, and a box in the image's own pixels."""
    return ocrmac.OCR(image, recognition_level="accurate").recognize(px=True)


def _ax_attr(element, name: str):
    """One attribute, or None. A dead or hostile element raises from the bridge; that is a miss, not a crash."""
    try:
        err, value = AS.AXUIElementCopyAttributeValue(element, name, None)
    except Exception:
        return None
    return value if err == 0 else None


SECURITY_AGENTS = {
    "com.apple.SecurityAgent": "a password or keychain prompt",
    "com.apple.LocalAuthentication.UIAgent": "a Touch ID or password prompt",
    "com.apple.LocalAuthenticationRemoteService": "a Touch ID or password prompt",
    "com.apple.UserNotificationCenter": "a permission prompt",
    "com.apple.accessibility.universalAccessAuthWarn": "an accessibility permission prompt",
    "com.apple.coreservices.uiagent": "a Gatekeeper prompt",
    "com.apple.loginwindow": "the login window",
}


def security_prompt() -> str | None:
    """What the system agent showing a window on screen asks for, when one of `SECURITY_AGENTS` does."""
    for window in Quartz.CGWindowListCopyWindowInfo(Quartz.kCGWindowListOptionOnScreenOnly, Quartz.kCGNullWindowID) or []:
        if window.get("kCGWindowAlpha", 1.0) <= 0:
            continue
        app = AppKit.NSRunningApplication.runningApplicationWithProcessIdentifier_(window.get("kCGWindowOwnerPID", -1))
        asks = SECURITY_AGENTS.get(app.bundleIdentifier() if app is not None else None)
        if asks is not None:
            return asks
    return None


def focused_field() -> Field | None:
    system = AS.AXUIElementCreateSystemWide()
    element = _ax_attr(system, AS.kAXFocusedUIElementAttribute)
    if element is None:
        return None
    x = y = w = h = 0.0
    pos = _ax_attr(element, AS.kAXPositionAttribute)
    size = _ax_attr(element, AS.kAXSizeAttribute)
    if pos is not None and size is not None:
        _, pt = AS.AXValueGetValue(pos, AS.kAXValueCGPointType, None)
        _, sz = AS.AXValueGetValue(size, AS.kAXValueCGSizeType, None)
        ox, oy = _origin()
        x, y, w, h = pt.x - ox, pt.y - oy, sz.width, sz.height
    value = _ax_attr(element, AS.kAXValueAttribute)
    label = _ax_attr(element, AS.kAXTitleAttribute) or _ax_attr(element, AS.kAXDescriptionAttribute) or ""
    return Field(
        role=str(_ax_attr(element, AS.kAXRoleAttribute) or ""),
        label=str(label),
        placeholder=str(_ax_attr(element, AS.kAXPlaceholderValueAttribute) or ""),
        value=value if isinstance(value, str) else "",
        x=x,
        y=y,
        w=w,
        h=h,
        subrole=str(_ax_attr(element, AS.kAXSubroleAttribute) or ""),
        ref=element,
    )


# ------------------------------------------------------------------ acting on an element

# An element accepts these directly, so a press lands on the control the app declared rather than
# on whatever pixel happens to sit at its center. Every one of them is best effort: the element may
# be dead, the app may refuse, and the bridge raises on both. False means "use synthetic input".


def ax_press(ref) -> bool:
    """Send AXPress to an element."""
    check_abort()
    try:
        return AS.AXUIElementPerformAction(ref, AX_PRESS) == 0
    except Exception:
        return False


def ax_focus(ref) -> bool:
    """Give an element the keyboard focus."""
    check_abort()
    try:
        return AS.AXUIElementSetAttributeValue(ref, AS.kAXFocusedAttribute, True) == 0
    except Exception:
        return False


def ax_set_value(ref, text: str) -> bool:
    """Write an element's value. A read-only or unwilling element reports an error."""
    check_abort()
    try:
        return AS.AXUIElementSetAttributeValue(ref, AS.kAXValueAttribute, text) == 0
    except Exception:
        return False


def ax_value(ref) -> str | None:
    """An element's value, when it has a textual one."""
    value = _ax_attr(ref, AS.kAXValueAttribute)
    return value if isinstance(value, str) else None


# ------------------------------------------------------------------ actionable elements

AX_MESSAGE_TIMEOUT = 0.2
AX_VALUE_CHARS = 120


def _ax_children(element) -> list:
    return list(_ax_attr(element, AS.kAXChildrenAttribute) or [])


def _ax_label(element) -> str:
    """AXTitle on AppKit, AXDescription on web and Electron, a short AXValue as a last resort."""
    for name in (AS.kAXTitleAttribute, AS.kAXDescriptionAttribute):
        text = _ax_attr(element, name)
        if isinstance(text, str) and text.strip():
            return " ".join(text.split())
    value = _ax_attr(element, AS.kAXValueAttribute)
    if isinstance(value, str) and 0 < len(value.strip()) <= AX_VALUE_CHARS:
        return " ".join(value.split())
    return ""


def _ax_frame(element) -> Frame | None:
    pos = _ax_attr(element, AS.kAXPositionAttribute)
    size = _ax_attr(element, AS.kAXSizeAttribute)
    if pos is None or size is None:
        return None
    ok_pos, pt = AS.AXValueGetValue(pos, AS.kAXValueCGPointType, None)
    ok_size, sz = AS.AXValueGetValue(size, AS.kAXValueCGSizeType, None)
    if not (ok_pos and ok_size):
        return None
    return float(pt.x), float(pt.y), float(sz.width), float(sz.height)


def _ax_attrs(element) -> AxAttrs:
    return AxAttrs(str(_ax_attr(element, AS.kAXRoleAttribute) or ""), _ax_label(element), _ax_frame(element))


def _ax_actions(element) -> list[str]:
    try:
        err, names = AS.AXUIElementCopyActionNames(element, None)
    except Exception:
        return []
    return [str(n) for n in names] if err == 0 and names else []


def actionable_elements(
    pid: int, display_w_pt: float, display_h_pt: float, nameless: bool = False
) -> tuple[list[AxNode], list[AxNode], bool]:
    """Labelled controls of one process: the on-screen ones in points, the pressable off-screen ones,
    and whether a cap cut the walk short. With `nameless`, the unlabelled icon controls too (see
    `walk_actionable`)."""
    app = AS.AXUIElementCreateApplication(pid)
    AS.AXUIElementSetMessagingTimeout(app, AX_MESSAGE_TIMEOUT)
    ox, oy = _origin()

    def attrs(element) -> AxAttrs:
        found = _ax_attrs(element)
        if found.frame is None or (ox, oy) == (0.0, 0.0):
            return found
        x, y, w, h = found.frame
        return found._replace(frame=(x - ox, y - oy, w, h))

    window = _ax_attr(app, AS.kAXFocusedWindowAttribute)
    children = _ax_children
    if window is not None:
        bar = _ax_attr(app, AS.kAXMenuBarAttribute)
        menus = [kid for kid in _ax_children(app) if _ax_attrs(kid).role == "AXMenu"]
        roots = [window, *([bar] if bar is not None else []), *menus]

        def children(element):
            return roots if element is app else _ax_children(element)

    found, offscreen, capped = walk_actionable(app, children, attrs, _ax_actions, display_w_pt, display_h_pt, nameless=nameless)
    return [_with_url(node) for node in found], offscreen, capped


def _with_url(node: AxNode) -> AxNode:
    """A link with where it goes, read from AXURL: two links to one page are one place to go."""
    if node.role != "AXLink":
        return node
    url = _ax_attr(node.ref, AS.kAXURLAttribute)
    text = url.absoluteString() if hasattr(url, "absoluteString") else url
    return replace(node, url=str(text)) if text else node


# ------------------------------------------------------------------ the menu bar

MENU_LIMIT = 100
MENU_DEPTH = 2
MENU_PER_TOP = 40
MENU_SHIFT, MENU_OPTION, MENU_CONTROL, MENU_NO_COMMAND = 1, 2, 4, 8


def menu_chord(char: object, modifiers: object) -> tuple[str, bool, bool] | None:
    """A menu item's shortcut, from its AXMenuItemCmdChar and AXMenuItemCmdModifiers bits, as
    (key, command, shift) when Command and Shift alone make it. A chord with Option or Control in
    it is None: no named key sends one, so nothing can repeat it."""
    if not isinstance(char, str) or not char.strip():
        return None
    mods = modifiers if isinstance(modifiers, int) else 0
    if mods & (MENU_OPTION | MENU_CONTROL):
        return None
    return char.strip().lower(), not mods & MENU_NO_COMMAND, bool(mods & MENU_SHIFT)


def menu_items(pid: int) -> list[MenuItem]:
    """The enabled commands of one app's menu bar, as paths that are pressed without opening a menu.

    The menu bar is part of the accessibility tree, so commands with no button on screen read as
    fast as the rest. A disabled item is what the app cannot do now. History and Bookmarks run to
    hundreds, so each menu gives its first few dozen, a submenu one level deep.
    """
    app = AS.AXUIElementCreateApplication(pid)
    AS.AXUIElementSetMessagingTimeout(app, AX_MESSAGE_TIMEOUT)
    bar = _ax_attr(app, AS.kAXMenuBarAttribute)
    found: list[MenuItem] = []
    for top in _ax_children(bar) if bar is not None else []:
        title = _ax_attr(top, AS.kAXTitleAttribute)
        if isinstance(title, str) and title and title != APPLE_MENU:
            found += _menu_commands(top, title, MENU_DEPTH, MENU_PER_TOP)
        if len(found) >= MENU_LIMIT:
            break
    return found[:MENU_LIMIT]


def _menu_commands(element, path: str, depth: int, budget: int) -> list[MenuItem]:
    """Up to `budget` enabled commands under one menu title or submenu item, as paths."""
    children = _ax_children(element)
    menu = children[0] if children and _ax_attr(children[0], AS.kAXRoleAttribute) == "AXMenu" else None
    found: list[MenuItem] = []
    for item in _ax_children(menu) if menu is not None else []:
        if len(found) >= budget:
            break
        title = _ax_attr(item, AS.kAXTitleAttribute)
        if not isinstance(title, str) or not title.strip() or title.strip() == SERVICES_MENU:
            continue
        full = f"{path}{MENU_SEPARATOR}{title.strip()}"
        if _ax_children(item):
            found += _menu_commands(item, full, depth - 1, budget - len(found)) if depth > 1 else []
        elif _ax_attr(item, "AXEnabled"):
            chord = menu_chord(_ax_attr(item, "AXMenuItemCmdChar"), _ax_attr(item, "AXMenuItemCmdModifiers"))
            found.append(MenuItem(full, chord, ref=item))
    return found


def _framework_names(code: CodeType) -> set[tuple[str, str]]:
    """(framework, name) for each `Framework.name` the code reads, its nested functions' included."""
    used = {
        (load.argval, read.argval)
        for load, read in pairwise(dis.get_instructions(code))
        if load.opname == "LOAD_GLOBAL" and load.argval in FRAMEWORKS and read.opname == "LOAD_ATTR"
    }
    return used.union(*(_framework_names(c) for c in code.co_consts if isinstance(c, CodeType)))


def _resolve_framework_names() -> None:
    functions = [f for f in list(globals().values()) if isinstance(f, FunctionType) and f.__module__ == __name__]
    for framework, name in set().union(*(_framework_names(f.__code__) for f in functions)):
        getattr(FRAMEWORKS[framework], name)


if sys.platform == "darwin":
    _resolve_framework_names()
