"""Run a goal in a headless Chrome of its own, through the DOM: no screen, no OCR, no permissions.

    scripts/sandbox up
    scripts/sandbox run python examples/headless_in_the_sandbox.py https://example.com "open the more information link"

The decision server must be reachable from where this runs; inside the sandbox, the host's
loopback is host.docker.internal. The Chrome profile is a throwaway one, never your own.
"""

from __future__ import annotations

import argparse

from typesafe_computer_use import SystemOne, printer
from typesafe_computer_use.browser import Chrome, run_goal


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("url")
    parser.add_argument("goal")
    parser.add_argument("--server", default="http://host.docker.internal:9931")
    args = parser.parse_args()

    decider = SystemOne(args.server)
    with Chrome() as chrome, chrome.attach() as session:
        result = run_goal(session, decider, args.goal, start_url=args.url, on_event=printer)
    print(f"{result.outcome} at {result.url_after} after {len(result.steps)} steps")


if __name__ == "__main__":
    main()
