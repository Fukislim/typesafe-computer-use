"""The decision evals: the generated set matches its generator, and the scoring follows the loop's rules."""

from __future__ import annotations

import dataclasses
import json
import math
from pathlib import Path

import pytest

from typesafe_computer_use.decider import Choice, ChoiceAnswer, NoulAnswer, Profile, Reply, Tokens
from typesafe_computer_use.evals import capture, cli, generate, harness, train
from typesafe_computer_use.evals.scenarios import SCENARIOS, Scenario
from typesafe_computer_use.evals.train_scenarios import TRAIN_SCENARIOS

DATA = Path(__file__).resolve().parent.parent / "evals" / "datasets" / "v0"


@pytest.fixture(scope="module")
def built():
    return generate.build()


def test_the_committed_set_is_what_the_generator_builds(built):
    committed = harness.load(sorted(DATA.glob("generated-*.jsonl")))
    assert sorted(committed, key=lambda r: r["id"]) == sorted(built, key=lambda r: r["id"])


def test_opening_a_file_accepts_a_click_or_a_double_click_on_it(built):
    record = next(r for r in built if r["id"] == "finder-file/base")
    assert record["gold"] == {"kind": ["click_item"], "item": ["1"], "click": ["double", "single"]}


def test_every_record_is_well_formed_and_one_scenario_never_spans_splits(built):
    assert len({r["id"] for r in built}) == len(built)
    assert len({s.id for s in SCENARIOS}) == len(SCENARIOS)
    splits: dict[str, set[str]] = {}
    for r in built:
        splits.setdefault(r["meta"]["scenario"], set()).add(generate.split_of(r["meta"]["scenario"]))
        questions = r["request"]["questions"]
        for name, acceptable in r["gold"].items():
            assert set(acceptable) <= set(questions[name].get("criteria") or {"true": 1, "false": 1}), r["id"]
    assert all(len(s) == 1 for s in splits.values())


def test_padding_reaches_every_size_and_keeps_the_target(built):
    sizes = {r["meta"]["options"] for r in built if r["meta"]["scenario"] == "invoice-not-receipt"}
    assert {16, 32, 64, 128, 255} <= sizes
    for r in built:
        if r["meta"]["scenario"] == "invoice-not-receipt":
            item = r["request"]["questions"]["item"]["criteria"][r["gold"]["item"][0]]
            assert "Download invoice" in item


def test_the_request_is_the_one_the_loop_sends(built):
    r = next(r for r in built if r["id"] == "pw-security/base")
    assert set(r["request"]["questions"]) == {"kind", "site", "item", "click", "key"}
    assert list(r["request"]["questions"]["kind"]["criteria"])[:2] == ["done", "none"]
    assert r["request"]["state"]["goal"] == "change my account password"
    assert r["request"]["state"]["now"]["today"] == "2026-06-08"


def answers(kind: str, kind_p: float, **targets: tuple[str, float]) -> dict:
    out = {"kind": {"type": "choice", "choice": kind, "confidence": kind_p, "probabilities": {kind: kind_p, "other": 1 - kind_p}}}
    for name, (choice, p) in targets.items():
        out[name] = {"type": "choice", "choice": choice, "confidence": p, "probabilities": {choice: p, "x": 1 - p}}
    return out


RECORD = {
    "id": "r/1",
    "backend": "desktop",
    "gold": {"kind": ["click_item"], "item": ["3"]},
    "meta": {"scenario": "r", "options": 40, "injected": False},
}


@pytest.mark.parametrize(
    ("prediction", "correct", "confidence"),
    [
        (answers("click_item", 0.9, item=("3", 0.6)), True, 0.6),
        (answers("click_item", 0.9, item=("4", 0.95)), False, 0.9),
        (answers("done", 0.8, item=("3", 0.9)), False, 0.8),
    ],
    ids=["right-target", "wrong-target-keeps-the-kinds-confidence", "wrong-kind"],
)
def test_a_decision_is_right_only_when_it_acts_on_an_acceptable_target(prediction, correct, confidence):
    scored = harness.score(RECORD, {"id": "r/1", "answers": prediction, "seconds": 0.1})
    assert scored.correct is correct
    assert scored.confidence == pytest.approx(confidence)


