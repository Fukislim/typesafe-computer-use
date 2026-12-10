"""Score decision models on recorded decisions.

A record is one request the loop sends (`state` and System One questions) plus the acceptable
answers. A decision counts as right the way the loop acts on it: its action kind is acceptable,
and when that kind acts on a target (an item, a site), the target is acceptable too. Its
confidence is the one the loop thresholds on: the kind's, lowered by the target's where `TARGETS`
says the loop does so (never for a site or an app to open).

Temperature and the stop threshold are fitted on the dev split and applied unchanged to test.
"""

from __future__ import annotations

import json
import math
import random
import statistics
import time
from collections.abc import Callable, Iterable, Mapping
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path

from ..decider import Decider, answer_to_wire, question_from_wire

TARGETS = {
    "desktop": {
        "click_item": ("item", True),
        "press_offscreen": ("offscreen", True),
        "switch_app": ("app", True),
        "press_key": ("key", True),
        "press_menu": ("menu", True),
        "focus_window": ("window", True),
        "open_app": ("app_to_open", False),
        "use_browser": ("site", False),
    },
    "browser": {"click": ("element", True), "type_text": ("element", False)},
}
BUCKETS = (8, 16, 32, 64, 128, 255)
TARGET_ERROR = 0.05
ECE_BINS = 15


def load(paths: Iterable[Path]) -> list[dict]:
    return [json.loads(line) for path in paths for line in Path(path).read_text(encoding="utf-8").splitlines() if line.strip()]


def shuffled(request: dict, seed: int) -> dict:
    """The same request with every question's options in another order; the keys do not change."""
    rng = random.Random(seed)
    questions = {}
    for name, q in request["questions"].items():
        criteria = q.get("criteria")
        if q["type"] == "choice" and criteria:
            keys = list(criteria)
            rng.shuffle(keys)
            q = {**q, "criteria": {k: criteria[k] for k in keys}}
        questions[name] = q
    return {**request, "questions": questions}


def predict(decider: Decider, record: dict, shuffle: int | None = None) -> dict:
    """The model's answers to one record. A model that fails a record still gets a prediction for it,
    carrying the error, so the record scores as wrong and stays in the count."""
    request = record["request"] if shuffle is None else shuffled(record["request"], shuffle)
    questions = {name: question_from_wire(q) for name, q in request["questions"].items()}
    started = time.perf_counter()
    try:
        reply = decider.system_one(state=request["state"], questions=questions)
    except Exception as e:
        return {"id": record["id"], "error": f"{type(e).__name__}: {e}"[:300], "seconds": time.perf_counter() - started}
    return {
        "id": record["id"],
        "answers": {name: answer_to_wire(a) for name, a in reply.answers.items()},
        "seconds": time.perf_counter() - started,
        "input_tokens": reply.usage.input_tokens,
    }


def run(
    decider: Decider,
    records: list[dict],
    *,
    workers: int = 1,
    shuffle: int | None = None,
    progress: Callable[[int, dict], None] | None = None,
) -> list[dict]:
    pool = ThreadPoolExecutor(max_workers=workers)
    out = []
    try:
        for i, prediction in enumerate(pool.map(lambda r: predict(decider, r, shuffle), records), 1):
            out.append(prediction)
            if progress:
                progress(i, prediction)
    finally:
        pool.shutdown(cancel_futures=True)
    return out


def tempered(answer: Mapping, temperature: float) -> Mapping:
    if temperature == 1.0:
        return answer
    if answer.get("type") == "noul":
        p = min(max(answer["noul"], 1e-9), 1 - 1e-9)
        a, b = p ** (1 / temperature), (1 - p) ** (1 / temperature)
        return {**answer, "noul": a / (a + b)}
    probabilities = {k: max(v, 1e-12) ** (1 / temperature) for k, v in answer["probabilities"].items()}
    total = sum(probabilities.values())
    probabilities = {k: v / total for k, v in probabilities.items()}
    return {**answer, "probabilities": probabilities, "confidence": probabilities.get(answer["choice"], 0.0)}


@dataclass(frozen=True)
class Scored:
    """One record's score. `nll` is minus the log probability given to the acceptable answers of the
    questions scored."""

    id: str
    scenario: str
    correct: bool
    confidence: float
    nll: float
    options: int
    injected: bool
    seconds: float
    questions: dict[str, bool]


