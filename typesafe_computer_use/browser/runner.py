"""The browser step loop, with per-stage timing. This is what `clicker-bench` measures.

* `perceive_ms`: producing the element list for this step's decision. Zero when the previous
  action already handed over a fresh observation.
* `decide_ms`: the decision model's call.
* `act_ms`: the writer's call for typed text or an address, the input event, the post-type
  verification call if any, and the observation-until-changed that waits for the action to land.

That last part is why waiting is nearly free: the observation the next decision needs is the same
observation that tells us the action worked. No extra round trip, and no fixed sleep.
"""

from __future__ import annotations

import base64
import io
import json
import time
from collections.abc import Callable
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from PIL import Image

from ..decider import Decider
from ..events import Message, Subscriber, ignore
from ..models import Guidance
from ..policy import Policy
from ..writer import Writer, compose_browser_answer, compose_browser_text, compose_url, looks_credential, settings_of
from . import act
from .decide import Decision, available_actions, decide, field_context, verify_typed
from .perceive import Element, Page, perceive
from .report import RunFolder, render_payload


@dataclass
class Step:
    n: int
    action: str
    detail: str
    confidence: float
    satisfied: float
    elements: int
    changed: bool
    perceive_ms: float
    decide_ms: float
    act_ms: float
    total_ms: float
    text_source: str = ""

    def line(self) -> str:
        ch = "yes" if self.changed else "no "
        return (
            f"{self.n:>3}  {self.action:<12} {self.detail[:40]:<40} "
            f"conf={self.confidence:.2f} chg={ch} el={self.elements:>3}  "
            f"per={self.perceive_ms:>5.1f}  dec={self.decide_ms:>6.1f}  "
            f"act={self.act_ms:>6.1f}  tot={self.total_ms:>6.1f}ms" + (f"  text={self.text_source}" if self.text_source else "")
        )


@dataclass
class RunResult:
    goal: str
    url: str
    outcome: str
    steps: list[Step] = field(default_factory=list)
    wall_ms: float = 0.0
    url_after: str = ""
    answer: str = ""
    achieved: bool = False
    handoffs: int = 0

    def summary(self) -> dict:
        if not self.steps:
            return {"steps": 0}

        def pct(vals: list[float], p: float) -> float:
            s = sorted(vals)
            return round(s[min(len(s) - 1, max(0, round(p / 100 * (len(s) - 1))))], 1)

        totals = [s.total_ms for s in self.steps]
        after_cold_start = [s.total_ms for s in self.steps[1:]] or totals
        return {
            "steps": len(self.steps),
            "wall_ms": round(self.wall_ms, 1),
            "perceive_ms": {"p50": pct([s.perceive_ms for s in self.steps], 50)},
            "decide_ms": {"p50": pct([s.decide_ms for s in self.steps], 50), "p95": pct([s.decide_ms for s in self.steps], 95)},
            "act_ms": {"p50": pct([s.act_ms for s in self.steps], 50), "p95": pct([s.act_ms for s in self.steps], 95)},
            "total_ms": {"p50": pct(totals, 50), "p95": pct(totals, 95), "min": round(min(totals), 1)},
            "steps_per_sec_p50": round(1000 / pct(totals, 50), 2) if pct(totals, 50) else None,
            "steps_per_sec_excluding_cold_start": round(1000 / pct(after_cold_start, 50), 2)
            if pct(after_cold_start, 50)
            else None,
        }


def typing_target(page: Page, chosen: int | None) -> tuple[Element | None, str]:
    """The field to type into, or None and why not.

    The field the classifier named, when it named one; otherwise the first field on the page that
    is not secret. A credential field is refused whichever way it was reached: the classifier
    naming it does not make it safe, and falling back to another field would put the text
    somewhere the classifier did not choose.
    """
    named = next((e for e in page.items if e.index == chosen and e.field), None)
    target = named or next((e for e in page.items if e.field and not e.secret), None)
    if target is None:
        return None, "no field"
    if target.secret or looks_credential(target.label()):
        return None, "refused_credential"
    return target, ""


def resolve_text(writer: Writer | None, goal: str, page: Page, target: Element, history: list[str]) -> tuple[str, str]:
    """Free text for a field, and where it came from. Only the writer composes it.

    The provenance is recorded per step, so a run folder shows whether the writer filled the field,
    declined, or failed.
    """
    if writer is None:
        return "", "no_writer"
    try:
        composed = compose_browser_text(
            writer,
            goal,
            field_label=target.label(),
            page_title=page.title,
            url=page.url,
            nearby_text=field_context(page, int(target.index)),
            history=history,
        )
    except Exception as exc:
        return "", f"writer_error({type(exc).__name__})"
    return (composed, "writer") if composed else ("", "writer_declined")


