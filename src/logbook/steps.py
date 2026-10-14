"""The fixed menu of mapping steps, and the mapping model.

A mapping says, for each target field: which source column to read, which
steps from this menu to apply (in order), and how sure the mapper is.
The model never writes code. It only picks steps and parameters from here.
"""

from __future__ import annotations

import datetime as dt
import itertools
import re
from enum import StrEnum
from typing import Any, Callable

from pydantic import BaseModel, ConfigDict, Field

from logbook.schema import AIRPORT_SET, FieldName


class StepName(StrEnum):
    rename = "rename"
    parse_date = "parse_date"
    parse_duration = "parse_duration"
    split = "split"
    parse_landings = "parse_landings"
    extract_from_remarks = "extract_from_remarks"
    fix_airport_code = "fix_airport_code"
    constant = "constant"
    skip = "skip"


class RowStepName(StrEnum):
    drop_totals_row = "drop_totals_row"
    drop_blank_rows = "drop_blank_rows"
    dedupe = "dedupe"


class DurationUnit(StrEnum):
    decimal = "decimal"
    hhmm = "hhmm"


class PatternName(StrEnum):
    # parse_landings patterns
    integer = "integer"
    day_of_day_night = "day_of_day_night"
    night_of_day_night = "night_of_day_night"
    # extract_from_remarks patterns
    route_from = "route_from"
    route_to = "route_to"
    approach_count = "approach_count"


LANDING_PATTERNS = {PatternName.integer, PatternName.day_of_day_night, PatternName.night_of_day_night}
REMARK_PATTERNS = {PatternName.route_from, PatternName.route_to, PatternName.approach_count}


# ------------------------------------------------------------------- mapping model


class StepParams(BaseModel):
    model_config = ConfigDict(extra="forbid")

    format: str | None = Field(None, description="parse_date: strptime format, e.g. %m/%d/%Y")
    unit: DurationUnit | None = Field(None, description="parse_duration: decimal or hhmm")
    separator: str | None = Field(None, description="split: separator; a single space means any whitespace")
    part: int | None = Field(None, description="split: 0-based part index; -1 is the last part")
    pattern: PatternName | None = Field(None, description="parse_landings or extract_from_remarks pattern name")
    value: str | None = Field(None, description="constant: the value")


class StepCall(BaseModel):
    model_config = ConfigDict(extra="forbid")

    step: StepName
    params: StepParams = Field(default_factory=StepParams)


class FieldMapping(BaseModel):
    model_config = ConfigDict(extra="forbid")

    field: FieldName
    source_column: str | None = Field(None, description="Exact source column name, or null")
    steps: list[StepCall]
    confidence: float | None = Field(None, description="0 to 1; null when the mapper gives none")
    reason: str = ""


class RowStep(BaseModel):
    model_config = ConfigDict(extra="forbid")

    step: RowStepName
    keys: list[FieldName] = Field(default_factory=list, description="dedupe: fields that identify a flight")


class Candidate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    label: str
    source_column: str | None
    steps: list[StepCall]


class Question(BaseModel):
    model_config = ConfigDict(extra="forbid")

    field: FieldName | None
    question: str
    why_unsure: str
    candidates: list[Candidate]


class Mapping(BaseModel):
    model_config = ConfigDict(extra="forbid")

    fields: list[FieldMapping]
    row_steps: list[RowStep]
    questions: list[Question] = Field(default_factory=list)

    def get(self, field: str) -> FieldMapping | None:
        return next((f for f in self.fields if f.field == field), None)

    def min_confidence(self) -> float | None:
        confs = [f.confidence for f in self.fields if f.confidence is not None]
        return min(confs) if confs else None


# ------------------------------------------------------------------- field steps


class StepError(ValueError):
    """A step could not handle a value."""


class UnknownStepError(KeyError):
    """The mapping names a step that is not on the menu."""


DATE_DIRECTIVES_RE = re.compile(r"^(%[YymdbBHMS]|[\s/\-.,:T])+$")


def step_rename(value: Any, p: StepParams) -> Any:
    return value


def step_parse_date(value: Any, p: StepParams) -> Any:
    if not p.format or not DATE_DIRECTIVES_RE.match(p.format):
        raise StepError(f"bad date format {p.format!r}")
    s = str(value or "").strip()
    if not s:
        raise StepError("blank date")
    try:
        return dt.datetime.strptime(s, p.format).date().isoformat()
    except ValueError as e:
        raise StepError(f"date {s!r} does not match {p.format}") from e