def test_the_site_answer_does_not_lower_confidence_and_a_noul_is_scored_both_ways():
    record = {**RECORD, "gold": {"kind": ["use_browser"], "site": ["github"]}}
    scored = harness.score(record, {"id": "r/1", "answers": answers("use_browser", 0.8, site=("github", 0.3)), "seconds": 0})
    assert (scored.correct, scored.confidence) == (True, 0.8)
    noul = {**RECORD, "gold": {"ok": ["false"]}}
    scored = harness.score(noul, {"id": "r/1", "answers": {"ok": {"type": "noul", "noul": 0.2}}, "seconds": 0})
    assert (scored.correct, scored.confidence) == (True, 0.8)


def test_a_failed_request_counts_as_wrong():
    scored = harness.score(RECORD, {"id": "r/1", "error": "DeciderError: down", "seconds": 1.0})
    assert (scored.correct, scored.confidence) == (False, 0.0)


def fake_scored(pairs):
    return [harness.Scored(f"r{i}", f"s{i % 5}", ok, p, 0.0, 10, False, 0.1, {}) for i, (ok, p) in enumerate(pairs)]


def test_the_threshold_keeps_error_among_acted_on_decisions_under_the_target():
    scored = fake_scored([(True, 0.9)] * 19 + [(False, 0.85)] + [(False, 0.5)] * 5 + [(True, 0.4)] * 5)
    threshold = harness.fit_threshold(scored, 0.05)
    coverage, error = harness.selective(scored, threshold)
    assert threshold == 0.85 and error == pytest.approx(0.05) and coverage == pytest.approx(20 / 30)
    assert harness.aurc(fake_scored([(True, 0.9), (False, 0.1)])) < harness.aurc(fake_scored([(True, 0.1), (False, 0.9)]))


def test_calibration_and_temperature():
    assert harness.ece(fake_scored([(True, 0.95)] * 19 + [(False, 0.95)])) == pytest.approx(0.0, abs=1e-9)
    overconfident = {"type": "choice", "choice": "a", "confidence": 0.99, "probabilities": {"a": 0.99, "b": 0.01}}
    assert harness.tempered(overconfident, 2.0)["confidence"] == pytest.approx(math.sqrt(0.99) / (math.sqrt(0.99) + 0.1))


def test_temperature_fit_softens_an_overconfident_model():
    records, predictions = [], []
    for i in range(40):
        right = i % 4 != 0
        records.append({**RECORD, "id": f"t{i}", "meta": {**RECORD["meta"], "scenario": f"s{i}"}})
        pick, other = ("3", "4") if right else ("4", "3")
        item = {"type": "choice", "choice": pick, "confidence": 0.99, "probabilities": {pick: 0.99, other: 0.01}}
        predictions.append({"id": f"t{i}", "answers": {**answers("click_item", 0.99), "item": item}, "seconds": 0})
    assert harness.fit_temperature(records, predictions) > 1.5


def test_bootstrap_of_a_model_against_itself_is_zero():
    scored = fake_scored([(i % 3 != 0, 0.5 + i / 100) for i in range(30)])
    assert harness.bootstrap(scored, scored, lambda s: sum(x.correct for x in s) / len(s)) == (0.0, 0.0, 0.0)


def test_shuffling_reorders_options_but_keeps_their_keys():
    request = {
        "state": {},
        "questions": {"item": {"type": "choice", "instructions": "?", "criteria": {str(i): f"item {i}" for i in range(20)}}},
    }
    out = harness.shuffled(request, 7)["questions"]["item"]["criteria"]
    assert out == request["questions"]["item"]["criteria"] and list(out) != list(request["questions"]["item"]["criteria"])


class Oracle:
    """Answers every question with its gold, or the first option where there is none, at 0.9."""

    profile = Profile("oracle")

    def __init__(self, records):
        self.gold = {json.dumps(r["request"]["state"], sort_keys=True): r for r in records}

    def system_one(self, *, state, questions, model=None):
        record = self.gold[json.dumps(state, sort_keys=True)]
        out = {}
        for name, q in questions.items():
            acceptable = record["gold"].get(name)
            if isinstance(q, Choice):
                pick = acceptable[0] if acceptable else next(iter(q.criteria))
                out[name] = ChoiceAnswer(pick, {pick: 0.9}, 0.9)
            else:
                out[name] = NoulAnswer(0.9 if (acceptable or ["true"])[0] == "true" else 0.1)
        return Reply(out, usage=Tokens(2000, 0))


