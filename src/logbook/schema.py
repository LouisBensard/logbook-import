"""Target schema, reference data and normalization.

One row per flight. Every value is normalized before it is compared:
hours to one decimal, dates as ISO, airport codes uppercase ICAO,
tail numbers uppercase.
"""

from __future__ import annotations

import datetime as dt
import re
from enum import StrEnum
from typing import Any

from pydantic import BaseModel


class FieldName(StrEnum):
    date = "date"
    aircraft_type = "aircraft_type"
    tail_number = "tail_number"
    from_airport = "from_airport"
    to_airport = "to_airport"
    total_time = "total_time"
    pic = "pic"
    dual_received = "dual_received"
    solo = "solo"
    cross_country = "cross_country"
    night = "night"
    actual_instrument = "actual_instrument"
    simulated_instrument = "simulated_instrument"
    day_landings = "day_landings"
    night_landings = "night_landings"
    approaches = "approaches"
    remarks = "remarks"


FIELDS: list[str] = [f.value for f in FieldName]

HOUR_FIELDS: list[str] = [
    "total_time",
    "pic",
    "dual_received",
    "solo",
    "cross_country",
    "night",
    "actual_instrument",
    "simulated_instrument",
]
SUB_HOUR_FIELDS: list[str] = [f for f in HOUR_FIELDS if f != "total_time"]
INT_FIELDS: list[str] = ["day_landings", "night_landings", "approaches"]
AIRPORT_FIELDS: list[str] = ["from_airport", "to_airport"]
TEXT_FIELDS: list[str] = ["aircraft_type", "tail_number", "remarks"]

FIELD_TYPES: dict[str, str] = {
    "date": "date",
    **{f: "hours" for f in HOUR_FIELDS},
    **{f: "int" for f in INT_FIELDS},
    "aircraft_type": "string",
    "tail_number": "string",
    "from_airport": "string",
    "to_airport": "string",
    "remarks": "string",
}

FIELD_RULES: dict[str, str] = {
    "date": "Between 1970-01-01 and today",
    "aircraft_type": "For example C172, PA28, SR22",
    "tail_number": "US format: N followed by 1-5 letters or digits",
    "from_airport": "4-letter ICAO code",
    "to_airport": "4-letter ICAO code",
    "total_time": "Between 0.1 and 15.0",
    **{f: "Between 0 and total_time" for f in SUB_HOUR_FIELDS},
    **{f: "0 or more" for f in INT_FIELDS},
    "remarks": "Free text",
}

CROSS_FIELD_RULES: list[str] = [
    "pic + dual_received <= total_time + 0.1",
    "day_landings + night_landings >= 1 when total_time > 0",
    "night_landings = 0 when night = 0",
]

# About 60 real US airports, by ICAO code.
AIRPORTS: list[str] = [
    "KSFO", "KOAK", "KSJC", "KPAO", "KHWD", "KLVK", "KCCR", "KSQL", "KRHV", "KMRY",
    "KSNS", "KWVI", "KSAC", "KSMF", "KMCC", "KSTS", "KAPC", "KTRK", "KFAT", "KMOD",
    "KSCK", "KLAX", "KSMO", "KVNY", "KBUR", "KTOA", "KCRQ", "KSAN", "KMYF", "KSEE",
    "KSBA", "KSBP", "KPRB", "KLGB", "KSNA", "KFUL", "KCMA", "KOXR", "KRAL", "KONT",
    "KPSP", "KTRM", "KLAS", "KHND", "KVGT", "KPHX", "KSDL", "KDVT", "KFFZ", "KCHD",
    "KTUS", "KABQ", "KDEN", "KAPA", "KBJC", "KSLC", "KBOI", "KPDX", "KHIO", "KSEA",
    "KBFI", "KPAE",
]
AIRPORT_SET: frozenset[str] = frozenset(AIRPORTS)

AIRCRAFT_TYPES: list[str] = ["C152", "C172", "PA28", "DA40", "SR22", "BE36"]

TAIL_RE = re.compile(r"^N[0-9A-Z]{1,5}$")
ICAO_RE = re.compile(r"^[A-Z]{4}$")

MIN_DATE = dt.date(1970, 1, 1)


def today() -> dt.date:
    return dt.date.today()


class Flight(BaseModel):
    """One clean flight in the target schema."""

    date: dt.date
    aircraft_type: str
    tail_number: str
    from_airport: str
    to_airport: str
    total_time: float
    pic: float = 0.0
    dual_received: float = 0.0
    solo: float = 0.0
    cross_country: float = 0.0
    night: float = 0.0
    actual_instrument: float = 0.0
    simulated_instrument: float = 0.0
    day_landings: int = 0
    night_landings: int = 0
    approaches: int = 0
    remarks: str = ""


# ---------------------------------------------------------------- normalization


def norm_hours(value: Any) -> float | None:
    if value is None or value == "":
        return None
    return round(float(value) + 1e-9, 1)


def norm_text(value: Any) -> str:
    if value is None:
        return ""
    return " ".join(str(value).split())


def norm_code(value: Any) -> str:
    return norm_text(value).upper()


def norm_aircraft_type(value: Any) -> str:
    return re.sub(r"[\s\-]", "", norm_text(value)).upper()


def normalize_value(field: str, value: Any) -> Any:
    """Normalize one value of a target field for storage and comparison."""
    kind = FIELD_TYPES[field]
    if kind == "hours":
        return norm_hours(value)
    if kind == "int":
        if value is None or value == "":
            return None
        return int(value)
    if kind == "date":
        if value is None or value == "":
            return None
        if isinstance(value, dt.date):
            return value.isoformat()
        return dt.date.fromisoformat(str(value)).isoformat()
    if field == "aircraft_type":
        return norm_aircraft_type(value)
    if field in ("tail_number", "from_airport", "to_airport"):
        return norm_code(value)
    return norm_text(value)


def normalize_row(row: dict[str, Any]) -> dict[str, Any]:
    return {f: normalize_value(f, row.get(f)) for f in FIELDS}


def values_equal(field: str, a: Any, b: Any) -> bool:
    """Compare two normalized values. Hours compare to one decimal."""
    if FIELD_TYPES[field] == "hours":
        if a is None or b is None:
            return a is None and b is None
        return abs(float(a) - float(b)) < 0.05
    return a == b


def schema_description() -> str:
    """A plain-text description of the target schema, for prompts and docs."""
    lines = ["field | type | rule"]
    for f in FIELDS:
        lines.append(f"{f} | {FIELD_TYPES[f]} | {FIELD_RULES[f]}")
    lines.append("")
    lines.append("Cross-field rules:")
    lines.extend(f"- {r}" for r in CROSS_FIELD_RULES)
    return "\n".join(lines)