HHMM_FULL_RE = re.compile(r"^(\d{1,2})[:.](\d{1,2})$")


def step_parse_duration(value: Any, p: StepParams) -> Any:
    """decimal: '1.5' is 1.5 hours. hhmm: '1:30' is 1.5 hours.

    In an hhmm column '1.30' also means 1:30, and '1.3' (a spreadsheet that
    dropped the trailing zero) also means 1:30. Blank means 0.
    """
    s = str(value if value is not None else "").strip()
    if not s:
        return 0.0
    if p.unit == DurationUnit.decimal:
        try:
            return float(s.replace(",", "."))
        except ValueError as e:
            raise StepError(f"{s!r} is not a decimal duration") from e
    if p.unit == DurationUnit.hhmm:
        if re.fullmatch(r"\d{1,2}", s):
            return float(int(s))
        m = HHMM_FULL_RE.match(s)
        if not m:
            raise StepError(f"{s!r} is not an h:mm duration")
        hours, mins = m.group(1), m.group(2)
        minutes = int(mins) * 10 if len(mins) == 1 else int(mins)
        if minutes >= 60:
            raise StepError(f"{s!r} has {minutes} minutes")
        return int(hours) + minutes / 60
    raise StepError(f"unknown duration unit {p.unit!r}")


def step_split(value: Any, p: StepParams) -> Any:
    s = str(value or "").strip()
    if p.separator is None or p.part is None:
        raise StepError("split needs separator and part")
    parts = s.split() if p.separator == " " else [x.strip() for x in s.split(p.separator)]
    parts = [x for x in parts if x]
    if not parts:
        return ""
    try:
        return parts[p.part]
    except IndexError as e:
        raise StepError(f"{s!r} has no part {p.part}") from e


SLASH_RE = re.compile(r"^\s*(\d+)\s*/\s*(\d+)\s*$")


def step_parse_landings(value: Any, p: StepParams) -> Any:
    s = str(value if value is not None else "").strip()
    if p.pattern not in LANDING_PATTERNS:
        raise StepError(f"unknown landings pattern {p.pattern!r}")
    if not s:
        return 0
    if p.pattern == PatternName.integer:
        if not re.fullmatch(r"\d+(\.0)?", s):
            raise StepError(f"{s!r} is not a landing count")
        return int(float(s))
    m = SLASH_RE.match(s)
    if not m:
        raise StepError(f"{s!r} is not day/night landings")
    return int(m.group(1) if p.pattern == PatternName.day_of_day_night else m.group(2))


# Named, tested regexes for extract_from_remarks.
ROUTE_IN_TEXT_RE = re.compile(r"\b([A-Z][A-Z0-9]{2,3}(?:\s*[-–]\s*[A-Z][A-Z0-9]{2,3})+)\b")
APPROACH_COUNT_RE = re.compile(r"\b(\d+)\s*(?:x\s*)?(?:approach(?:es)?|apps?|ILS|RNAV|VOR)\b", re.I)


def remark_pattern(name: PatternName, text: str) -> Any:
    if name in (PatternName.route_from, PatternName.route_to):
        m = ROUTE_IN_TEXT_RE.search(text)
        if not m:
            return None
        codes = [c.strip() for c in re.split(r"[-–]", m.group(1))]
        return codes[0] if name == PatternName.route_from else codes[-1]
    if name == PatternName.approach_count:
        m = APPROACH_COUNT_RE.search(text)
        return int(m.group(1)) if m else 0
    raise StepError(f"unknown remarks pattern {name!r}")


def step_extract_from_remarks(value: Any, p: StepParams) -> Any:
    if p.pattern not in REMARK_PATTERNS:
        raise StepError(f"unknown remarks pattern {p.pattern!r}")
    found = remark_pattern(p.pattern, str(value or ""))
    if found is None:
        raise StepError(f"pattern {p.pattern.value} not found in remarks")
    return found


TYPO_SWAPS = {"0": "O", "1": "I", "5": "S", "8": "B"}


def fix_airport(code: str) -> str:
    """Return a known ICAO code. Fixes case, 3-letter FAA codes and digit-for-letter typos."""
    s = code.strip().upper()
    if not s:
        raise StepError("blank airport code")
    if len(s) == 3:
        s = "K" + s
    if s in AIRPORT_SET:
        return s
    spots = [i for i, ch in enumerate(s) if ch in TYPO_SWAPS]
    found = set()
    for r in range(1, len(spots) + 1):
        for combo in itertools.combinations(spots, r):
            t = list(s)
            for i in combo:
                t[i] = TYPO_SWAPS[t[i]]
            cand = "".join(t)
            if cand in AIRPORT_SET:
                found.add(cand)
    if len(found) == 1:
        return found.pop()
    raise StepError(f"airport code {code!r} is not in the known list")


