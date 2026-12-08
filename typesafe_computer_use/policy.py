"""What a run may do: the apps it may act in, the sites it may open or act on, the actions it never
takes, how many steps and seconds it gets, and when it stops letting any run act.

`Policy()` allows nothing, so a run under it only looks: the host names everything a run may
touch. Anything outside the lists goes to `confirm` when there is one, and is refused when there
is not. A refusal is a line in the history like any other, so the decision model reads it and
moves on. The top-left-corner abort and the password-field guard hold under every policy.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from datetime import datetime
from urllib.parse import urlparse

TOUCHES_NOTHING = frozenset({"wait"})
URL = re.compile(r"\b(?:https?://|www\.)[^\s\"'<>]+", re.IGNORECASE)


@dataclass(frozen=True)
class Policy:
    """`apps` and `domains` list where a run may act; None allows all, and a domain allows its
    subdomains. `refused` action kinds are never carried out, confirmed or not. `confirm` is asked
    about anything outside the lists, and True lets it through. From `expires` on, a run stops
    before its next step: a host left running unattended stops acting on its own."""

    apps: frozenset[str] | None = frozenset()
    domains: frozenset[str] | None = frozenset()
    refused: frozenset[str] = frozenset()
    max_steps: int | None = None
    max_seconds: float | None = None
    confirm: Callable[[str], bool] | None = None
    expires: datetime | None = None

    @classmethod
    def allowing(
        cls, *, apps: Iterable[str] | None = (), domains: Iterable[str] | None = (), refused: Iterable[str] = (), **rest
    ) -> Policy:
        """A policy from plain lists; None for `apps` or `domains` allows all of them."""
        return cls(
            apps=None if apps is None else frozenset(apps),
            domains=None if domains is None else frozenset(d.lower().removeprefix("www.") for d in domains),
            refused=frozenset(refused),
            **rest,
        )

    @classmethod
    def anything(cls) -> Policy:
        """Every app, every site, every action: what the `clicker` command runs under."""
        return cls(apps=None, domains=None)

    def expired(self) -> bool:
        return self.expires is not None and datetime.now(self.expires.tzinfo) >= self.expires

    def refusal(self, what: str, *, kind: str, app: str | None = None, url: str | None = None) -> str | None:
        """Why `what` may not happen, or None when it may."""
        if kind in TOUCHES_NOTHING:
            return None
        if kind in self.refused:
            return f"{kind} is refused"
        outside = []
        if app and self.apps is not None and app not in self.apps:
            outside.append(f"the app {app!r}")
        if url and not self.allows_url(url):
            outside.append(f"the site {_host(url) or url!r}")
        return self._unless_confirmed(what, outside)

    def text_refusal(self, text: str) -> str | None:
        """Why the writer's `text` may not be typed: it names a site outside the policy."""
        outside = [f"the site {_host(u)!r}" for u in URL.findall(text) if not self.allows_url(u)]
        return self._unless_confirmed(f"typing {text!r}", outside)

    def allows_url(self, url: str) -> bool:
        if self.domains is None:
            return True
        host = _host(url)
        return any(host == d or host.endswith(f".{d}") for d in self.domains)

    def _unless_confirmed(self, what: str, outside: list[str]) -> str | None:
        if not outside:
            return None
        reason = f"{' and '.join(outside)} {'are' if len(outside) > 1 else 'is'} outside the policy"
        if self.confirm is not None and self.confirm(f"{what}: {reason}"):
            return None
        return reason


def _host(url: str) -> str:
    return (urlparse(url if "://" in url else f"http://{url}").hostname or "").removeprefix("www.")