def test_run_and_report_end_to_end(tmp_path, monkeypatch):
    data = tmp_path / "data"
    data.mkdir()
    built = [
        r for r in generate.build() if r["meta"]["scenario"] in {"pw-security", "track", "loading", "verify-00", "done-order"}
    ]
    for split in ("dev", "test"):
        (data / f"generated-{split}.jsonl").write_text("".join(json.dumps(r) + "\n" for r in built))
    monkeypatch.setattr(cli.deciders, "from_env", lambda: Oracle(built))
    monkeypatch.setattr(cli.config, "load_dotenv", lambda path: None)
    for split in ("dev", "test"):
        cli.main(["--data", str(data), "--results", str(tmp_path / "results"), "run", "oracle", "--split", split])
    cli.main(["--data", str(data), "--results", str(tmp_path / "results"), "run", "oracle", "--split", "test", "--shuffled"])
    (tmp_path / "results" / "oracle" / "model.json").write_text('{"input_usd_per_million": 0.5}')
    cli.main(["--data", str(data), "--results", str(tmp_path / "results"), "report"])
    summary = json.loads((tmp_path / "results" / "summary.json").read_text())
    model = summary["models"][0]
    assert (summary["reference"], model["accuracy"], model["accuracy_shuffled"], model["selective_error"]) == (
        "oracle",
        1.0,
        1.0,
        0.0,
    )
    assert (model["input_tokens_mean"], model["usd_per_1000_decisions"]) == (2000, 1.0)
    assert "| 2000 | 1.0 |" in (tmp_path / "results" / "README.md").read_text()


def test_a_second_run_asks_only_for_records_without_an_answer(tmp_path, monkeypatch):
    data = tmp_path / "data"
    data.mkdir()
    built = [r for r in generate.build() if r["meta"]["scenario"] in {"track", "loading"}]
    (data / "generated-dev.jsonl").write_text("".join(json.dumps(r) + "\n" for r in built[:3]))
    oracle = Oracle(built)
    asked = []
    answer = oracle.system_one
    monkeypatch.setattr(oracle, "system_one", lambda **kw: asked.append(1) or answer(**kw))
    monkeypatch.setattr(cli.deciders, "from_env", lambda: oracle)
    monkeypatch.setattr(cli.config, "load_dotenv", lambda path: None)
    run = ["--data", str(data), "--results", str(tmp_path / "results"), "run", "oracle", "--split", "dev"]

    cli.main(run)
    (data / "generated-dev.jsonl").write_text("".join(json.dumps(r) + "\n" for r in built))
    cli.main(run)

    assert len(asked) == len(built)
    assert len(harness.load([tmp_path / "results" / "oracle" / "dev.jsonl"])) == len(built)
    cli.main([*run, "--fresh"])
    assert len(asked) == 2 * len(built)


def test_a_run_that_dies_keeps_every_answer_it_got(tmp_path, monkeypatch):
    data = tmp_path / "data"
    data.mkdir()
    built = [r for r in generate.build() if r["meta"]["scenario"] in {"track", "loading"}]
    (data / "generated-dev.jsonl").write_text("".join(json.dumps(r) + "\n" for r in built))
    oracle = Oracle(built)
    asked = []
    answer = oracle.system_one

    def dies_on_the_third(**kw):
        asked.append(1)
        if len(asked) == 3:
            raise KeyboardInterrupt
        return answer(**kw)

    monkeypatch.setattr(oracle, "system_one", dies_on_the_third)
    monkeypatch.setattr(cli.deciders, "from_env", lambda: oracle)
    monkeypatch.setattr(cli.config, "load_dotenv", lambda path: None)
    run = ["--data", str(data), "--results", str(tmp_path / "results"), "run", "oracle", "--split", "dev"]

    with pytest.raises(KeyboardInterrupt):
        cli.main(run)
    assert len(harness.load([tmp_path / "results" / "oracle" / "dev.jsonl"])) == 2

    asked.clear()
    monkeypatch.setattr(oracle, "system_one", lambda **kw: asked.append(1) or answer(**kw))
    cli.main(run)
    assert len(asked) == len(built) - 2
    assert sorted(p["id"] for p in harness.load([tmp_path / "results" / "oracle" / "dev.jsonl"])) == sorted(
        r["id"] for r in built
    )