def resolve_url(writer: Writer | None, goal: str, history: list[str]) -> tuple[str, str]:
    """The address to open for this goal, and where it came from. Only the writer proposes one,
    and `compose_url` returns only a valid https URL."""
    if writer is None:
        return "", "no_writer"
    try:
        url = compose_url(writer, goal, history)
    except Exception as exc:
        return "", f"writer_error({type(exc).__name__})"
    return (url, "writer") if url else ("", "writer_declined")


TOUCHING = frozenset({"click", "type_text", "press_enter", "press_escape", "back", "navigate", "scroll_down", "scroll_up"})
MAX_REVIEW_ROUNDS = 3
EARLIER_PAGES = 8


@dataclass
class Acted:
    detail: str
    touched: bool
    noop: bool = False
    text_source: str = ""


@dataclass
class Run:
    """One `run_goal` call: what it was given, and what it has learnt so far."""

    session: Any
    client: Decider
    goal: str
    policy: Policy
    writer: Writer | None
    model: str | None
    ask: Callable[[str], str] | None
    runfolder: RunFolder | None
    result: RunResult
    history: list[str] = field(default_factory=list)
    guidance: Guidance = field(default_factory=Guidance)
    stops: list[dict] = field(default_factory=list)
    earlier: list[dict] = field(default_factory=list)
    noops: int = 0


def run_goal(
    session,
    client: Decider,
    goal: str,
    *,
    start_url: str | None = None,
    max_steps: int = 12,
    min_confidence: float = 0.4,
    allow_type: bool = True,
    change_timeout_ms: int = 300,
    on_event: Subscriber = ignore,
    model: str | None = None,
    writer: Writer | None = None,
    runfolder: RunFolder | None = None,
    max_handoffs: int = 10,
    ask: Callable[[str], str] | None = None,
    policy: Policy | None = None,
) -> RunResult:
    """Drive the page toward `goal`. Every action that touches the page, address and typed text goes
    through `policy`, whose kinds are this loop's own (click, type_text, navigate, back, ...);
    without one, anything goes."""
    policy = policy or Policy.anything()
    result = RunResult(goal=goal, url=str(session.evaluate("location.href") or ""), outcome="incomplete")
    run = Run(session, client, goal, policy, writer, model, ask, runfolder, result)
    max_steps = min(max_steps, max_steps if policy.max_steps is None else policy.max_steps)
    start_refusal = start_url and policy.refusal(f"opening {start_url}", kind="navigate", url=start_url)
    if start_refusal:
        result.outcome = f"refused: {start_refusal}"
    elif start_url:
        act.navigate(session, start_url)
        act.wait_for_load(session)
        result.url = start_url

    pending: Page | None = None
    started = time.perf_counter()
    for n in range(1, 0 if start_refusal else max_steps + 1):
        step_started = time.perf_counter()
        if policy.max_seconds is not None and step_started - started >= policy.max_seconds:
            result.outcome = f"time limit of {policy.max_seconds:g} seconds"
            break

        if pending is None:
            t0 = time.perf_counter()
            page: Page = perceive(session)
            perceive_ms = (time.perf_counter() - t0) * 1000
        else:
            page, perceive_ms = pending, 0.0
            pending = None

        can_write = writer is not None
        t0 = time.perf_counter()
        decision: Decision = decide(
            client, goal, page, run.history, allow_type=allow_type, can_write=can_write, model=model, guidance=run.guidance
        )
        decide_ms = (time.perf_counter() - t0) * 1000
        record_step(run, n, page, decision, allow_type=allow_type, can_write=can_write)

        fp_before = act.fingerprint(page)
        kind = decision.kind.choice
        t0 = time.perf_counter()
        acted = perform(run, page, decision)
        run.noops += acted.noop
        changed = False
        if acted.touched:
            pending, _, changed = act.observe_until_changed(session, fp_before, timeout_ms=change_timeout_ms)
        act_ms = (time.perf_counter() - t0) * 1000

        step = Step(
            n=n,
            action=kind,
            detail=acted.detail,
            confidence=round(decision.confidence, 3),
            satisfied=round(float(decision.satisfied.noul), 3),
            elements=len(page.items),
            changed=changed,
            perceive_ms=perceive_ms,
            decide_ms=decide_ms,
            act_ms=act_ms,
            total_ms=(time.perf_counter() - step_started) * 1000,
            text_source=acted.text_source,
        )
        result.steps.append(step)
        on_event(Message(step.line()))
        run.history.append(f"{kind}: {acted.detail}" + ("" if changed else " (page unchanged)"))

        stopped = stop_reason(kind, decision.confidence, min_confidence, run.noops, n == max_steps)
        if stopped:
            result.outcome = stopped
            if writer is None:
                result.answer = "no answer: the writer is disabled"
                pending = None
            else:
                final = pending or page
                if acted.touched and pending is None:
                    final = perceive(session)
                can_resume = n < max_steps and result.handoffs < max_handoffs
                pending = review(run, writer, n, final, stopped, can_resume)
            if pending is None:
                break
        remember(run, page)
    else:
        if not start_refusal:
            result.outcome = "max_steps"

    finish(run, started)
    return result


