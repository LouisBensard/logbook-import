"""The import pipeline for one file.

file -> read + profile -> known layout? yes -> saved mapping
                                       no  -> baseline or Claude mapper -> check
                                              (fails twice -> agent loop, if the config has one)
     -> runner -> validate -> route: import automatically, or ask a person.
"""

from __future__ import annotations

import logging
import time
from pathlib import Path
from typing import Any

from pydantic import BaseModel, Field

from logbook.baseline import baseline_mapping
from logbook.fingerprint import Answer, MappingStore, fingerprint
from logbook.llm import CachedClient, LLMResponse
from logbook.mapper import MODELS, map_segment
from logbook.queue import (
    MINUTES_PER_MANUAL_FILE,
    MINUTES_PER_QUESTION,
    HumanQueue,
    QueueItem,
    SimulatedHuman,
    apply_answer,
    evidence_for,
    item_id,
)
from logbook.read import Masker, RawFile, profile_segment, read_file
from logbook.runner import MappingError, run_file
from logbook.steps import Candidate, Mapping, Question
from logbook.validate import Validation, validate

log = logging.getLogger(__name__)

AUTO_CONFIDENCE = 0.9


class Config(BaseModel):
    name: str
    mapper: str  # baseline | haiku | sonnet
    agent: bool = False
    batch: bool = False

    @property
    def model(self) -> str | None:
        return MODELS.get(self.mapper)


CONFIGS: dict[str, Config] = {
    "baseline": Config(name="baseline", mapper="baseline"),
    "haiku": Config(name="haiku", mapper="haiku"),
    "sonnet": Config(name="sonnet", mapper="sonnet"),
    "haiku_agent": Config(name="haiku_agent", mapper="haiku", agent=True),
    "sonnet_agent": Config(name="sonnet_agent", mapper="sonnet", agent=True),
    "haiku_agent_batch": Config(name="haiku_agent_batch", mapper="haiku", agent=True, batch=True),
    "sonnet_agent_batch": Config(name="sonnet_agent_batch", mapper="sonnet", agent=True, batch=True),
}


class FileOutcome(BaseModel):
    file: str
    source: str
    traps: list[str] = Field(default_factory=list)
    status: str  # auto | answered | manual
    route: list[str] = Field(default_factory=list)  # what happened, in order
    human_minutes: float = 0.0
    questions: int = 0
    model_calls: int = 0
    model_cost_usd: float = 0.0
    model_latency_s: float = 0.0
    compute_s: float = 0.0
    time_s: float = 0.0
    saved_mapping_hits: int = 0
    fingerprints: dict[int, str] = Field(default_factory=dict)
    mappings: dict[int, Mapping] = Field(default_factory=dict)
    auto_rows: list[dict[str, Any]] = Field(default_factory=list)  # output if it had been imported with no person
    final_rows: list[dict[str, Any]] = Field(default_factory=list)  # imported output
    validation: Validation | None = None
    auto_validation_passed: bool = False
    min_confidence: float | None = None
    agent: dict[str, Any] | None = None
    queue_items: list[str] = Field(default_factory=list)


class Context(BaseModel):
    """What the pipeline needs besides the file."""

    model_config = {"arbitrary_types_allowed": True}

    config: Config
    store: MappingStore
    queue: HumanQueue
    client: Any = None  # CachedClient, or a test double with the same create()
    human: SimulatedHuman | None = None
    traces_dir: Path | None = None
    on_event: Any = None  # optional callable(dict): the web app streams these to show the flow

    def emit(self, kind: str, **data: Any) -> None:
        if self.on_event is not None:
            self.on_event({"kind": kind, **data})


def validation_event(v: Validation | None, err: str | None) -> dict[str, Any]:
    if v is None:
        return {"passed": False, "error": err}
    return {
        "passed": v.passed, "rows_in": v.rows_in, "rows_out": v.rows_out, "dropped": v.rows_dropped,
        "quarantined": v.rows_quarantined, "bad_share": v.bad_share, "drop_reasons": v.drop_reasons,
        "issues": [f"{i.field}: {i.message}" for i in v.column_issues][:6],
        "top_rules": dict(sorted(v.rule_counts.items(), key=lambda x: -x[1])[:4]),
    }


class Tally:
    """Collects model responses for one file: cost, calls and latency."""

    def __init__(self) -> None:
        self.responses: list[LLMResponse] = []

    def add(self, r: LLMResponse) -> None:
        self.responses.append(r)

    @property
    def cost(self) -> float:
        return sum(r.cost_usd for r in self.responses)

    @property
    def latency(self) -> float:
        return sum(r.latency_s for r in self.responses)

    @property
    def fresh_latency(self) -> float:
        return sum(r.latency_s for r in self.responses if not r.cached)