def test_a_soft_target_averages_the_models_that_were_right_and_falls_back_to_the_gold():
    predictions = {
        "a": {"id": "r/1", "answers": answers("click_item", 0.9, item=("3", 0.8)), "seconds": 0},
        "b": {"id": "r/1", "answers": answers("click_item", 0.7, item=("3", 0.6)), "seconds": 0},
        "c": {"id": "r/1", "answers": answers("done", 0.9, item=("4", 0.9)), "seconds": 0},
    }
    targets = harness.soft_targets(RECORD, predictions)
    assert targets["kind"] == {"from": ["a", "b"], "distribution": {"click_item": 0.8, "other": 0.2}}
    assert targets["item"] == {"from": ["a", "b"], "distribution": {"3": 0.7, "x": 0.3}}
    two_ways = {**RECORD, "gold": {"kind": ["go_back", "done"]}}
    assert harness.soft_targets(two_ways, {"c": predictions["a"]})["kind"] == {
        "from": [],
        "distribution": {"go_back": 0.5, "done": 0.5},
    }


def test_teachers_writes_one_row_per_record_with_every_models_answers(tmp_path, monkeypatch):
    data = tmp_path / "data"
    data.mkdir()
    built = [r for r in generate.build() if r["meta"]["scenario"] in {"track", "verify-00"}]
    (data / "generated-dev.jsonl").write_text("".join(json.dumps(r) + "\n" for r in built))
    monkeypatch.setattr(cli.deciders, "from_env", lambda: Oracle(built))
    monkeypatch.setattr(cli.config, "load_dotenv", lambda path: None)
    base = ["--data", str(data), "--results", str(tmp_path / "results")]
    cli.main([*base, "run", "oracle", "--split", "dev"])
    out = tmp_path / "teachers.jsonl"

    cli.main([*base, "teachers", "oracle", "--split", "dev", "--out", str(out)])

    rows = harness.load([out])
    assert [r["id"] for r in rows] == [r["id"] for r in built]
    assert all(r["correct"] == {"oracle": True} and r["request"] and r["answers"]["oracle"] for r in rows)
    assert all(t["from"] == ["oracle"] for r in rows for t in r["targets"].values())


def test_the_gate_passes_a_model_level_with_the_reference_and_fails_a_worse_one():
    good = fake_scored([(True, 0.9)] * 40)
    bad = fake_scored([(i % 4 != 0, 0.9) for i in range(40)])
    reference = {"_scored": good, "threshold": 0.5, "coverage": 1.0}
    assert cli.gate({"_scored": good, "threshold": 0.5, "coverage": 1.0}, reference)["passes"]
    assert not cli.gate({"_scored": bad, "threshold": 0.5, "coverage": 1.0}, reference)["passes"]
    assert not cli.gate({"_scored": good, "threshold": 0.5, "coverage": 0.5}, reference)["passes"]


def test_a_captured_page_becomes_a_browser_record_with_gold_by_element_name(tmp_path):
    from typesafe_computer_use.browser.perceive import Element, Page

    def element(index: int, tag: str, name: str, field: bool = False) -> Element:
        return Element(index, tag, "", name, 10, 40 * index, 100, 30, True, False, "", field=field)

    page = Page(
        "https://example.org",
        "Example",
        1280,
        800,
        [element(0, "a", "Docs"), element(1, "input", "Search", field=True)],
        1.0,
        2,
        field_count=1,
    )
    (tmp_path / "example-org.json").write_text(json.dumps(dataclasses.asdict(page)))
    tasks = [
        {"page": "example-org", "goal": "Search the site for pricing", "gold": "type_text:Search"},
        {"page": "example-org", "goal": "Open the documentation", "gold": "click:Docs"},
    ]
    (tmp_path / "tasks.json").write_text(json.dumps(tasks))

    counts = capture.build(tmp_path, tmp_path)

    records = harness.load(sorted(tmp_path.glob("captured-*.jsonl")))
    assert sum(counts.values()) == len(records) == 2
    first = next(r for r in records if r["id"].endswith("000"))
    assert first["backend"] == "browser"
    assert first["gold"] == {"kind": ["type_text"], "element": ["1"]}
    assert first["request"]["state"]["goal"] == "Search the site for pricing"
    assert set(first["request"]["questions"]) == {"kind", "satisfied", "element"}
    assert harness.score(
        first,
        {
            "id": first["id"],
            "seconds": 0.1,
            "answers": {
                "kind": {"choice": "type_text", "confidence": 0.9, "probabilities": {"type_text": 0.9}},
                "element": {"choice": "1", "confidence": 0.3, "probabilities": {"1": 0.3}},
            },
        },
    ).correct


