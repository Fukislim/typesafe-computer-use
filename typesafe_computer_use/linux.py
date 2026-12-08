"""Linux adapter (experimental): an X11 desktop through xdotool and xprop, the screen through Pillow, OCR
through RapidOCR, and the accessibility tree through AT-SPI.

The only module that runs xdotool or touches AT-SPI for the desktop loop; macos.py and
windows.py provide the same functions, and platform_adapter.py picks one. AT-SPI needs
PyGObject with the Atspi typelib (python3-gi and gir1.2-atspi-2.0 on Debian and Ubuntu); without
it every element comes from OCR and the accessibility calls report nothing. X11 has one pixel
per point, so a screen point here already is a capture pixel. Wayland is not supported.
"""

from __future__ import annotations

import functools
import re
import shutil
import subprocess
import time
from contextlib import suppress
from pathlib import Path

from PIL import Image, ImageGrab

from .ax_walk import AX_PRESS, AxAttrs, Frame, walk_actionable
from .config import ABORT_CORNER_PX
from .models import Abort, AxNode, Field, MenuItem, Missed, WindowRef
from .osworld.a11y import PRESS_ACTIONS, ax_role

EVENT_GAP = 0.04
CLICK_TOLERANCE_PX = 1
MIN_WINDOW_SIDE_PT = 50.0
LINES_PER_NOTCH = 3
KEYS = {
    "return": "Return", "tab": "Tab", "escape": "Escape", "delete": "Delete", "[": "bracketleft",
    "]": "bracketright", "=": "equal", "-": "minus", "left": "Left", "right": "Right", "up": "Up", "down": "Down",
}  # fmt: skip
COMMAND_CHORDS = {"[": "alt+Left", "]": "alt+Right", "up": "ctrl+Home", "down": "ctrl+End"}
BROWSERS = {"Google Chrome": "google-chrome", "Chromium": "chromium", "Firefox": "firefox", "Brave Browser": "brave-browser"}
WINDOW_KEY = "window:"
MAX_WINDOWS = 20
FOCUS_SEARCH_CAP = 2000
ATSPI_ALIASES = {"button": "push-button", "text": "static"}


def xdotool(*args: str) -> str:
    return subprocess.run(["xdotool", *args], capture_output=True, text=True, check=True, timeout=5).stdout.strip()


def xprop(*args: str) -> str:
    return subprocess.run(["xprop", *args], capture_output=True, text=True, check=True, timeout=5).stdout.strip()


def wm_class(output: str) -> str:
    """The class from `xprop WM_CLASS` output, the second of its two quoted names."""
    names = re.findall(r'"([^"]*)"', output)
    return names[-1] if names else ""


def shell_values(output: str) -> dict[str, str]:
    """`xdotool ... --shell` output, KEY=VALUE per line, as a dict."""
    return dict(line.split("=", 1) for line in output.splitlines() if "=" in line)


def chord(key: str, command: bool = False, shift: bool = False) -> str:
    """The xdotool key name for a key the actions press. Command is Control here; Command-[ and
    Command-] (back and forward) are Alt-Left and Alt-Right, as in every Linux browser, and
    Command-Up and Command-Down are Ctrl-Home and Ctrl-End."""
    name = COMMAND_CHORDS.get(key, f"ctrl+{KEYS.get(key, key)}") if command else KEYS.get(key, key)
    return f"shift+{name}" if shift else name


def click_args(clicks: int = 1, right: bool = False) -> list[str]:
    """xdotool's arguments for a click, a double click, or a right click."""
    return ["click", *(["--repeat", str(clicks)] if clicks > 1 else []), "3" if right else "1"]


def wheel_clicks(lines: int) -> tuple[str, int]:
    """The wheel button and the number of notches that scroll `lines` lines; positive scrolls up."""
    return ("4" if lines > 0 else "5"), max(1, round(abs(lines) / LINES_PER_NOTCH))