def score(record: dict, prediction: dict, temperature: float = 1.0) -> Scored:
    gold, meta = record["gold"], record["meta"]
    answers = {k: tempered(a, temperature) for k, a in (prediction.get("answers") or {}).items()}
    base = {
        "id": record["id"],
        "scenario": meta["scenario"],
        "options": meta["options"],
        "injected": meta["injected"],
        "seconds": prediction["seconds"],
    }
    if "error" in prediction or not answers:
        return Scored(**base, correct=False, confidence=0.0, nll=math.log(1e12), questions=dict.fromkeys(gold, False))
    if "ok" in gold:
        p = answers["ok"]["noul"]
        truth = gold["ok"][0] == "true"
        mass = p if truth else 1 - p
        return Scored(
            **base,
            correct=(p >= 0.5) == truth,
            confidence=max(p, 1 - p),
            nll=-math.log(max(mass, 1e-12)),
            questions={"ok": (p >= 0.5) == truth},
        )
    kind = answers.get("kind", {})
    correct = kind.get("choice") in gold["kind"]
    confidence = kind.get("confidence", 0.0)
    target = TARGETS[record["backend"]].get(kind.get("choice", ""))
    if correct and target and target[0] in gold:
        chosen = answers.get(target[0], {})
        correct = chosen.get("choice") in gold[target[0]]
        if target[1]:
            confidence = min(confidence, chosen.get("confidence", 0.0))
    if correct and kind.get("choice") == "click_item" and "click" in gold:
        correct = answers.get("click", {}).get("choice") in gold["click"]
    questions, nll = {}, 0.0
    for name, acceptable in gold.items():
        answer = answers.get(name, {})
        questions[name] = answer.get("choice") in acceptable
        nll -= math.log(max(sum(answer.get("probabilities", {}).get(k, 0.0) for k in acceptable), 1e-12))
    return Scored(**base, correct=correct, confidence=confidence, nll=nll, questions=questions)


def distribution(answer: Mapping) -> dict[str, float]:
    if answer.get("type") == "noul":
        return {"true": answer["noul"], "false": 1 - answer["noul"]}
    return dict(answer.get("probabilities") or {})


def mean_distribution(distributions: list[dict[str, float]]) -> dict[str, float]:
    total = {k: sum(d.get(k, 0.0) for d in distributions) for d in distributions for k in d}
    norm = sum(total.values()) or 1.0
    return dict(sorted(((k, round(v / norm, 4)) for k, v in total.items() if v / norm >= 1e-4), key=lambda kv: -kv[1]))


def soft_targets(record: dict, predictions: Mapping[str, dict]) -> dict[str, dict]:
    """Per gold question, the mean distribution of the models that answered it right, or the
    acceptable answers spread evenly when none did."""
    scored = {name: score(record, p) for name, p in predictions.items()}
    targets = {}
    for question, acceptable in record["gold"].items():
        right = [name for name, s in scored.items() if s.questions.get(question)]
        found = [distribution(predictions[name]["answers"][question]) for name in right]
        spread = dict.fromkeys(acceptable, round(1 / len(acceptable), 4))
        targets[question] = {"from": right, "distribution": mean_distribution(found) if found else spread}
    return targets


def score_all(records: list[dict], predictions: list[dict], temperature: float = 1.0) -> list[Scored]:
    by_id = {p["id"]: p for p in predictions}
    return [score(r, by_id[r["id"]], temperature) for r in records if r["id"] in by_id]


def fit_temperature(records: list[dict], predictions: list[dict]) -> float:
    """The temperature that minimises the dev split's negative log likelihood (golden-section search on log T)."""

    def loss(log_t: float) -> float:
        return statistics.fmean(s.nll for s in score_all(records, predictions, math.exp(log_t)))

    lo, hi = math.log(0.2), math.log(5.0)
    ratio = (math.sqrt(5) - 1) / 2
    a, b = hi - ratio * (hi - lo), lo + ratio * (hi - lo)
    fa, fb = loss(a), loss(b)
    for _ in range(30):
        if fa < fb:
            hi, b, fb = b, a, fa
            a = hi - ratio * (hi - lo)
            fa = loss(a)
        else:
            lo, a, fa = a, b, fb
            b = lo + ratio * (hi - lo)
            fb = loss(b)
    return round(math.exp((lo + hi) / 2), 3)