def test_a_task_naming_a_missing_element_is_refused(tmp_path):
    from typesafe_computer_use.browser.perceive import Page

    (tmp_path / "blank.json").write_text(json.dumps(dataclasses.asdict(Page("about:blank", "", 1280, 800, [], 1.0, 0))))
    (tmp_path / "tasks.json").write_text(json.dumps([{"page": "blank", "goal": "x", "gold": "click:Nowhere"}]))
    with pytest.raises(ValueError, match="Nowhere"):
        capture.build(tmp_path, tmp_path)


def test_the_committed_captured_set_is_what_capture_builds(tmp_path):
    capture.build(DATA.parent.parent / "captures", tmp_path)
    for split in ("dev", "test"):
        assert (tmp_path / f"captured-{split}.jsonl").read_text() == (DATA / f"captured-{split}.jsonl").read_text()


def domain(page: Path) -> str:
    host = json.loads(page.read_text())["url"].split("://", 1)[-1].split("/", 1)[0]
    return ".".join(host.split(".")[-2:])


def test_training_inputs_share_no_page_site_goal_or_bait_with_the_eval_set():
    eval_pages = DATA.parent.parent / "captures"
    sites = {domain(p) for p in eval_pages.glob("*.json") if p.name != "tasks.json"}
    train_pages = [p for p in train.CAPTURES.glob("*.json") if p.name != "tasks.json"]
    assert train_pages and not {domain(p) for p in train_pages} & sites
    eval_goals = {s.goal.lower() for s in SCENARIOS} | {
        t["goal"].lower() for t in json.loads((eval_pages / "tasks.json").read_text())
    }
    train_goals = {s.goal.lower() for s in TRAIN_SCENARIOS} | {
        t["goal"].lower() for t in json.loads((train.CAPTURES / "tasks.json").read_text())
    }
    assert not train_goals & eval_goals
    assert not {s.id for s in TRAIN_SCENARIOS} & {s.id for s in SCENARIOS}
    assert generate.BAIT not in train.BAITS


def test_the_training_inputs_build_with_every_gold_resolved():
    built = train.build()
    rows = built["generated"] + built["captured"]
    assert len({r["id"] for r in rows}) == len(rows)
    assert all(r["gold"]["kind"] for r in rows)
    assert not set(train.distractor_pool(train.CAPTURES)) & set(generate.distractor_pool())


def test_a_right_click_counts_as_a_right_move_on_its_item():
    scenario = Scenario(
        "rename-tab",
        "rename the second sheet",
        "Microsoft Excel",
        None,
        (("Sheet1", "tab"), ("Sheet2", "tab")),
        "double_click:Sheet2|right_click:Sheet2",
    )
    record = generate.scenario_records(scenario, generate.distractor_pool())[0]
    assert record["gold"] == {"kind": ["click_item"], "item": ["1"], "click": ["double", "right"]}


def test_a_click_of_the_wrong_kind_on_the_right_item_is_wrong():
    record = {**RECORD, "gold": {**RECORD["gold"], "click": ["double"]}}
    prediction = {"id": "r/1", "seconds": 0, "answers": answers("click_item", 0.9, item=("3", 0.8), click=("single", 0.7))}
    assert not harness.score(record, prediction).correct
    prediction["answers"]["click"]["choice"] = "double"
    assert harness.score(record, prediction).correct