def run_and_validate(raw: RawFile, mappings: dict[int, Mapping]) -> tuple[Validation | None, list[dict[str, Any]], str | None]:
    try:
        result = run_file(raw, mappings)
    except MappingError as e:
        return None, [], str(e)
    v, good = validate(raw, mappings, result)
    return v, [r.values for r in good], None


def low_confidence_questions(mapping: Mapping) -> list[Question]:
    """Questions for every field under the bar: the mapper's own, plus one per field it did not ask about."""
    asked = {q.field.value for q in mapping.questions if q.field is not None}
    qs = [q for q in mapping.questions if q.field is not None]
    for fm in mapping.fields:
        if fm.confidence is not None and fm.confidence < AUTO_CONFIDENCE and fm.field.value not in asked:
            qs.append(Question(
                field=fm.field, question=f"Is this the right source and steps for {fm.field.value}?",
                why_unsure=f"mapper confidence {fm.confidence:.2f}: {fm.reason}",
                candidates=[Candidate(label="mapper's choice", source_column=fm.source_column, steps=fm.steps)],
            ))
    # Keep only questions about fields still under the bar.
    low = {fm.field.value for fm in mapping.fields if fm.confidence is not None and fm.confidence < AUTO_CONFIDENCE}
    return [q for q in qs if q.field is not None and q.field.value in low]