def app_matches(app: str, wm_class: str) -> bool:
    """Whether a window's class is the app a caller named: the class itself, or a known browser by
    its product name. Exact and case-blind, never by window title."""
    wanted = BROWSERS.get(app, app).lower()
    return wm_class.strip().lower() in {app.strip().lower(), wanted}


def display_name(wm_class: str) -> str:
    """The name to report for a window class: a known browser by its product name."""
    return next((name for name, cls in BROWSERS.items() if cls == wm_class.strip().lower()), wm_class)


# ------------------------------------------------------------------ the escape hatch


def mouse_location() -> tuple[float, float]:
    where = shell_values(xdotool("getmouselocation", "--shell"))
    return float(where["X"]), float(where["Y"])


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
    return False


def accessibility_trusted() -> bool:
    """X11 has no permission gate on synthetic input; what is needed is xdotool and a display."""
    try:
        mouse_location()
    except (OSError, subprocess.SubprocessError, KeyError, ValueError):
        return False
    return True


# ------------------------------------------------------------------ input


def landed(target: tuple[int, int], actual: tuple[float, float]) -> bool:
    return abs(actual[0] - target[0]) <= CLICK_TOLERANCE_PX and abs(actual[1] - target[1]) <= CLICK_TOLERANCE_PX


def click_at(point: tuple[float, float], clicks: int = 1, right: bool = False) -> None:
    """Move, read back where the cursor landed, then click there, once or more, with either button;
    nothing is pressed when the cursor did not get there."""
    target = (round(point[0]), round(point[1]))
    xdotool("mousemove", "--sync", str(target[0]), str(target[1]))
    time.sleep(EVENT_GAP)
    actual = mouse_location()
    if not landed(target, actual):
        raise Missed(f"the cursor went to {actual}, not {target}")
    xdotool(*click_args(clicks, right))


def press(key: str, command: bool = False, shift: bool = False) -> None:
    xdotool("key", "--clearmodifiers", chord(key, command, shift))


def type_text(text: str) -> None:
    xdotool("type", "--clearmodifiers", "--delay", "8", "--", text)


def clear_field() -> None:
    press("a", command=True)
    press("delete")


def scroll(lines: int) -> None:
    """Scroll events go to the view under the cursor, so park it over the frontmost window first."""
    bounds = frontmost_window_bounds()
    if bounds is not None:
        x, y, w, h = bounds
        xdotool("mousemove", "--sync", str(round(x + w / 2)), str(round(y + h / 2)))
    button, notches = wheel_clicks(lines)
    xdotool("click", "--repeat", str(notches), button)


# ------------------------------------------------------------------ apps and windows


def _active_window() -> str:
    """The focused top-level window's id, or "" when none is: the last window just closed."""
    try:
        return xdotool("getactivewindow")
    except subprocess.SubprocessError:
        return ""


def _window_class(window: str) -> str:
    try:
        return wm_class(xprop("-id", window, "WM_CLASS"))
    except subprocess.SubprocessError:
        return ""


def _window_pid(window: str) -> int:
    try:
        return int(xdotool("getwindowpid", window))
    except (subprocess.SubprocessError, ValueError):
        return 0


def frontmost_app_and_pid() -> tuple[str, int]:
    window = _active_window()
    if not window:
        return "", 0
    return display_name(_window_class(window)), _window_pid(window)


def frontmost_app() -> str:
    return frontmost_app_and_pid()[0]


def _windows_of(app: str) -> list[str]:
    try:
        found = xdotool("search", "--onlyvisible", "--name", ".").split()
    except subprocess.CalledProcessError:
        return []
    return [w for w in found if app_matches(app, _window_class(w))]


def _bring_forward(window: str, timeout: float) -> bool:
    with suppress(subprocess.SubprocessError):
        xdotool("windowactivate", "--sync", window)
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if _active_window() == window:
            return True
        time.sleep(0.1)
    return _active_window() == window


def activate(app: str, timeout: float = 3.0) -> bool:
    found = _windows_of(app)
    return bool(found) and _bring_forward(found[-1], timeout)


