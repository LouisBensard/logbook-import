"""Apply a mapping to every row, by looking up steps in the menu.

An unknown step raises UnknownStepError. A step that cannot handle a value
marks the row as bad; the validator then quarantines it.
"""

from __future__ import annotations

import datetime as dt
import logging
from typing import Any

from pydantic import BaseModel, Field

from logbook.read import RawFile, Segment
from logbook.schema import FIELD_TYPES, FIELDS, normalize_value
from logbook.steps import (
    DEFAULT_DEDUPE_KEYS,
    Mapping,
    RowStepName,
    StepError,
    StepName,
    dedupe_key,
    get_step,
    is_blank_row,
    is_totals_row,
)

log = logging.getLogger(__name__)


class MappingError(ValueError):
    """The mapping cannot be applied to this segment at all."""


class OutRow(BaseModel):
    line: int
    segment: int
    values: dict[str, Any]
    errors: list[str] = Field(default_factory=list)  # "field: message"


class Drop(BaseModel):
    line: int
    reason: str


class RunResult(BaseModel):
    rows_in: int
    rows: list[OutRow]
    drops: list[Drop]


def coerce(field: str, value: Any) -> Any:
    """Turn a step result into the field's type, then normalize it."""
    kind = FIELD_TYPES[field]
    if kind == "hours":
        if value is None or (isinstance(value, str) and not value.strip()):
            return 0.0
        try:
            return normalize_value(field, float(str(value).strip()) if isinstance(value, str) else value)
        except ValueError as e:
            raise StepError(f"{value!r} is not decimal hours") from e
    if kind == "int":
        if value is None or (isinstance(value, str) and not value.strip()):
            return 0
        try:
            f = float(value)
        except (TypeError, ValueError) as e:
            raise StepError(f"{value!r} is not a whole number") from e
        if f != int(f):
            raise StepError(f"{value!r} is not a whole number")
        return int(f)
    if kind == "date":
        if value is None or not str(value).strip():
            raise StepError("missing date")
        try:
            return dt.date.fromisoformat(str(value).strip()).isoformat()
        except ValueError as e:
            raise StepError(f"{value!r} is not an ISO date; use parse_date") from e
    return normalize_value(field, value)


def check_steps(mapping: Mapping) -> None:
    for fm in mapping.fields:
        for call in fm.steps:
            get_step(call.step)  # raises UnknownStepError
    for rs in mapping.row_steps:
        RowStepName(rs.step)


def map_row(raw: list[str], columns: list[str], mapping: Mapping) -> tuple[dict[str, Any], list[str]]:
    values: dict[str, Any] = {}
    errors: list[str] = []
    for field in FIELDS:
        fm = mapping.get(field)
        try:
            if fm is None:
                value: Any = None
            else:
                if fm.source_column is not None:
                    value = raw[columns.index(fm.source_column)]
                else:
                    value = None
                for call in fm.steps:
                    value = get_step(call.step)(value, call.params)
            values[field] = coerce(field, value)
        except StepError as e:
            values[field] = None
            errors.append(f"{field}: {e}")
    return values, errors


def run_segment(seg: Segment, mapping: Mapping) -> RunResult:
    check_steps(mapping)
    for fm in mapping.fields:
        if fm.source_column is not None and fm.source_column not in seg.columns:
            raise MappingError(f"{fm.field.value}: column {fm.source_column!r} is not in the file")
        if fm.source_column is None and fm.steps and fm.steps[0].step not in (StepName.constant, StepName.skip):
            raise MappingError(f"{fm.field.value}: step {fm.steps[0].step.value} needs a source column")
    row_steps = {rs.step for rs in mapping.row_steps}
    rows: list[OutRow] = []
    drops: list[Drop] = []
    for raw, line in zip(seg.rows, seg.line_numbers):
        if is_blank_row(raw):
            if RowStepName.drop_blank_rows in row_steps:
                drops.append(Drop(line=line, reason="blank row"))
                continue
        elif RowStepName.drop_totals_row in row_steps and is_totals_row(raw):
            drops.append(Drop(line=line, reason="totals row"))
            continue
        values, errors = map_row(raw, seg.columns, mapping)
        rows.append(OutRow(line=line, segment=seg.index, values=values, errors=errors))
    return RunResult(rows_in=len(seg.rows), rows=rows, drops=drops)


def run_file(raw: RawFile, mappings: dict[int, Mapping]) -> RunResult:
    """Run every flight segment with its mapping, then dedupe across segments."""
    rows_in = 0
    rows: list[OutRow] = []
    drops: list[Drop] = []
    dedupe_keys = None
    for seg in raw.flight_segments:
        mapping = mappings[seg.index]
        res = run_segment(seg, mapping)
        rows_in += res.rows_in
        rows += res.rows
        drops += res.drops
        for rs in mapping.row_steps:
            if rs.step == RowStepName.dedupe:
                dedupe_keys = rs.keys or DEFAULT_DEDUPE_KEYS
    if dedupe_keys is not None:
        seen: dict[tuple[Any, ...], int] = {}
        kept: list[OutRow] = []
        for r in rows:
            if r.errors:
                kept.append(r)
                continue
            key = dedupe_key(r.values, dedupe_keys)
            if key in seen:
                drops.append(Drop(line=r.line, reason=f"duplicate of line {seen[key]}"))
            else:
                seen[key] = r.line
                kept.append(r)
        rows = kept
    log.info("run %s: rows in=%d out=%d dropped=%d", raw.path, rows_in, len(rows), len(drops))
    return RunResult(rows_in=rows_in, rows=rows, drops=drops)
