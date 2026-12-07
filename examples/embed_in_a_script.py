"""Drive this Mac toward a goal from your own script, with a System One decision server you run.

    uv run python examples/embed_in_a_script.py --act "open the pricing page"

Without --act the first decision is made and reported, and nothing on the machine is touched.
"""

from __future__ import annotations

import argparse

from typesafe_computer_use import Session, SystemOne, printer


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("goal")
    parser.add_argument("--act", action="store_true")
    parser.add_argument("--server", default="http://127.0.0.1:9931")
    args = parser.parse_args()

    session = Session(SystemOne(args.server), on_event=printer)
    result = session.run(args.goal, act=args.act, steps=15)
    print(f"{result.outcome}: {result.actions}; every capture is in {result.folder}")


if __name__ == "__main__":
    main()