def step_fix_airport_code(value: Any, p: StepParams) -> Any:
    return fix_airport(str(value or ""))


def step_constant(value: Any, p: StepParams) -> Any:
    return p.value


def step_skip(value: Any, p: StepParams) -> Any:
    return None


MENU: dict[str, Callable[[Any, StepParams], Any]] = {
    StepName.rename: step_rename,
    StepName.parse_date: step_parse_date,
    StepName.parse_duration: step_parse_duration,
    StepName.split: step_split,
    StepName.parse_landings: step_parse_landings,
    StepName.extract_from_remarks: step_extract_from_remarks,
    StepName.fix_airport_code: step_fix_airport_code,
    StepName.constant: step_constant,
    StepName.skip: step_skip,
}


def get_step(name: str) -> Callable[[Any, StepParams], Any]:
    try:
        return MENU[StepName(name)]
    except ValueError as e:
        raise UnknownStepError(f"step {name!r} is not on the menu") from e


# ------------------------------------------------------------------- row steps

TOTALS_RE = re.compile(r"^\s*(page\s+|grand\s+)?totals?\b|^\s*sum\b|^\s*carried forward", re.I)


def is_blank_row(row: list[str]) -> bool:
    return all(not str(c).strip() for c in row)


def is_totals_row(row: list[str]) -> bool:
    """A cell says 'Total' (or similar) and no cell holds a date: a flight row always has one."""
    from logbook.read import is_date_like

    cells = [str(c).strip() for c in row if str(c).strip()]
    return any(TOTALS_RE.match(c) for c in cells) and not any(is_date_like(c) for c in cells)


DEFAULT_DEDUPE_KEYS: list[FieldName] = [
    FieldName.date, FieldName.tail_number, FieldName.from_airport, FieldName.to_airport, FieldName.total_time,
]


def dedupe_key(row: dict[str, Any], keys: list[FieldName]) -> tuple[Any, ...]:
    return tuple(row.get(k.value) for k in keys)


# ------------------------------------------------------------------- docs for prompts and the runbook

STEP_DOCS: dict[str, str] = {
    "rename": "Copy the source column's value as is. Use for text, codes, plain integers and decimal hours.",
    "parse_date": "Parse a date with a strptime format in params.format, e.g. %Y-%m-%d, %m/%d/%Y, %d/%m/%Y, %d.%m.%Y, %m/%d/%y, %Y-%m-%d %H:%M.",
    "parse_duration": "Parse hours. params.unit=decimal ('1.5') or hhmm ('1:30'; in an hhmm column '1.30' and '1.3' also mean 1:30). Blank is 0.",
    "split": "Split the value on params.separator and keep params.part (0 = first, -1 = last). Separator ' ' means any whitespace. Use for routes like 'KSFO-KOAK'.",
    "parse_landings": "Parse landings. params.pattern=integer, day_of_day_night ('2/1' -> 2) or night_of_day_night ('2/1' -> 1). Blank is 0.",
    "extract_from_remarks": "Find a value in free text with a named regex. params.pattern=route_from or route_to (a route like 'KSFO-KOAK' in the text) or approach_count ('2 ILS').",
    "fix_airport_code": "Make a known 4-letter ICAO code: uppercase, add K to 3-letter codes, fix digit-for-letter typos like 'KSF0'. Put it after rename or split.",
    "constant": "Use params.value for every row. Set source_column to null.",
    "skip": "The source has no data for this field. Hours and counts become 0, text becomes empty. Set source_column to null.",
}
ROW_STEP_DOCS: dict[str, str] = {
    "drop_blank_rows": "Drop rows where every cell is empty.",
    "drop_totals_row": "Drop rows that hold totals (a cell starting with 'Total', 'Totals', 'Page total').",
    "dedupe": "After mapping, drop a row that repeats an earlier row on params keys (default: date, tail_number, from_airport, to_airport, total_time).",
}


def menu_description() -> str:
    lines = ["Field steps (apply in order; the first step reads source_column):"]
    lines += [f"- {k}: {v}" for k, v in STEP_DOCS.items()]
    lines.append("Row steps:")
    lines += [f"- {k}: {v}" for k, v in ROW_STEP_DOCS.items()]
    return "\n".join(lines)
