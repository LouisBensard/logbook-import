"""File, column and row checks.

- Row checks: the field rules and cross-field rules of the target schema.
- Column checks: share of bad values per field, hours that look like h.mm,
  required fields that were skipped, mapped columns that came out all zero.
- File checks: rows in = rows out + rows dropped (each drop has a reason),
  and a file fails if more than 2% of its rows break a rule.
Bad rows go to quarantine, with the reason.
"""

from __future__ import annotations

import datetime as dt
import logging
import re
from collections import Counter, defaultdict
from typing import Any

from pydantic import BaseModel, Field

from logbook.read import RawFile
from logbook.runner import Drop, OutRow, RunResult
from logbook.schema import (
    HOUR_FIELDS,
    ICAO_RE,
    INT_FIELDS,
    MIN_DATE,
    SUB_HOUR_FIELDS,
    TAIL_RE,
    today,
)
from logbook.steps import DEFAULT_DEDUPE_KEYS, DurationUnit, Mapping, RowStepName, StepName, dedupe_key

log = logging.getLogger(__name__)

MAX_BAD_SHARE = 0.02
REQUIRED_FIELDS = ["date", "aircraft_type", "tail_number", "from_airport", "to_airport", "total_time"]


class ColumnIssue(BaseModel):
    field: str
    message: str
    blocking: bool = True


class Validation(BaseModel):
    rows_in: int
    rows_out: int
    rows_dropped: int
    rows_quarantined: int
    accounting_ok: bool
    bad_share: float
    passed: bool
    drop_reasons: dict[str, int]
    rule_counts: dict[str, int]
    column_issues: list[ColumnIssue] = Field(default_factory=list)
    quarantine: list[Drop] = Field(default_factory=list)

    def error_summary(self, max_items: int = 12) -> str:
        """Short text for the mapper retry and for people."""
        lines = [
            f"rows in {self.rows_in}, imported {self.rows_out}, dropped {self.rows_dropped}, "
            f"quarantined {self.rows_quarantined} ({self.bad_share:.1%} bad; limit {MAX_BAD_SHARE:.0%})"
        ]
        for ci in self.column_issues:
            lines.append(f"- column check: {ci.field}: {ci.message}")
        for rule, n in sorted(self.rule_counts.items(), key=lambda x: -x[1])[:max_items]:
            lines.append(f"- {n} rows: {rule}")
        if not self.accounting_ok:
            lines.append("- row accounting does not balance")
        return "\n".join(lines)


def row_rule_errors(v: dict[str, Any]) -> list[str]:
    """Field and cross-field rules from the target schema."""
    errs: list[str] = []
    d = v.get("date")
    if d is not None:
        day = dt.date.fromisoformat(d)
        if not (MIN_DATE <= day <= today()):
            errs.append("date: outside 1970-01-01..today")
    if not v.get("aircraft_type"):
        errs.append("aircraft_type: blank")
    if not TAIL_RE.match(v.get("tail_number") or ""):
        errs.append("tail_number: not N + 1-5 letters or digits")
    for f in ("from_airport", "to_airport"):
        if not ICAO_RE.match(v.get(f) or ""):
            errs.append(f"{f}: not a 4-letter ICAO code")
    total = v.get("total_time")
    if total is not None:
        if not (0.1 <= total <= 15.0):
            errs.append("total_time: outside 0.1..15.0")
        for f in SUB_HOUR_FIELDS:
            x = v.get(f)
            if x is not None and not (0 <= x <= total + 1e-9):
                errs.append(f"{f}: outside 0..total_time")
        pic, dual = v.get("pic") or 0, v.get("dual_received") or 0
        if pic + dual > total + 0.1 + 1e-9:
            errs.append("pic + dual_received > total_time + 0.1")
        if total > 0 and (v.get("day_landings") or 0) + (v.get("night_landings") or 0) < 1:
            errs.append("landings: day + night < 1 on a flight")
    for f in INT_FIELDS:
        x = v.get(f)
        if x is not None and x < 0:
            errs.append(f"{f}: negative")
    if (v.get("night") or 0) == 0 and (v.get("night_landings") or 0) > 0:
        errs.append("night_landings > 0 with night = 0")
    return errs