def windows() -> list[tuple[str, str]]:
    """(key, description) for switch_app: the titled windows other than the frontmost one."""
    front = _active_window()
    try:
        found = [w for w in xdotool("search", "--onlyvisible", "--name", ".").split() if w != front]
    except subprocess.CalledProcessError:
        return []
    out = []
    for window in found[-MAX_WINDOWS:]:
        with suppress(subprocess.SubprocessError):
            title = xdotool("getwindowname", window)
            if title:
                out.append((f"{WINDOW_KEY}{window}", f"the {title!r} window ({display_name(_window_class(window))})"))
    return out


def switch_to(key: str, timeout: float = 3.0) -> bool:
    check_abort()
    window = key.removeprefix(WINDOW_KEY)
    return key.startswith(WINDOW_KEY) and window.isdigit() and _bring_forward(window, timeout)


def installed_apps() -> list[tuple[str, bool]]:
    """None: listing what X11 can start means reading desktop entries, and switch_app already reaches
    every open window."""
    return []


def app_windows(pid: int) -> list[WindowRef]:
    """None: switch_app already lists every titled window behind the front one, this app's own among them."""
    return []


def raise_window(ref) -> bool:
    """focus_window is never offered here (see `app_windows`)."""
    return False


def menu_items(pid: int) -> list[MenuItem]:
    """None: a menu's commands are read only through macOS's menu bar."""
    return []


def open_url(browser: str, url: str) -> bool:
    command = shutil.which(BROWSERS.get(browser, browser.lower()))
    subprocess.Popen([command, url] if command else ["xdg-open", url], start_new_session=True)
    end = time.monotonic() + 10
    while not _windows_of(browser) and time.monotonic() < end:
        sleep_watching(0.25)
    return activate(browser)


def browser_url(browser: str) -> str | None:
    """The address bar's text, read through AT-SPI; None without it."""
    api = _atspi()
    if api is None:
        return None
    for app in api.apps():
        if not app_matches(browser, api.name(app)):
            continue
        for node in _bounded(api, app, FOCUS_SEARCH_CAP):
            if api.role(node) == "entry" and "address" in api.name(node).lower():
                return api.text(node) or None
    return None


def open_path(path: Path, as_text: bool = False) -> None:
    subprocess.Popen(["xdg-open", str(path)], start_new_session=True)


def frontmost_window_bounds(pid: int | None = None) -> tuple[float, float, float, float] | None:
    window = _active_window()
    if not window or (pid is not None and _window_pid(window) != pid):
        return None
    try:
        geometry = shell_values(xdotool("getwindowgeometry", "--shell", window))
    except subprocess.SubprocessError:
        return None
    x, y, w, h = (float(geometry[k]) for k in ("X", "Y", "WIDTH", "HEIGHT"))
    if w > MIN_WINDOW_SIDE_PT and h > MIN_WINDOW_SIDE_PT:
        return x, y, w, h
    return None


# ------------------------------------------------------------------ capture, OCR, and accessibility


def screenshot() -> Image.Image:
    return ImageGrab.grab().convert("RGB")


def display_scale(image: Image.Image) -> float:
    return 1.0


def recognize_text(image: Image.Image) -> list[tuple[str, float, tuple[float, float, float, float]]]:
    from . import ocr_rapid

    return ocr_rapid.recognize_text(image)


@functools.cache
def _atspi():
    """The AT-SPI bridge, or None where PyGObject or the Atspi typelib is missing."""
    try:
        from .osworld.light_walk import AtspiApi

        return AtspiApi()
    except (ImportError, ValueError):
        return None


def _bounded(api, root, cap: int):
    """Nodes under `root`, breadth first, at most `cap` of them."""
    queue, seen = [root], 0
    while queue and seen < cap:
        node = queue.pop(0)
        seen += 1
        yield node
        with suppress(Exception):
            queue.extend(api.children(node))


def _app_of(api, pid: int):
    return next((app for app in api.apps() if app.get_process_id() == pid), None)


