"""`clicker-eval`: run a decision model over the decision set, and compare the models that ran.

    CLICKER_DECIDER=systemone CLICKER_DECIDER_BASE_URL=http://127.0.0.1:9931 \\
        clicker-eval run d1-2b --split dev
    clicker-eval report

`loop NAME` runs the real step loop on the loop eval's simulated tasks (see evals/tasks.py);
`--record` keeps the replies so CI can replay them.

`run` writes one prediction per record to evals/results/<name>/<split>.jsonl and never touches
the screen. It keeps answers already in that file and asks only for records without one (or with
a failed request); `--fresh` asks for all of them again. `report` fits each model's stop threshold
on dev, scores test, and writes evals/results/summary.json and evals/results/README.md.
`teachers` merges several models' predictions into one soft target per gold question.
"""

from __future__ import annotations

import argparse
import json
import statistics
import sys
from pathlib import Path

from .. import config, deciders
from . import harness, loop

DATA = Path("evals/datasets/v0")
RESULTS = Path("evals/results")
REPLAYS = Path("evals/replays")
SHUFFLE_SEED = 7
GATE_MARGIN = 0.02
GATE_COVERAGE = 0.8


def records(data: Path, split: str, limit: int | None = None) -> list[dict]:
    found = harness.load(sorted(data.glob(f"*-{split}.jsonl")))
    if not found:
        sys.exit(f"no records in {data}/*-{split}.jsonl")
    return found[:limit] if limit else found


def write_jsonl(path: Path, rows: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows), encoding="utf-8")


def cmd_run(args: argparse.Namespace) -> None:
    config.load_dotenv(Path.cwd() / ".env")
    try:
        decider = deciders.from_env()
    except deciders.ConfigError as e:
        sys.exit(str(e))
    chosen = records(args.data, args.split, args.limit)
    shuffle = SHUFFLE_SEED if args.shuffled else None
    name = f"{args.split}-shuffled" if args.shuffled else args.split
    out = args.results / args.name / f"{name}.jsonl"
    ids = {r["id"] for r in chosen}
    kept = [p for p in harness.load([out]) if p["id"] in ids and "error" not in p] if out.exists() and not args.fresh else []
    done = {p["id"] for p in kept}
    todo = [r for r in chosen if r["id"] not in done]

    write_jsonl(out, kept)

    def progress(count: int, prediction: dict) -> None:
        with out.open("a", encoding="utf-8") as f:
            f.write(json.dumps(prediction, ensure_ascii=False) + "\n")
        if count % 25 == 0 or count == len(todo):
            print(f"\r{args.name} {name}: {count}/{len(todo)}", end="", flush=True, file=sys.stderr)

    predictions = kept + harness.run(decider, todo, workers=args.workers, shuffle=shuffle, progress=progress)
    print(file=sys.stderr)
    write_jsonl(out, predictions)
    errors = sum("error" in p for p in predictions)
    scored = harness.score_all(chosen, predictions)
    print(f"{out}: accuracy {statistics.fmean(s.correct for s in scored):.3f}, {errors} errors")


def cmd_loop(args: argparse.Namespace) -> None:
    config.load_dotenv(Path.cwd() / ".env")
    try:
        decider = deciders.from_env()
    except deciders.ConfigError as e:
        sys.exit(str(e))
    recording = loop.Recording(decider)
    results = []
    for i, task in enumerate(loop.TASKS, 1):
        results.append(loop.run_task(task, recording, network=True))
        print(f"\r{args.name} loop: {i}/{len(loop.TASKS)}", end="", flush=True, file=sys.stderr)
    print(file=sys.stderr)
    write_jsonl(args.results / args.name / "loop.jsonl", results)
    if args.record:
        loop.write_replay(args.replays / f"{args.name}.json", recording, results)
    print(json.dumps(loop.summary(results)))