def record_step(run: Run, n: int, page: Page, decision: Decision, *, allow_type: bool, can_write: bool) -> None:
    folder = run.runfolder
    if folder is None:
        return
    actions = available_actions(page, allow_type=allow_type, can_write=can_write)
    elements = {str(e.index): e.label() for e in page.items}
    payload = render_payload(
        goal=run.goal, page=page, history=run.history, state=decision.state, actions=actions, elements=elements
    )
    folder.step_payload(n, payload)
    folder.step_history(n, run.history)
    folder.step_state(n, decision.state)
    folder.step_answers(n, decision.answers)
    folder.step_elements(n, page, can_write=can_write)


def perform(run: Run, page: Page, decision: Decision) -> Acted:
    """Carry out the classifier's action, unless the policy refuses it."""
    kind = decision.kind.choice
    if kind in TOUCHING and kind != "navigate":
        refusal = run.policy.refusal(f"{kind} on {page.url}", kind=kind, url=page.url)
        if refusal:
            return Acted(f"{kind} refused by the policy: {refusal}", touched=False, noop=True)
    session = run.session
    match kind:
        case "click":
            return click(session, page, decision.chosen_element)
        case "type_text":
            return type_text(run, page, decision.chosen_element)
        case "press_enter" | "press_escape":
            return Acted(act.press(session, kind.removeprefix("press_")), touched=True)
        case "scroll_down" | "scroll_up":
            return Acted(act.scroll(session, 3 if kind == "scroll_down" else -3, page), touched=True)
        case "back":
            return Acted(act.go_back(session), touched=True)
        case "navigate":
            return navigate(run)
        case "wait":
            return Acted("waited", touched=False, noop=True)
    return Acted(kind, touched=False)


def click(session, page: Page, index: int | None) -> Acted:
    element = next((e for e in page.items if e.index == index), None)
    if element is None:
        return Acted(f"click {index} -> element missing", touched=True, noop=True)
    return Acted(act.click(session, int(element.index), element, page), touched=True)


def type_text(run: Run, page: Page, chosen: int | None) -> Acted:
    """The classifier picked the field; the writer supplies the text. The field is checked before
    the writer is asked, so a credential field is refused whatever the text would have been."""
    target, refusal = typing_target(page, chosen)
    text, source = ("", refusal) if target is None else resolve_text(run.writer, run.goal, page, target, run.history)
    text_refusal = text and run.policy.text_refusal(text)
    if target is None or not text or text_refusal:
        detail = f"type refused by the policy: {text_refusal}" if text_refusal else f"type -> {source}"
        return Acted(detail, touched=False, noop=True, text_source=source)
    act.type_text(run.session, int(target.index), text)
    value_now = act.field_value(run.session, int(target.index))
    ok = verify_typed(run.client, run.goal, target.label(), text, value_now, model=run.model)
    if ok < 0.5:
        act.clear_field(run.session, int(target.index))
        return Acted(f"type {text!r} -> verify {ok:.2f}, cleared", touched=True, noop=True, text_source=source)
    return Acted(f"type {text!r} -> verify {ok:.2f}", touched=True, text_source=source)


def navigate(run: Run) -> Acted:
    url, source = resolve_url(run.writer, run.goal, run.history)
    refusal = url and run.policy.refusal(f"opening {url}", kind="navigate", url=url)
    if refusal:
        return Acted(f"navigate refused by the policy: {refusal}", touched=False, noop=True, text_source=source)
    if not url:
        return Acted(f"navigate -> {source}", touched=False, noop=True, text_source=source)
    return Acted(act.navigate(run.session, url), touched=True, text_source=source)