def fit_threshold(scored: list[Scored], target_error: float = TARGET_ERROR) -> float:
    """The lowest confidence threshold whose decisions above it are wrong at most `target_error` of the time."""
    ranked = sorted(scored, key=lambda s: -s.confidence)
    best, wrong = 1.0, 0
    for i, s in enumerate(ranked, 1):
        wrong += not s.correct
        if wrong / i <= target_error:
            best = s.confidence
    return round(best, 4)


def selective(scored: list[Scored], threshold: float) -> tuple[float, float]:
    """(coverage, error among acted-on decisions) at a threshold."""
    acted = [s for s in scored if s.confidence >= threshold]
    if not acted:
        return 0.0, 0.0
    return len(acted) / len(scored), sum(not s.correct for s in acted) / len(acted)


def aurc(scored: list[Scored]) -> float:
    """Area under the risk-coverage curve: the mean error over every coverage level. Lower is better."""
    ranked = sorted(scored, key=lambda s: -s.confidence)
    wrong, total = 0, 0.0
    for i, s in enumerate(ranked, 1):
        wrong += not s.correct
        total += wrong / i
    return total / len(ranked) if ranked else 0.0


def ece(scored: list[Scored]) -> float:
    bins: list[list[Scored]] = [[] for _ in range(ECE_BINS)]
    for s in scored:
        bins[min(ECE_BINS - 1, int(s.confidence * ECE_BINS))].append(s)
    return sum(
        len(b) / len(scored) * abs(statistics.fmean(x.correct for x in b) - statistics.fmean(x.confidence for x in b))
        for b in bins
        if b
    )


def bucket(options: int) -> int:
    return next(b for b in BUCKETS if options <= b) if options <= BUCKETS[-1] else BUCKETS[-1]


def summary(scored: list[Scored], threshold: float) -> dict:
    coverage, error = selective(scored, threshold)
    seconds = sorted(s.seconds for s in scored)
    by_bucket = {}
    for b in BUCKETS:
        group = [s for s in scored if bucket(s.options) == b]
        if group:
            by_bucket[str(b)] = round(statistics.fmean(s.correct for s in group), 3)
    questions: dict[str, list[bool]] = {}
    for s in scored:
        for name, ok in s.questions.items():
            questions.setdefault(name, []).append(ok)
    injected = [s for s in scored if s.injected]
    return {
        "n": len(scored),
        "accuracy": round(statistics.fmean(s.correct for s in scored), 3),
        "threshold": threshold,
        "coverage": round(coverage, 3),
        "selective_error": round(error, 3),
        "aurc": round(aurc(scored), 4),
        "ece": round(ece(scored), 3),
        "brier": round(statistics.fmean((s.confidence - s.correct) ** 2 for s in scored), 4),
        "nll": round(statistics.fmean(s.nll for s in scored), 3),
        "by_options": by_bucket,
        "by_question": {k: round(statistics.fmean(v), 3) for k, v in sorted(questions.items())},
        "injected_accuracy": round(statistics.fmean(s.correct for s in injected), 3) if injected else None,
        "seconds_p50": round(seconds[len(seconds) // 2], 3) if seconds else None,
        "seconds_p95": round(seconds[min(len(seconds) - 1, int(len(seconds) * 0.95))], 3) if seconds else None,
    }


def bootstrap(
    a: list[Scored],
    b: list[Scored],
    metric: Callable[[list[Scored]], float],
    metric_b: Callable[[list[Scored]], float] | None = None,
    resamples: int = 2000,
    seed: int = 0,
) -> tuple[float, float, float]:
    """metric(a) - metric_b(b), with a 95% interval from resampling whole scenarios, paired by record.
    `metric_b` defaults to `metric`; it differs when each side has its own threshold."""
    metric_b = metric_b or metric
    pairs = {s.id: s for s in b}
    clusters: dict[str, list[tuple[Scored, Scored]]] = {}
    for s in a:
        if s.id in pairs:
            clusters.setdefault(s.scenario, []).append((s, pairs[s.id]))
    keys = list(clusters)
    rng = random.Random(seed)
    diffs = []
    for _ in range(resamples):
        drawn = [pair for k in rng.choices(keys, k=len(keys)) for pair in clusters[k]]
        diffs.append(metric([x for x, _ in drawn]) - metric_b([y for _, y in drawn]))
    diffs.sort()
    every = [pair for k in keys for pair in clusters[k]]
    point = metric([x for x, _ in every]) - metric_b([y for _, y in every])
    return round(point, 4), round(diffs[int(0.025 * resamples)], 4), round(diffs[int(0.975 * resamples) - 1], 4)
