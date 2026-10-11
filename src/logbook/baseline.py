"""Rules-only mapper.

It matches header names with a synonym table, guesses formats from the
column profiles, and assigns no confidence.
"""

from __future__ import annotations

import logging
import re

from logbook.read import ColumnProfile, Segment, profile_segment
from logbook.schema import AIRPORT_FIELDS, FIELDS, FieldName, HOUR_FIELDS, INT_FIELDS
from logbook.steps import (
    DurationUnit,
    FieldMapping,
    Mapping,
    PatternName,
    RowStep,
    RowStepName,
    StepCall,
    StepName,
    StepParams,
)

log = logging.getLogger(__name__)

SYNONYMS: dict[str, list[str]] = {
    "date": ["date", "flight date", "flightdate"],
    "aircraft_type": ["aircraft type", "type", "model", "make/model", "aircraft make & model", "aircraft.typecode", "typecode", "make model"],
    "tail_number": ["aircraft id", "aircraftid", "tail", "tail number", "aircraft ident", "ident", "registration"],
    "from_airport": ["from", "origin", "dep", "departure"],
    "to_airport": ["to", "destination", "arr", "arrival"],
    "total_time": ["total time", "totaltime", "total", "total flight time", "total duration of flight", "duration"],
    "pic": ["pic", "pilot in command"],
    "dual_received": ["dual received", "dualreceived", "dual rcvd", "dual_rcvd", "dual"],
    "solo": ["solo"],
    "cross_country": ["cross country", "crosscountry", "xc", "x-country"],
    "night": ["night"],
    "actual_instrument": ["actual instrument", "actualinstrument", "actual imc", "imc", "actual"],
    "simulated_instrument": ["simulated instrument", "simulatedinstrument", "simulated imc", "hood", "sim"],
    "day_landings": ["day landings", "daylandingsfullstop", "landings day", "ldg_day", "nr day ldg", "fs day landings", "day ldg"],
    "night_landings": ["night landings", "nightlandingsfullstop", "landings night", "ldg_night", "nr night ldg", "fs night landings", "night ldg"],
    "approaches": ["approaches", "approach count", "apps", "nr inst app"],
    "remarks": ["remarks", "notes", "comments", "pilotcomments", "remarks, procedures, maneuvers"],
}


def norm_header(h: str) -> str:
    h = h.split(" / ")[-1]  # stacked headers: the last part is the column name
    h = re.sub(r"[\(\[].*?[\)\]]", "", h.lower())
    return re.sub(r"[^a-z0-9]", "", h)


NORM_SYNONYMS = {f: {re.sub(r"[^a-z0-9]", "", s) for s in syns} for f, syns in SYNONYMS.items()}


def guess_date_format(p: ColumnProfile) -> str:
    top = p.shapes[0].shape if p.shapes else ""
    day_first = any("day-first" in n for n in p.notes)
    if re.fullmatch(r"dddd-dd-dd", top):
        return "%Y-%m-%d"
    if re.fullmatch(r"dddd-dd-dd dd:dd", top):
        return "%Y-%m-%d %H:%M"
    if re.fullmatch(r"d{1,2}\.d{1,2}\.dddd", top):
        return "%d.%m.%Y"
    if re.fullmatch(r"d{1,2}/d{1,2}/dddd", top):
        return "%d/%m/%Y" if day_first else "%m/%d/%Y"
    if re.fullmatch(r"d{1,2}/d{1,2}/dd", top):
        return "%d/%m/%y" if day_first else "%m/%d/%y"
    return "%Y-%m-%d"


def base_steps(field: str, p: ColumnProfile) -> list[StepCall]:
    if field == "date":
        return [StepCall(step=StepName.parse_date, params=StepParams(format=guess_date_format(p)))]
    if field in HOUR_FIELDS:
        unit = DurationUnit.hhmm if p.inferred_type == "duration_hhmm" else DurationUnit.decimal
        return [StepCall(step=StepName.parse_duration, params=StepParams(unit=unit))]
    if field in AIRPORT_FIELDS:
        return [StepCall(step=StepName.rename), StepCall(step=StepName.fix_airport_code)]
    if field in INT_FIELDS and p.inferred_type == "slash_pair":
        pat = PatternName.day_of_day_night if field == "day_landings" else PatternName.night_of_day_night
        return [StepCall(step=StepName.parse_landings, params=StepParams(pattern=pat))]
    return [StepCall(step=StepName.rename)]


def baseline_mapping(seg: Segment, profiles: list[ColumnProfile] | None = None) -> Mapping:
    profiles = profiles or profile_segment(seg)
    by_name = {p.name: p for p in profiles}
    used: set[str] = set()
    fields: list[FieldMapping] = []
    for field in FIELDS:
        match = None
        for p in profiles:
            if p.name in used or p.inferred_type == "empty":
                continue
            if norm_header(p.name) in NORM_SYNONYMS[field]:
                match = p
                break
        if match is None and field in ("day_landings", "night_landings"):
            match = next((p for p in profiles if p.inferred_type == "slash_pair" and re.search(r"ldg|land", p.name, re.I)), None)
        if match is None and field in AIRPORT_FIELDS:
            route = next((p for p in profiles if p.inferred_type == "route"), None)
            if route is not None:
                sep = "-" if any("-" in e for e in route.examples) else " "
                part = 0 if field == "from_airport" else -1
                fields.append(FieldMapping(
                    field=FieldName(field), source_column=route.name,
                    steps=[StepCall(step=StepName.split, params=StepParams(separator=sep, part=part)),
                           StepCall(step=StepName.fix_airport_code)],
                    reason="route column"))
                continue
        if match is None:
            fields.append(FieldMapping(field=FieldName(field), source_column=None, steps=[StepCall(step=StepName.skip)], reason="no synonym match"))
            continue
        if match.inferred_type != "slash_pair":
            used.add(match.name)
        fields.append(FieldMapping(field=FieldName(field), source_column=match.name, steps=base_steps(field, by_name[match.name]), reason="synonym match"))
    row_steps = [
        RowStep(step=RowStepName.drop_blank_rows),
        RowStep(step=RowStepName.drop_totals_row),
        RowStep(step=RowStepName.dedupe),
    ]
    return Mapping(fields=fields, row_steps=row_steps, questions=[])