def column_issues(raw: RawFile, mappings: dict[int, Mapping], rows: list[OutRow]) -> list[ColumnIssue]:
    issues: list[ColumnIssue] = []
    n = max(1, len(rows))
    by_field: Counter[str] = Counter()
    for r in rows:
        for e in r.errors:
            by_field[e.split(":", 1)[0]] += 1
    for field, k in by_field.items():
        if k / n > MAX_BAD_SHARE:
            issues.append(ColumnIssue(field=field, message=f"{k} of {n} values fail to parse"))
    for seg in raw.flight_segments:
        m = mappings[seg.index]
        for field in REQUIRED_FIELDS:
            fm = m.get(field)
            if fm is None or all(c.step == StepName.skip for c in fm.steps):
                issues.append(ColumnIssue(field=field, message=f"required field is skipped (segment {seg.index})"))
        for field in HOUR_FIELDS:
            fm = m.get(field)
            if fm is None or fm.source_column is None:
                continue
            values = [r[seg.columns.index(fm.source_column)] for r in seg.rows if any(r)]
            nonblank = [x for x in values if x.strip()]
            decimal = not any(c.step == StepName.parse_duration and c.params.unit == DurationUnit.hhmm for c in fm.steps)
            two_dp = [x for x in nonblank if re.fullmatch(r"\d{1,2}\.\d{2}", x.strip())]
            if decimal and nonblank and len(two_dp) >= 0.3 * len(nonblank) and all(int(x.split(".")[1]) < 60 for x in two_dp):
                issues.append(ColumnIssue(field=field, message=f"column '{fm.source_column}' looks like h.mm but is read as decimal hours"))
            nonzero_src = [x for x in nonblank if re.fullmatch(r"[0.:]+", x.strip()) is None]
            seg_rows = [r for r in rows if r.segment == seg.index and not r.errors]
            if len(nonzero_src) >= 5 and seg_rows and all((r.values.get(field) or 0) == 0 for r in seg_rows):
                issues.append(ColumnIssue(field=field, message=f"column '{fm.source_column}' has values but the field came out all zero"))
    return issues


def validate(raw: RawFile, mappings: dict[int, Mapping], result: RunResult) -> tuple[Validation, list[OutRow]]:
    """Check the run. Return the report and the good rows to import."""
    good: list[OutRow] = []
    quarantine: list[Drop] = []
    rule_counts: Counter[str] = Counter()
    for r in result.rows:
        errs = list(r.errors)
        if not r.errors:
            errs += row_rule_errors(r.values)
        if errs:
            for e in errs:
                rule_counts[re.sub(r"'[^']*'", "'…'", e)[:90]] += 1
            quarantine.append(Drop(line=r.line, reason="; ".join(errs)))
        else:
            good.append(r)
    issues = column_issues(raw, mappings, result.rows)
    seen: set[tuple[Any, ...]] = set()
    repeats = 0
    for r in good:
        k = dedupe_key(r.values, DEFAULT_DEDUPE_KEYS)
        repeats += k in seen
        seen.add(k)
    if repeats:
        has_dedupe = any(rs.step == RowStepName.dedupe for m in mappings.values() for rs in m.row_steps)
        issues.append(ColumnIssue(
            field="(rows)",
            message=f"{repeats} rows repeat an earlier flight (same date, tail, from, to, total)"
            + ("" if has_dedupe else "; add the dedupe row step"),
        ))
    rows_dropped = len(result.drops)
    accounting_ok = result.rows_in == len(good) + rows_dropped + len(quarantine)
    considered = max(1, len(result.rows))
    bad_share = len(quarantine) / considered
    passed = accounting_ok and bad_share <= MAX_BAD_SHARE and not any(i.blocking for i in issues) and len(good) > 0
    drop_reasons: dict[str, int] = defaultdict(int)
    for d in result.drops:
        drop_reasons[d.reason.split(" of line")[0]] += 1
    v = Validation(
        rows_in=result.rows_in, rows_out=len(good), rows_dropped=rows_dropped,
        rows_quarantined=len(quarantine), accounting_ok=accounting_ok, bad_share=round(bad_share, 4),
        passed=passed, drop_reasons=dict(drop_reasons), rule_counts=dict(rule_counts),
        column_issues=issues, quarantine=quarantine,
    )
    log.info(
        "validate %s: in=%d out=%d dropped=%d quarantined=%d passed=%s",
        raw.path, v.rows_in, v.rows_out, v.rows_dropped, v.rows_quarantined, v.passed,
    )
    return v, good