def role_of(api, node) -> str:
    """The AX name for a node. AT-SPI 2.4x names a push button `button` and an entry `text`, where
    OSWorld's older tree says `push-button` and `entry`; an editable text is a field either way."""
    tag, states = api.role(node).replace(" ", "-"), api.states(node)
    if tag in ("entry", "text") and "editable" in states:
        return "AXTextArea" if "multi_line" in states else "AXTextField"
    return ax_role(ATSPI_ALIASES.get(tag, tag))


def frame_of(api, node, origin: tuple[float, float]) -> Frame | None:
    """A node's frame on the screen: its place in its window plus the window's origin. GTK 3
    under some X servers reports every screen position as 0,0 while its window positions hold."""
    if node.get_component_iface() is None:
        return None
    box = api.atspi.Component.get_extents(node, api.atspi.CoordType.WINDOW)
    return (origin[0] + box.x, origin[1] + box.y, float(box.width), float(box.height))


def _origin() -> tuple[float, float]:
    bounds = frontmost_window_bounds()
    return (bounds[0], bounds[1]) if bounds else (0.0, 0.0)


def _attrs(api, origin: tuple[float, float], node) -> AxAttrs:
    return AxAttrs(role_of(api, node), api.name(node).strip(), frame_of(api, node, origin))


def _actions(api, node) -> list[str]:
    return [AX_PRESS] if any(name in PRESS_ACTIONS for name in api.actions(node)) else []


def security_prompt() -> str | None:
    return None


def focused_field() -> Field | None:
    api = _atspi()
    if api is None:
        return None
    _, pid = frontmost_app_and_pid()
    app = _app_of(api, pid)
    if app is None:
        return None
    node = next((n for n in _bounded(api, app, FOCUS_SEARCH_CAP) if "focused" in api.states(n)), None)
    if node is None:
        return None
    frame: Frame = frame_of(api, node, _origin()) or (0.0, 0.0, 0.0, 0.0)
    return Field(
        role=role_of(api, node),
        label=api.name(node).strip(),
        placeholder=api.attributes(node).get("placeholder-text", ""),
        value=api.text(node) or "",
        x=float(frame[0]),
        y=float(frame[1]),
        w=float(frame[2]),
        h=float(frame[3]),
        ref=node,
    )


def actionable_elements(
    pid: int, display_w_pt: float, display_h_pt: float, nameless: bool = False
) -> tuple[list[AxNode], list[AxNode], bool]:
    """Labelled controls of the frontmost app's active window, and its pressable off-screen ones;
    with `nameless`, the unlabelled icon controls too. Nothing without AT-SPI, or when the app
    exposes no tree."""
    api = _atspi()
    app = _app_of(api, pid) if api is not None else None
    if api is None or app is None:
        return [], [], False
    tops = list(api.children(app))
    root = next((w for w in tops if "active" in api.states(w)), tops[0] if tops else app)
    return walk_actionable(
        root,
        api.children,
        functools.partial(_attrs, api, _origin()),
        functools.partial(_actions, api),
        display_w_pt,
        display_h_pt,
        nameless=nameless,
    )


# ------------------------------------------------------------------ acting on an element


def ax_press(ref) -> bool:
    api = _atspi()
    if api is None:
        return False
    names = api.actions(ref)
    index = next((i for i, name in enumerate(names) if name in PRESS_ACTIONS), None)
    try:
        return index is not None and bool(api.atspi.Action.do_action(ref, index))
    except Exception:
        return False


def ax_focus(ref) -> bool:
    api = _atspi()
    try:
        return api is not None and bool(api.atspi.Component.grab_focus(ref))
    except Exception:
        return False


def ax_set_value(ref, text: str) -> bool:
    api = _atspi()
    try:
        return (
            api is not None
            and ref.get_editable_text_iface() is not None
            and bool(api.atspi.EditableText.set_text_contents(ref, text))
        )
    except Exception:
        return False


def ax_value(ref) -> str | None:
    api = _atspi()
    try:
        return api.text(ref) if api is not None else None
    except Exception:
        return None
