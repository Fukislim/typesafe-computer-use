"""Keep code under test off the real machine: every call that would move the pointer, press a key,
run AppleScript, capture the screen, listen to the microphone or the keyboard, speak, open a file,
start or raise an app or a window, start a process or reach another app refuses.

The test suite installs it around every test; the loop eval installs it around every simulated
run, so a seam the simulation forgot to replace fails instead of taking over the computer.
"""

from __future__ import annotations

import contextlib
import importlib
import ipaddress
import os
import socket
import subprocess
from collections.abc import Generator
from typing import Any, Protocol

from ..browser import cdp


class Patcher(Protocol):
    def setattr(self, target: Any, name: str, value: Any) -> None: ...


class Patch:
    """`setattr` and `setitem` that `undo` restores, for use outside pytest's monkeypatch."""

    def __init__(self) -> None:
        self._undo: list = []

    def setattr(self, target: Any, name: str, value: Any) -> None:
        old = getattr(target, name)
        self._undo.append(lambda: setattr(target, name, old))
        setattr(target, name, value)

    def setitem(self, mapping: Any, key: Any, value: Any) -> None:
        missing = key not in mapping
        old = mapping.get(key)
        self._undo.append(lambda: mapping.pop(key) if missing else mapping.__setitem__(key, old))
        mapping[key] = value

    def undo(self) -> None:
        while self._undo:
            self._undo.pop()()


@contextlib.contextmanager
def patched() -> Generator[Patch]:
    patch = Patch()
    try:
        yield patch
    finally:
        patch.undo()


def refuse(what: str):
    def call(*args, **kwargs):
        raise RuntimeError(f"code under test reached the real machine through {what}; replace it first")

    return call


def _adapter(name: str):
    """A platform adapter, or None where its platform's packages are missing: then it cannot
    reach the machine either."""
    try:
        return importlib.import_module(f"{__name__.rsplit('.', 2)[0]}.{name}")
    except ImportError:
        return None


def refuse_real_machine(patch: Patcher, *, network: bool = False) -> None:
    """Refuse every call that reaches the computer. With `network` false, sockets also reach only
    this machine's loopback address."""
    if macos := _adapter("macos"):
        for name in ("_post", "osascript", "screenshot", "open_path", "_launch", "raise_window", "_running_apps"):
            patch.setattr(macos, name, refuse(f"macos.{name}"))
        patch.setattr(macos, "mouse_location", lambda: (500.0, 500.0))
        for name in ("AXUIElementPerformAction", "AXUIElementSetAttributeValue"):
            with contextlib.suppress(AttributeError, RuntimeError):
                patch.setattr(macos.AS, name, refuse(f"ApplicationServices.{name}"))
    if windows := _adapter("windows"):
        for name in (
            "_send",
            "_move",
            "screenshot",
            "activate",
            "switch_to",
            "open_url",
            "open_path",
            "ax_press",
            "ax_focus",
            "ax_set_value",
            "raise_window",
        ):
            patch.setattr(windows, name, refuse(f"windows.{name}"))
        patch.setattr(windows, "mouse_location", lambda: (500.0, 500.0))
    if linux := _adapter("linux"):
        for name in ("xdotool", "xprop", "screenshot", "open_url", "open_path", "_atspi", "raise_window"):
            patch.setattr(linux, name, refuse(f"linux.{name}"))
        patch.setattr(linux, "mouse_location", lambda: (500.0, 500.0))
    if voice := _adapter("voice_macos"):
        for name in ("_tap", "_ensure_microphone", "_ensure_speech", "listen_utterance", "speak", "beep"):
            patch.setattr(voice, name, refuse(f"voice_macos.{name}"))
    patch.setattr(subprocess, "Popen", refuse("subprocess.Popen"))
    for name in ("system", "posix_spawn", "posix_spawnp"):
        if hasattr(os, name):
            patch.setattr(os, name, refuse(f"os.{name}"))
    patch.setattr(cdp, "find_chrome", refuse("cdp.find_chrome"))
    patch.setattr(cdp, "_get_json", refuse("the CDP HTTP endpoint"))
    patch.setattr(cdp.websocket, "create_connection", refuse("a CDP websocket"))
    if not network:
        loopback_only(patch)


def is_loopback(host: object) -> bool:
    if host == "localhost":
        return True
    try:
        return ipaddress.ip_address(str(host).split("%")[0]).is_loopback
    except ValueError:
        return False


def loopback_only(patch: Patcher) -> None:
    """Sockets reach this machine's loopback address and nothing else. A name other than localhost
    is not even looked up."""
    real_connect, real_connect_ex, real_getaddrinfo = socket.socket.connect, socket.socket.connect_ex, socket.getaddrinfo

    def remote(sock: socket.socket, address: Any) -> bool:
        return sock.family in (socket.AF_INET, socket.AF_INET6) and not is_loopback(address[0])

    def connect(sock, address):
        if remote(sock, address):
            refuse(f"a connection to {address!r}")()
        return real_connect(sock, address)

    def connect_ex(sock, address):
        if remote(sock, address):
            refuse(f"a connection to {address!r}")()
        return real_connect_ex(sock, address)

    def getaddrinfo(host, *args, **kwargs):
        if host is not None and not is_loopback(host.decode() if isinstance(host, bytes) else host):
            refuse(f"a lookup of {host!r}")()
        return real_getaddrinfo(host, *args, **kwargs)

    patch.setattr(socket.socket, "connect", connect)
    patch.setattr(socket.socket, "connect_ex", connect_ex)
    patch.setattr(socket, "getaddrinfo", getaddrinfo)