def process_file(path: Path, source: str, ctx: Context, truth_rows: list[dict[str, Any]] | None = None,
                 traps: list[str] | None = None) -> FileOutcome:
    t_start = time.monotonic()
    tally = Tally()
    cfg = ctx.config
    name = Path(path).name
    raw = read_file(path)
    masker = Masker(salt=name)
    out = FileOutcome(file=name, source=source, traps=traps or [], status="auto")
    ctx.emit("read", file=name, encoding=raw.encoding, delimiter=raw.delimiter, lines=raw.n_lines, notes=raw.notes,
             segments=[{"index": s.index, "role": s.role, "rows": len(s.rows), "columns": len(s.columns),
                        "has_header": s.has_header, "header_rows": s.header_rows, "why": s.split_reason}
                       for s in raw.segments])

    mappings: dict[int, Mapping] = {}
    fresh: set[int] = set()  # segments mapped in this run (not from a saved mapping)
    for seg in raw.flight_segments:
        fp = fingerprint(source, seg)
        out.fingerprints[seg.index] = fp
        saved = ctx.store.get_approved(fp)
        ctx.emit("fingerprint", file=name, segment=seg.index, fingerprint=fp, known=saved is not None)
        if saved is not None:
            mappings[seg.index] = saved.mapping
            out.saved_mapping_hits += 1
            out.route.append(f"seg{seg.index}: saved mapping {fp}")
            ctx.emit("saved", file=name, segment=seg.index, fingerprint=fp, approved_by=saved.approved_by)

    def mapper_call(seg_index: int, previous: Mapping | None = None, errors: str | None = None) -> Mapping | None:
        seg = next(s for s in raw.segments if s.index == seg_index)
        if cfg.mapper == "baseline":
            m = baseline_mapping(seg)
            ctx.emit("mapper", file=name, segment=seg_index, via="rules", retry=previous is not None, cost=0.0,
                     matched=sum(1 for f in m.fields if f.source_column), fields=len(m.fields))
            return m
        assert ctx.client is not None and cfg.model is not None
        res = map_segment(ctx.client, cfg.model, source, seg, masker, name, previous, errors, batch=cfg.batch)
        tally.add(res.response)
        r = res.response
        ctx.emit("mapper", file=name, segment=seg_index, via="claude", model=cfg.model, batch=cfg.batch,
                 retry=previous is not None, cached=r.cached, cost=round(r.cost_usd, 6), latency=r.latency_s,
                 tokens_in=r.usage.input_tokens, tokens_out=r.usage.output_tokens,
                 min_confidence=res.mapping.min_confidence() if res.mapping else None,
                 low_fields=[f.field.value for f in res.mapping.fields if (f.confidence or 0) < AUTO_CONFIDENCE] if res.mapping else [],
                 error=res.error)
        return res.mapping

    def map_unknown(seg_indexes: list[int]) -> None:
        for si in seg_indexes:
            m = mapper_call(si)
            out.route.append(f"seg{si}: {cfg.mapper} mapper" + ("" if m else " (no usable output)"))
            if m is not None:
                mappings[si] = m
                fresh.add(si)

    map_unknown([s.index for s in raw.flight_segments if s.index not in mappings])
    v, rows, err = (None, [], "a segment has no mapping") if len(mappings) < len(raw.flight_segments) else run_and_validate(raw, mappings)
    ctx.emit("validate", file=name, stage="first", **validation_event(v, err))

    # A saved mapping that no longer fits (the export changed) is treated as unknown.
    if (v is None or not v.passed) and out.saved_mapping_hits:
        stale = [si for si in mappings if si not in fresh]
        out.route.append("saved mapping failed validation; mapping again")
        for si in stale:
            del mappings[si]
        map_unknown(stale)
        v, rows, err = (None, [], "a segment has no mapping") if len(mappings) < len(raw.flight_segments) else run_and_validate(raw, mappings)
        ctx.emit("validate", file=name, stage="after remapping a stale layout", **validation_event(v, err))

    # Retry once with the errors.
    if (v is None or not v.passed) and cfg.mapper != "baseline":
        errors = err or (v.error_summary() if v else "")
        out.route.append("retry with validation errors")
        ctx.emit("retry", file=name, errors=errors[:600])
        for seg in raw.flight_segments:
            si = seg.index
            m = mapper_call(si, previous=mappings.get(si), errors=errors) if si in mappings else mapper_call(si)
            if m is not None:
                mappings[si] = m
                fresh.add(si)
        v, rows, err = (None, [], "a segment has no mapping") if len(mappings) < len(raw.flight_segments) else run_and_validate(raw, mappings)
        ctx.emit("validate", file=name, stage="after retry", **validation_event(v, err))

    # Fails twice: the agent loop for hard files.
    if (v is None or not v.passed) and cfg.agent:
        from logbook.agent import run_agent

        errors = err or (v.error_summary() if v else "")
        assert ctx.client is not None and cfg.model is not None
        for seg in raw.flight_segments:
            ares = run_agent(
                ctx.client, cfg.model, source, raw, seg, dict(mappings), masker, name,
                start_mapping=mappings.get(seg.index), errors=errors, human=ctx.human,
                trace_dir=ctx.traces_dir, on_event=ctx.on_event,
            )
            for r in ares.responses:
                tally.add(r)
            out.questions += ares.questions_asked
            out.human_minutes += ares.questions_asked * MINUTES_PER_QUESTION
            out.agent = (out.agent or {}) | {f"seg{seg.index}": ares.summary()}
            out.route.append(f"seg{seg.index}: agent {ares.status} after {ares.steps} steps")
            best = ares.mapping or ares.best_mapping
            if best is not None:
                mappings[seg.index] = best
                fresh.add(seg.index)
        v, rows, err = (None, [], "a segment has no mapping") if len(mappings) < len(raw.flight_segments) else run_and_validate(raw, mappings)
        ctx.emit("validate", file=name, stage="after agent", **validation_event(v, err))

    out.auto_rows = rows if (v is not None) else []
    out.auto_validation_passed = bool(v and v.passed)
    confs = [m.min_confidence() for m in mappings.values()]
    confs_known = [c for c in confs if c is not None]
    out.min_confidence = min(confs_known) if confs_known else None
    sure = cfg.mapper == "baseline" or (confs_known and min(confs_known) >= AUTO_CONFIDENCE and None not in confs)
    touched_by_agent = out.questions > 0
    ctx.emit("route", file=name, valid=bool(v and v.passed), sure=bool(sure), min_confidence=out.min_confidence,
             threshold=AUTO_CONFIDENCE, decision="import" if (v is not None and v.passed and sure) else "people")

    if v is not None and v.passed and sure:
        out.status = "answered" if touched_by_agent else "auto"
        out.final_rows = rows
        out.validation = v
        for si in fresh:
            seg = next(s for s in raw.segments if s.index == si)
            ctx.store.approve(out.fingerprints[si], source, seg, mappings[si], by="auto" if not touched_by_agent else "agent + person", file=name)
        out.route.append("imported automatically" if not touched_by_agent else "imported after agent questions")
    else:
        handled = ask_people(raw, source, mappings, v, out, ctx, fresh) if mappings else False
        if not handled:
            out.status = "manual"
            out.human_minutes += MINUTES_PER_MANUAL_FILE
            out.final_rows = list(truth_rows) if truth_rows is not None else []
            out.route.append("sent whole to a person")
            ctx.emit("manual", file=name, minutes=MINUTES_PER_MANUAL_FILE)
    out.mappings = mappings
    out.model_calls = len(tally.responses)
    out.model_cost_usd = round(tally.cost, 6)
    out.model_latency_s = round(tally.latency, 3)
    wall = time.monotonic() - t_start
    out.compute_s = round(max(0.0, wall - tally.fresh_latency), 3)
    out.time_s = round(out.compute_s + out.model_latency_s, 3)
    ctx.emit("done", file=name, status=out.status, route=out.route, cost=out.model_cost_usd, calls=out.model_calls,
             minutes=out.human_minutes, questions=out.questions, time_s=out.time_s, rows=len(out.final_rows))
    log.info("%s: status=%s minutes=%.0f cost=$%.4f time=%.1fs route=%s", name, out.status, out.human_minutes,
             out.model_cost_usd, out.time_s, " > ".join(out.route))
    return out