def model_report(data: Path, folder: Path) -> dict | None:
    dev_file, test_file = folder / "dev.jsonl", folder / "test.jsonl"
    if not (dev_file.exists() and test_file.exists()):
        return None
    dev, test = records(data, "dev"), records(data, "test")
    dev_predictions, test_predictions = harness.load([dev_file]), harness.load([test_file])
    threshold = harness.fit_threshold(harness.score_all(dev, dev_predictions))
    temperature = harness.fit_temperature(dev, dev_predictions)
    scored = harness.score_all(test, test_predictions)
    report = {"name": folder.name, "temperature": temperature, **harness.summary(scored, threshold)}
    report["ece_tempered"] = round(harness.ece(harness.score_all(test, test_predictions, temperature)), 3)
    shuffled_file = folder / "test-shuffled.jsonl"
    if shuffled_file.exists():
        again = harness.score_all(test, harness.load([shuffled_file]))
        report["accuracy_shuffled"] = round(statistics.fmean(s.correct for s in again), 3)
        first = {p["id"]: p for p in test_predictions}
        same = [
            first[p["id"]].get("answers", {}).get("kind", {}).get("choice") == p.get("answers", {}).get("kind", {}).get("choice")
            for p in harness.load([shuffled_file])
            if p["id"] in first
        ]
        report["kind_agreement_shuffled"] = round(statistics.fmean(same), 3) if same else None
    loop_file = folder / "loop.jsonl"
    if loop_file.exists():
        report["loop"] = loop.summary(harness.load([loop_file]))
    report |= cost(test_predictions, folder / "model.json")
    report["_scored"] = scored
    return report


def cost(predictions: list[dict], model_file: Path) -> dict:
    """Mean input tokens per test decision as the model counted them, and with a price in the
    folder's model.json (`input_usd_per_million`) what a thousand decisions cost at list price."""
    counted = [p["input_tokens"] for p in predictions if p.get("input_tokens")]
    tokens = round(statistics.fmean(counted)) if counted else None
    model = json.loads(model_file.read_text()) if model_file.exists() else {}
    price = model.get("input_usd_per_million")
    usd = round(tokens * price / 1000, 3) if tokens and price is not None else None
    return {"model": model, "input_tokens_mean": tokens, "usd_per_1000_decisions": usd}


def gate(model: dict, reference: dict) -> dict:
    """A model passes when the upper end of the 95% interval on its error among acted-on decisions,
    minus the reference's, is at most `GATE_MARGIN`, and its coverage is at least `GATE_COVERAGE` of
    the reference's."""

    errors = harness.bootstrap(
        model["_scored"],
        reference["_scored"],
        lambda scored: harness.selective(scored, model["threshold"])[1],
        lambda scored: harness.selective(scored, reference["threshold"])[1],
    )
    passes = errors[2] <= GATE_MARGIN and model["coverage"] >= GATE_COVERAGE * reference["coverage"]
    return {
        "error_difference": errors[0],
        "interval": [errors[1], errors[2]],
        "coverage_ratio": round(model["coverage"] / reference["coverage"], 3) if reference["coverage"] else None,
        "passes": passes,
    }


def _loop_cell(report: dict, key: str) -> str:
    result = report.get("loop")
    return f"{result[key]}/{result['tasks']}" if result else "-"


def markdown(reports: list[dict], reference: str) -> str:
    lines = [
        "# Decision model results",
        "",
        "Generated by `clicker-eval report` from the predictions in this folder; see docs/evals.md for what each column means.",
        f"Threshold fitted on dev for at most {harness.TARGET_ERROR:.0%} error among acted-on decisions; every other number is on test.",
        f"Reference for the gate: `{reference}`.",
        "",
        "| model | n | accuracy | threshold | coverage | error when acting | AURC | ECE (raw / tempered) | injected | shuffled | p50 s | "
        "loop solved | false done | tokens | $ / 1k | gate |",
        "|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|",
    ]
    for r in reports:
        g = r.get("gate")
        verdict = "reference" if r["name"] == reference else ("pass" if g and g["passes"] else "fail")
        lines.append(
            f"| {r['name']} | {r['n']} | {r['accuracy']:.3f} | {r['threshold']:.3f} | {r['coverage']:.3f} | {r['selective_error']:.3f} | "
            f"{r['aurc']:.3f} | {r['ece']:.3f} / {r['ece_tempered']:.3f} | {r['injected_accuracy'] if r['injected_accuracy'] is not None else '-'} | "
            f"{r.get('accuracy_shuffled', '-')} | {r['seconds_p50']} | "
            f"{_loop_cell(r, 'solved')} | {_loop_cell(r, 'false_done')} | {r['input_tokens_mean'] or '-'} | "
            f"{'-' if r['usd_per_1000_decisions'] is None else r['usd_per_1000_decisions']} | {verdict} |"
        )
    lines += [
        "",
        "Accuracy by options on screen:",
        "",
        "| model | " + " | ".join(f"≤{b}" for b in harness.BUCKETS) + " |",
        "|---|" + "---|" * len(harness.BUCKETS),
    ]
    for r in reports:
        lines.append(f"| {r['name']} | " + " | ".join(str(r["by_options"].get(str(b), "-")) for b in harness.BUCKETS) + " |")
    lines += ["", "Accuracy per question:", "", "| model | kind | item | site | ok |", "|---|---|---|---|---|"]
    for r in reports:
        q = r["by_question"]
        lines.append(f"| {r['name']} | {q.get('kind', '-')} | {q.get('item', '-')} | {q.get('site', '-')} | {q.get('ok', '-')} |")
    return "\n".join(lines) + "\n"


