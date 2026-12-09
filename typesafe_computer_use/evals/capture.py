"""Real pages for the decision set: snapshot them with the browser backend, then label goals by hand.

    scripts/sandbox run python -m typesafe_computer_use.evals.capture snapshot evals/captures URL...
    uv run python -m typesafe_computer_use.evals.capture build evals/captures evals/datasets/v0

`snapshot` runs where Chrome may run (the sandbox container, never this machine's screen) and
saves each page as the backend perceived it. `build` reads `tasks.json` beside the snapshots: a
goal and the right moves per page, with `click:<element name>`, `type_text:<element name>` or an
action kind, `|` between equally right moves. A name ending in `*` matches by prefix. The request
in each record is captured from the real `browser.decide.decide`, so it is what the browser loop
sends.
"""

from __future__ import annotations

import argparse
import dataclasses
import json
import re
from pathlib import Path

from ..browser.decide import decide as decide_browser
from ..browser.perceive import Element, Page, TextBlock
from . import generate


def slug(url: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", url.lower().split("://", 1)[-1]).strip("-")[:60]


def snapshot(out: Path, urls: list[str]) -> None:
    from ..browser import act
    from ..browser.cdp import Chrome
    from ..browser.perceive import perceive

    out.mkdir(parents=True, exist_ok=True)
    with Chrome() as chrome, chrome.attach() as session:
        for url in urls:
            try:
                act.navigate(session, url)
                act.wait_for_load(session)
                page = perceive(session)
            except Exception as e:
                print(f"skip {url}: {type(e).__name__}: {e}")
                continue
            (out / f"{slug(url)}.json").write_text(
                json.dumps(dataclasses.asdict(page), ensure_ascii=False, indent=1), encoding="utf-8"
            )
            print(f"{slug(url)}: {len(page.items)} elements, {len(page.text)} text blocks")


def load_page(path: Path) -> Page:
    data = json.loads(path.read_text(encoding="utf-8"))
    data["items"] = [Element(**it) for it in data["items"]]
    data["text"] = [TextBlock(**tb) for tb in data.get("text", [])]
    return Page(**data)


def gold_for(task: dict, page: Page) -> dict[str, list[str]]:
    kinds, elements = [], []
    for move in task["gold"].split("|"):
        kind, _, name = move.partition(":")
        if name:
            prefix = name.removesuffix("*")
            matches = [str(e.index) for e in page.items if e.name == name or (name.endswith("*") and e.name.startswith(prefix))]
            if not matches:
                raise ValueError(f"{task['page']}: no element is named {name!r}")
            elements += matches
        kinds.append(kind)
    return {"kind": sorted(set(kinds))} | ({"element": sorted(set(elements), key=int)} if elements else {})


def records(captures: Path) -> list[dict]:
    tasks = json.loads((captures / "tasks.json").read_text(encoding="utf-8"))
    found: list[dict] = []
    for i, task in enumerate(tasks):
        page = load_page(captures / f"{task['page']}.json")
        recorder = generate.Recorder()
        decide_browser(recorder, task["goal"], page, [], can_write=True)
        gold = gold_for(task, page)
        offered = recorder.request["questions"]["kind"]["criteria"]
        if missing := [k for k in gold["kind"] if k not in offered]:
            raise ValueError(f"{task['page']}: gold kind {missing} is not offered")
        found.append(
            {
                "id": f"captured/{task['page']}/{i:03d}",
                "backend": "browser",
                "source": "captured",
                "request": recorder.request,
                "gold": gold,
                "meta": {"scenario": f"captured/{task['page']}", "options": len(page.items), "injected": False},
            }
        )
    return found


def build(captures: Path, out: Path) -> dict[str, int]:
    found = records(captures)
    counts = {}
    for split in ("dev", "test"):
        chosen = [r for r in found if generate.split_of(r["meta"]["scenario"]) == split]
        (out / f"captured-{split}.jsonl").write_text(
            "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in chosen), encoding="utf-8"
        )
        counts[split] = len(chosen)
    return counts


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(prog="python -m typesafe_computer_use.evals.capture")
    sub = parser.add_subparsers(dest="command", required=True)
    snap = sub.add_parser("snapshot")
    snap.add_argument("out", type=Path)
    snap.add_argument("urls", nargs="+")
    make = sub.add_parser("build")
    make.add_argument("captures", type=Path)
    make.add_argument("out", type=Path)
    args = parser.parse_args(argv)
    if args.command == "snapshot":
        snapshot(args.out, args.urls)
    else:
        print(build(args.captures, args.out))


if __name__ == "__main__":
    main()