def stop_reason(kind: str, confidence: float, min_confidence: float, noops: int, last_step: bool) -> str:
    """Why the loop stops after this step, or "" to go on."""
    if kind == "done":
        return "done"
    if kind == "none":
        return "blocked"
    if confidence < min_confidence:
        return f"low_confidence({confidence:.2f})"
    if noops >= 2:
        return "stuck"
    return "max_steps" if last_step else ""


def review(run: Run, writer: Writer, n: int, final: Page, stopped: str, can_resume: bool) -> Page | None:
    """Hand the stop to the writer for the answer. It may ask the user first, and may send the
    classifier back with a focus; then the page to go on from, else None. The writer gets at most
    `MAX_REVIEW_ROUNDS` rounds per stop, each after the first following a question the user answered."""
    reviews: list[dict] = []
    resume: Page | None = None
    for _ in range(MAX_REVIEW_ROUNDS):
        try:
            answer = compose_browser_answer(
                writer,
                run.goal,
                url=final.url,
                title=final.title,
                page_text=[tb.text for tb in final.text],
                elements=[e.label() for e in final.items],
                history=run.history,
                stopped=stopped,
                earlier=run.earlier[-EARLIER_PAGES:],
                guidance=run.guidance,
                earlier_stops=run.stops,
                can_ask=can_resume and run.ask is not None,
                image=screenshot_for_writer(run.session, writer, final),
            )
        except Exception as exc:
            run.result.answer = f"no answer: the writer failed ({type(exc).__name__})"
            if run.runfolder is not None:
                reviews.append({"error": str(exc)[:400]})
            break
        run.result.answer, run.result.achieved = answer.text, answer.achieved
        entry = {"why": stopped, **asdict(answer), "reply": None, "handed_back": False}
        reviews.append(entry)
        if can_resume and not answer.achieved and answer.question and run.ask is not None:
            reply = run.ask(answer.question).strip()
            entry["reply"] = reply
            if reply:
                run.guidance = run.guidance.heard(answer.question, reply)
                continue
        if can_resume and not answer.achieved and answer.focus and fresh_focus(run, answer.focus):
            run.guidance = run.guidance.focused(answer.focus)
            run.stops.append({"why": stopped, "focus_given": answer.focus, "actions": len(run.history)})
            run.result.handoffs += 1
            entry["handed_back"] = True
            run.noops = 0
            resume = final
        break
    if run.runfolder is not None:
        run.runfolder.path(f"step-{n:02d}-review.json").write_text(json.dumps(reviews, indent=2))
    return resume


def fresh_focus(run: Run, focus: str) -> bool:
    """A focus is new, or the last one led to more than one action since it was given."""
    return not run.stops or run.stops[-1]["focus_given"] != focus or run.stops[-1]["actions"] < len(run.history) - 1


def screenshot_for_writer(session, writer: Writer, page: Page) -> Image.Image | None:
    """The page as the writer sees it, when it reads images. A password, one-time code or card field
    is scrubbed from the DOM read, and a screenshot would carry it past that: such a page goes as text."""
    if not settings_of(writer).vision or any(e.secret for e in page.items):
        return None
    shot = session.call("Page.captureScreenshot", {"format": "png"})
    return Image.open(io.BytesIO(base64.b64decode(shot["data"]))).convert("RGB")


def remember(run: Run, page: Page) -> None:
    """Keep each page the run left behind, so an answer shown there is still at hand."""
    text = [tb.text for tb in page.text]
    if not run.earlier or run.earlier[-1]["page_text"] != text:
        run.earlier.append({"url": page.url, "title": page.title, "page_text": text})


def finish(run: Run, started: float) -> None:
    result = run.result
    result.wall_ms = (time.perf_counter() - started) * 1000
    result.url_after = str(run.session.evaluate("location.href") or "")
    if run.runfolder is not None:
        run.runfolder.finish(
            {
                "goal": run.goal,
                "outcome": result.outcome,
                "url": result.url,
                "url_after": result.url_after,
                "wall_ms": result.wall_ms,
                "summary": result.summary(),
                "answer": result.answer,
                "achieved": result.achieved,
                "handoffs": result.handoffs,
                "steps": [asdict(s) for s in result.steps],
            }
        )


def save(result: RunResult, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(
            {
                "goal": result.goal,
                "outcome": result.outcome,
                "url_after": result.url_after,
                "wall_ms": result.wall_ms,
                "summary": result.summary(),
                "answer": result.answer,
                "achieved": result.achieved,
                "handoffs": result.handoffs,
                "steps": [asdict(s) for s in result.steps],
            },
            indent=2,
        )
    )