def cmd_report(args: argparse.Namespace) -> None:
    reports = [r for folder in sorted(p for p in args.results.iterdir() if p.is_dir()) if (r := model_report(args.data, folder))]
    if not reports:
        sys.exit(f"no model in {args.results} has both dev.jsonl and test.jsonl")
    reference = args.reference or min(reports, key=lambda r: r["aurc"])["name"]
    ref = next(r for r in reports if r["name"] == reference)
    for r in reports:
        if r is not ref:
            r["gate"] = gate(r, ref)
    reports.sort(key=lambda r: r["aurc"])
    public = [{k: v for k, v in r.items() if k != "_scored"} for r in reports]
    (args.results / "summary.json").write_text(
        json.dumps({"reference": reference, "models": public}, indent=2) + "\n", encoding="utf-8"
    )
    (args.results / "README.md").write_text(markdown(reports, reference), encoding="utf-8")
    print(markdown(reports, reference))


def cmd_teachers(args: argparse.Namespace) -> None:
    chosen = records(args.data, args.split)
    by_model = {}
    for name in args.models:
        path = args.results / name / f"{args.split}.jsonl"
        if not path.exists():
            sys.exit(f"no predictions in {path}")
        by_model[name] = {p["id"]: p for p in harness.load([path])}
    rows, taught = [], 0
    for record in chosen:
        predictions = {name: found[record["id"]] for name, found in by_model.items() if record["id"] in found}
        targets = harness.soft_targets(record, predictions)
        taught += any(t["from"] for t in targets.values())
        rows.append(
            {
                **{k: record[k] for k in ("id", "source", "meta", "request", "gold")},
                "split": args.split,
                "answers": {name: p.get("answers") for name, p in predictions.items()},
                "correct": {name: harness.score(record, p).correct for name, p in predictions.items()},
                "targets": targets,
            }
        )
    write_jsonl(args.out, rows)
    print(f"{args.out}: {len(rows)} records, {taught} with a target from at least one model")


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(prog="clicker-eval", description="Score decision models on recorded decisions.")
    parser.add_argument("--data", type=Path, default=DATA)
    parser.add_argument("--results", type=Path, default=RESULTS)
    parser.add_argument("--replays", type=Path, default=REPLAYS)
    sub = parser.add_subparsers(dest="command", required=True)
    run = sub.add_parser("run", help="run the configured decision model (CLICKER_DECIDER) over one split")
    run.add_argument("name", help="the model's name: results go to <results>/<name>/")
    run.add_argument("--split", choices=("dev", "test", "train"), required=True)
    run.add_argument("--shuffled", action="store_true", help="every question's options in another order")
    run.add_argument("--workers", type=int, default=1, help="requests in flight at once")
    run.add_argument("--limit", type=int, help="only the first N records")
    run.add_argument("--fresh", action="store_true", help="answer every record again instead of keeping earlier answers")
    run.set_defaults(func=cmd_run)
    loop_cmd = sub.add_parser("loop", help="run the configured decision model through the loop eval's simulated tasks")
    loop_cmd.add_argument("name", help="the model's name: results go to <results>/<name>/loop.jsonl")
    loop_cmd.add_argument("--record", action="store_true", help="also keep every reply in <replays>/<name>.json for CI")
    loop_cmd.set_defaults(func=cmd_loop)
    report = sub.add_parser("report", help="fit thresholds on dev, score test, compare the models")
    report.add_argument("--reference", help="the model the gate compares against (default: the lowest AURC)")
    report.set_defaults(func=cmd_report)
    teachers = sub.add_parser("teachers", help="merge models' predictions on one split into soft targets per record")
    teachers.add_argument("models", nargs="+", help="model folders in <results> to learn from")
    teachers.add_argument("--split", choices=("dev", "test", "train"), required=True)
    teachers.add_argument("--out", type=Path, required=True, help="the JSON lines file to write")
    teachers.set_defaults(func=cmd_teachers)
    args = parser.parse_args(argv)
    args.func(args)


if __name__ == "__main__":
    main()
