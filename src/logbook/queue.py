"""Human question queue, and the simulated human used by the evals.

Each question has evidence (the column profile, sample values and why the
system is unsure) and candidate answers. An answer is saved to the layout's
saved mapping, so the same question never comes back for that layout.

The simulated human answers from the ground truth: it picks the candidate
that gives correct values; if no candidate is right, it gives the right
mapping as a free-text answer, like a support person who looked at the file.
Each answer costs 1 human minute. A file sent whole to a person costs 20.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import json
import logging
from pathlib import Path
from typing import Any

from pydantic import BaseModel, Field

from logbook.read import RawFile, Segment, column_values, infer_type
from logbook.schema import AIRPORT_FIELDS, HOUR_FIELDS, INT_FIELDS
from logbook.steps import (
    Candidate,
    DurationUnit,
    FieldMapping,
    Mapping,
    PatternName,
    StepCall,
    StepName,
    StepParams,
)

log = logging.getLogger(__name__)

MINUTES_PER_QUESTION = 1.0
MINUTES_PER_MANUAL_FILE = 20.0


class QueueItem(BaseModel):
    id: str
    file: str
    segment: int
    fingerprint: str
    field: str | None
    question: str
    why_unsure: str
    evidence: dict[str, Any] = Field(default_factory=dict)
    candidates: list[Candidate] = Field(default_factory=list)
    status: str = "pending"  # pending | answered
    answer: str | None = None
    chosen: Candidate | None = None
    answered_by: str | None = None
    answered_at: str | None = None
    created_at: str = Field(default_factory=lambda: dt.datetime.now(dt.UTC).isoformat(timespec="seconds"))


def item_id(file: str, segment: int, field: str | None, question: str) -> str:
    return hashlib.sha256(f"{file}|{segment}|{field}|{question}".encode()).hexdigest()[:12]


class HumanQueue:
    """A JSON file of questions. A review screen (or the simulated human) reads and answers it."""

    def __init__(self, path: Path) -> None:
        self.path = Path(path)
        self.items: list[QueueItem] = []
        if self.path.exists():
            self.items = [QueueItem.model_validate(x) for x in json.loads(self.path.read_text())]

    def save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(json.dumps([i.model_dump(mode="json") for i in self.items], indent=2))

    def add(self, item: QueueItem) -> QueueItem:
        existing = next((i for i in self.items if i.id == item.id), None)
        if existing is not None:
            return existing
        self.items.append(item)
        self.save()
        return item

    def pending(self) -> list[QueueItem]:
        return [i for i in self.items if i.status == "pending"]

    def record_answer(self, item: QueueItem, chosen: Candidate | None, answer: str, by: str) -> None:
        item.status = "answered"
        item.chosen = chosen
        item.answer = answer
        item.answered_by = by
        item.answered_at = dt.datetime.now(dt.UTC).isoformat(timespec="seconds")
        self.save()


def apply_answer(mapping: Mapping, field: str, chosen: Candidate) -> Mapping:
    """Return a copy of the mapping with the answered field replaced. A person's answer is sure."""
    m = mapping.model_copy(deep=True)
    for i, fm in enumerate(m.fields):
        if fm.field.value == field:
            m.fields[i] = FieldMapping(
                field=fm.field, source_column=chosen.source_column, steps=chosen.steps,
                confidence=1.0, reason=f"answered by a person: {chosen.label}",
            )
    return m


def evidence_for(seg: Segment, field: str | None, mapping: Mapping, profiles: list[Any]) -> dict[str, Any]:
    fm = mapping.get(field) if field else None
    cols = [c for c in {fm.source_column if fm else None} if c]
    prof = [p.model_dump() for p in profiles if p.name in cols]
    return {
        "current_mapping": fm.model_dump(mode="json") if fm else None,
        "confidence": fm.confidence if fm else None,
        "column_profiles": prof,
    }


# ------------------------------------------------------------------- simulated human

DATE_FORMATS = [
    "%Y-%m-%d", "%m/%d/%Y", "%d/%m/%Y", "%d.%m.%Y", "%m/%d/%y", "%d/%m/%y", "%Y-%m-%d %H:%M",
    "%d-%b-%Y", "%Y/%m/%d",
]