def ask_people(raw: RawFile, source: str, mappings: dict[int, Mapping], v: Validation | None,
               out: FileOutcome, ctx: Context, fresh: set[int]) -> bool:
    """Put the questions in the queue. With a simulated human, answer them now and re-check.
    Return True if the file was imported after the answers."""
    items: list[tuple[int, QueueItem, Question]] = []
    for seg in raw.flight_segments:
        m = mappings.get(seg.index)
        if m is None:
            return False
        profiles = profile_segment(seg, Masker(salt=out.file))
        for q in low_confidence_questions(m):
            item = QueueItem(
                id=item_id(out.file, seg.index, q.field.value if q.field else None, q.question),
                file=out.file, segment=seg.index, fingerprint=out.fingerprints[seg.index],
                field=q.field.value if q.field else None, question=q.question, why_unsure=q.why_unsure,
                evidence=evidence_for(seg, q.field.value if q.field else None, m, profiles),
                candidates=q.candidates,
            )
            items.append((seg.index, ctx.queue.add(item), q))
            out.queue_items.append(item.id)
    if not items:
        out.route.append("validation failed and there is nothing to ask")
        return False
    out.route.append(f"{len(items)} questions to the queue")
    ctx.emit("queue", file=out.file, questions=[{"field": it.field, "question": it.question, "why": it.why_unsure} for _, it, _ in items])
    if ctx.human is None:
        out.status = "pending"
        for seg in raw.flight_segments:
            ctx.store.save_pending(out.fingerprints[seg.index], source, seg, mappings[seg.index], raw.path)
        return True
    answers: dict[int, list[Answer]] = {}
    for si, item, q in items:
        chosen, text = ctx.human.answer(raw, mappings, si, item.field, item.candidates)
        ctx.queue.record_answer(item, chosen, text, by=ctx.human.name)
        ctx.emit("answer", file=out.file, field=item.field, answer=text, minutes=MINUTES_PER_QUESTION)
        out.questions += 1
        out.human_minutes += MINUTES_PER_QUESTION
        if chosen is not None and item.field is not None:
            mappings[si] = apply_answer(mappings[si], item.field, chosen)
            answers.setdefault(si, []).append(Answer(question=item.question, field=item.field, answer=text,
                                                     by=ctx.human.name, at=item.answered_at or ""))
    v2, rows, err2 = run_and_validate(raw, mappings)
    ctx.emit("validate", file=out.file, stage="after answers", **validation_event(v2, err2))
    if v2 is None or not v2.passed:
        out.route.append("still fails after the answers")
        return False
    out.status = "answered"
    out.final_rows = rows
    out.validation = v2
    for seg in raw.flight_segments:
        if seg.index in fresh or seg.index in answers:
            ctx.store.approve(out.fingerprints[seg.index], source, seg, mappings[seg.index], by=ctx.human.name,
                              file=out.file, answers=answers.get(seg.index))
    out.route.append("imported after answers")
    return True


# ------------------------------------------------------------------- live mode (no simulated human)

LIVE_DIR = Path(__file__).resolve().parents[2] / "runs" / "live"


def live_context(config: str) -> Context:
    return Context(config=CONFIGS[config], store=MappingStore(LIVE_DIR / "mappings"),
                   queue=HumanQueue(LIVE_DIR / "queue.json"), client=CachedClient(), traces_dir=LIVE_DIR / "traces")


def main() -> None:
    """Import files as production would: questions wait in runs/live/queue.json for a person.

    uv run python -m logbook.pipeline <file> --source <app> [--config haiku]
    """
    import argparse
    import json

    logging.basicConfig(level=logging.INFO, format="%(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)
    ap = argparse.ArgumentParser()
    ap.add_argument("files", nargs="+", type=Path)
    ap.add_argument("--source", required=True)
    ap.add_argument("--config", default="haiku", choices=sorted(CONFIGS))
    args = ap.parse_args()
    ctx = live_context(args.config)
    for f in args.files:
        o = process_file(f, args.source, ctx)
        if o.status in ("auto", "answered"):
            (LIVE_DIR / "imported").mkdir(parents=True, exist_ok=True)
            (LIVE_DIR / "imported" / f"{o.file}.json").write_text(json.dumps(o.final_rows, indent=1))
        print(f"{o.file}: {o.status}; {len(o.queue_items)} questions; route: {' > '.join(o.route)}")


if __name__ == "__main__":
    main()