def oracle_options(seg: Segment, field: str) -> list[Candidate]:
    """Every reasonable (column, steps) choice for a field: what a person could pick."""
    opts: list[Candidate] = []
    for col in seg.columns:
        itype = infer_type(column_values(seg, col))
        if field == "date" and itype == "date":
            for fmt in DATE_FORMATS:
                opts.append(Candidate(label=f"{col} as {fmt}", source_column=col,
                                      steps=[StepCall(step=StepName.parse_date, params=StepParams(format=fmt))]))
        elif field in HOUR_FIELDS and itype in ("decimal", "integer", "duration_hhmm", "empty"):
            for unit in DurationUnit:
                opts.append(Candidate(label=f"{col} as {unit.value} hours", source_column=col,
                                      steps=[StepCall(step=StepName.parse_duration, params=StepParams(unit=unit))]))
        elif field in INT_FIELDS and itype in ("integer", "slash_pair", "empty"):
            for pat in (PatternName.integer, PatternName.day_of_day_night, PatternName.night_of_day_night):
                opts.append(Candidate(label=f"{col} {pat.value}", source_column=col,
                                      steps=[StepCall(step=StepName.parse_landings, params=StepParams(pattern=pat))]))
        elif field in AIRPORT_FIELDS:
            fix = StepCall(step=StepName.fix_airport_code)
            part = 0 if field == "from_airport" else -1
            if itype == "airport_code":
                opts.append(Candidate(label=f"{col}", source_column=col, steps=[StepCall(step=StepName.rename), fix]))
            if itype in ("route", "text"):
                for sep in ("-", " "):
                    opts.append(Candidate(label=f"{col} split '{sep}'", source_column=col,
                                          steps=[StepCall(step=StepName.split, params=StepParams(separator=sep, part=part)), fix]))
                pat = PatternName.route_from if field == "from_airport" else PatternName.route_to
                opts.append(Candidate(label=f"{col} route in text", source_column=col,
                                      steps=[StepCall(step=StepName.extract_from_remarks, params=StepParams(pattern=pat)), fix]))
        elif field in ("aircraft_type", "tail_number", "remarks") and itype not in ("empty",):
            opts.append(Candidate(label=col, source_column=col, steps=[StepCall(step=StepName.rename)]))
    opts.append(Candidate(label="skip", source_column=None, steps=[StepCall(step=StepName.skip)]))
    return opts


class SimulatedHuman:
    """Answers queue questions from the ground truth."""

    name = "simulated human"

    def __init__(self, truth: list[dict[str, Any]]) -> None:
        self.truth = truth
        self.minutes = 0.0
        self.answers = 0

    def _field_accuracy(self, raw: RawFile, mappings: dict[int, Mapping], seg_index: int, field: str, cand: Candidate) -> float:
        from logbook.evals import field_accuracy_for  # lazy: evals imports the pipeline

        trial = dict(mappings)
        trial[seg_index] = apply_answer(mappings[seg_index], field, cand)
        return field_accuracy_for(raw, trial, self.truth, field, seg_index)

    def answer(
        self, raw: RawFile, mappings: dict[int, Mapping], seg_index: int, field: str | None,
        candidates: list[Candidate],
    ) -> tuple[Candidate | None, str]:
        """Return (chosen candidate or None, answer text). Costs one minute."""
        self.minutes += MINUTES_PER_QUESTION
        self.answers += 1
        if field is None:
            return None, "no change"
        seg = next(s for s in raw.segments if s.index == seg_index)
        scored = []
        for c in candidates:
            try:
                scored.append((self._field_accuracy(raw, mappings, seg_index, field, c), c, "candidate"))
            except Exception as e:  # a candidate that cannot run is a wrong candidate
                log.debug("candidate %s failed: %s", c.label, e)
        best = max(scored, key=lambda x: x[0], default=None)
        if best is None or best[0] < 0.99:
            for c in oracle_options(seg, field):
                try:
                    scored.append((self._field_accuracy(raw, mappings, seg_index, field, c), c, "free text"))
                except Exception as e:
                    log.debug("option %s failed: %s", c.label, e)
            best = max(scored, key=lambda x: x[0], default=None)
        if best is None:
            return None, "could not answer"
        acc, cand, kind = best
        text = f"{kind}: {cand.label}" if kind == "candidate" else (
            f"free text: use column {cand.source_column!r} with steps "
            + ", ".join(f"{s.step.value}({', '.join(f'{k}={v}' for k, v in s.params.model_dump(exclude_none=True).items())})" for s in cand.steps)
        )
        log.info("simulated human answered %s: %s (field accuracy %.3f)", field, text, acc)
        return cand, text
