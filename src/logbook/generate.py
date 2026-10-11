"""Synthetic logbook export generator.

It creates clean flights first (the ground truth), then exports them in the
style of one of six sources, with traps applied.

Run: uv run python -m logbook.generate
"""

from __future__ import annotations

import csv
import datetime as dt
import io
import json
import logging
import random
import re
import shutil
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

from openpyxl import Workbook

from logbook.schema import AIRCRAFT_TYPES, AIRPORTS, FIELDS, Flight

log = logging.getLogger(__name__)

SEED = 42
ROOT = Path(__file__).resolve().parents[2]
DATA_DIR = ROOT / "data" / "generated"
N_FILES = {"dev": 25, "test": 15}
TODAY = dt.date(2026, 11, 28)  # fixed so that the data is reproducible

SOURCES = ["foreflight", "logten", "myflightbook", "garmin", "zululog", "handtyped"]

TRAPS = [
    "hhmm_hours",
    "day_first_dates",
    "appended_exports",
    "no_header",
    "route_combined",
    "landings_slash",
    "totals_row",
    "two_header_rows",
    "blank_rows",
    "duplicates",
    "airport_typos",
    "units_in_header",
    "extra_columns",
]
TRAPS_PER_SPLIT = {"dev": 4, "test": 3}  # spec minimum: 3 dev, 2 test

# Fake people. Names appear only in remarks and in "instructor" custom columns.
FIRST_NAMES = [
    "Dana", "Marcus", "Priya", "Tomás", "Ingrid", "Kofi", "Zoë", "Hank", "Mei",
    "Rafael", "Olga", "Jules", "Amara", "Bjorn", "Lucía", "Theo",
]
LAST_NAMES = [
    "Whitfield", "Okafor", "Raman", "Delacroix", "Lindqvist", "Mensah", "Castellano",
    "Pruitt", "Halvorsen", "Nakashima", "Brennan", "Abernathy", "Quintero", "Voss",
]


# ------------------------------------------------------------------- flights


def fake_name(rng: random.Random) -> str:
    return f"{rng.choice(FIRST_NAMES)} {rng.choice(LAST_NAMES)}"


def fake_tail(rng: random.Random) -> str:
    digits = str(rng.randint(1, 9)) + "".join(str(rng.randint(0, 9)) for _ in range(rng.randint(1, 3)))
    letters = "".join(rng.choice("ABCDEFGHJKLMNPRSTUVWXYZ") for _ in range(rng.randint(0, 2)))
    return ("N" + digits + letters)[:6]


def tenths(rng: random.Random, lo: float, hi: float) -> float:
    return round(rng.uniform(lo, hi), 1)


REMARK_TEMPLATES = [
    "Pattern work with CFI {name}",
    "Steep turns, slow flight, stalls. Instructor: {name}",
    "Stage check w/ {name}",
    "Ground reference maneuvers, {name}",
    "Short and soft field landings",
    "Engine out practice",
    "Hood work, VOR tracking",
    "Night currency",
    "Practice area, smooth air",
    "Checkout with {name} before rental",
    "Flew with {name} as safety pilot",
    "ILS and RNAV approaches",
    "Gusty crosswind",
    "",
    "",
    "",
]


def make_logbook(rng: random.Random, n: int) -> list[Flight]:
    """Make one student's clean logbook: lots of dual early, then solo and PIC."""
    home = rng.choice(AIRPORTS)
    others = rng.sample([a for a in AIRPORTS if a != home], 8)
    n_types = rng.choice([1, 1, 2])
    types = rng.sample(AIRCRAFT_TYPES, n_types)
    fleet = [(fake_tail(rng), rng.choice(types)) for _ in range(rng.randint(1, 3))]
    span_days = rng.randint(max(60, n * 2), max(120, n * 6))
    latest_start = TODAY - dt.timedelta(days=span_days + 30)
    start = dt.date(2012, 1, 1) + dt.timedelta(days=rng.randint(0, (latest_start - dt.date(2012, 1, 1)).days))
    dates = sorted(start + dt.timedelta(days=rng.randint(0, span_days)) for _ in range(n))

    flights: list[Flight] = []
    seen: set[tuple[str, str, float]] = set()
    for i, date in enumerate(dates):
        p = i / max(1, n - 1)
        tail, actype = rng.choice(fleet)
        if p < 0.35:
            phase = "dual"
        elif p < 0.6:
            phase = rng.choice(["dual", "solo", "solo"])
        else:
            phase = rng.choice(["pic", "pic", "pic", "dual"])
        is_xc = rng.random() < (0.15 if p < 0.35 else 0.4)
        if is_xc:
            frm, to = (home, rng.choice(others)) if rng.random() < 0.6 else (rng.choice(others), home)
            total = tenths(rng, 1.2, 3.8)
        else:
            frm = to = home
            total = tenths(rng, 0.6, 1.9)
        night = 0.0
        if p > 0.25 and rng.random() < 0.12:
            night = min(total, tenths(rng, 0.3, total))
        sim = 0.0
        actual = 0.0
        approaches = 0
        if phase == "dual" and rng.random() < 0.35:
            sim = min(total, tenths(rng, 0.2, 1.2))
            if p > 0.6:
                approaches = rng.randint(1, 4)
        if phase == "pic" and rng.random() < 0.08:
            actual = min(total, tenths(rng, 0.1, 0.8))
            approaches = rng.randint(1, 2)
        if is_xc or approaches:
            landings = rng.randint(1, 2)
        else:
            landings = rng.randint(1, 8)
        night_ldg = rng.randint(1, min(3, landings)) if night > 0 else 0
        day_ldg = landings - night_ldg
        if night > 0 and night >= total - 0.05 and rng.random() < 0.7:
            day_ldg, night_ldg = 0, max(1, night_ldg)
        dual = total if phase == "dual" else 0.0
        solo = total if phase == "solo" else 0.0
        pic = total if phase in ("solo", "pic") else 0.0
        template = rng.choice(REMARK_TEMPLATES)
        if i == 0:
            template = "Discovery flight with {name}"
        remarks = template.format(name=fake_name(rng))
        if phase == "solo" and rng.random() < 0.1:
            remarks = "Solo pattern work"
        # Keep (date, tail, total) unique: the evals match rows on it.
        while (date.isoformat(), tail, total) in seen:
            total = round(total + 0.1, 1)
            dual = total if phase == "dual" else 0.0
            solo = total if phase == "solo" else 0.0
            pic = total if phase in ("solo", "pic") else 0.0
        seen.add((date.isoformat(), tail, total))
        flights.append(
            Flight(
                date=date,
                aircraft_type=actype,
                tail_number=tail,
                from_airport=frm,
                to_airport=to,
                total_time=total,
                pic=pic,
                dual_received=dual,
                solo=solo,
                cross_country=total if is_xc else 0.0,
                night=night,
                actual_instrument=actual,
                simulated_instrument=sim,
                day_landings=day_ldg,
                night_landings=night_ldg,
                approaches=approaches,
                remarks=remarks,
            )
        )
    return flights


# ------------------------------------------------------------------- formats


def fmt_date(d: dt.date, fmt: str) -> str:
    """strftime with '-' (no zero pad) support on every platform."""
    out = fmt.replace("%-m", str(d.month)).replace("%-d", str(d.day))
    return d.strftime(out)


def fmt_hours(h: float, style: str, blank_zero: bool, rng: random.Random) -> str:
    if h == 0 and blank_zero:
        return ""
    if style == "hhmm_dot":  # every value written as h.mm, like "1.30": looks like decimal hours
        hh, mm = divmod(round(h * 60), 60)
        return f"{hh}.{mm:02d}"
    if style == "hhmm":
        minutes = round(h * 60)
        hh, mm = divmod(minutes, 60)
        sep = "." if (minutes and rng.random() < 0.1) else ":"  # the ambiguous "1.30"
        return f"{hh}{sep}{mm:02d}"
    return f"{h:.1f}"


def fmt_int(v: int, blank_zero: bool) -> str:
    if v == 0 and blank_zero:
        return ""
    return str(v)


# Column kinds. Each source maps a header to a kind; the kind says how to write it.
Getter = Callable[[Flight], str]


@dataclass
class Column:
    header: str
    kind: str  # date|tail|type|from|to|route|hours:<field>|int:<field>|landings_slash|remarks|extra:<name>|empty|aircraft_id
    group: str = ""  # used by the two-header-rows trap


@dataclass
class SourceStyle:
    name: str
    ext: str
    delimiter: str
    encoding: str
    date_format: str
    blank_zero: bool
    columns: list[Column]
    airport_style: str = "icao"  # icao | faa3 | mixed
    type_style: str = "code"  # code | dashed


def H(header: str, field_name: str, group: str = "Time") -> Column:
    return Column(header, f"hours:{field_name}", group)


def I(header: str, field_name: str, group: str = "Landings") -> Column:
    return Column(header, f"int:{field_name}", group)


def source_style(name: str, rng: random.Random) -> SourceStyle:
    if name == "foreflight":
        cols = [
            Column("Date", "date", "Flight"),
            Column("AircraftID", "tail", "Flight"),
            Column("From", "from", "Route"),
            Column("To", "to", "Route"),
            Column("Route", "empty", "Route"),
            Column("TimeOut", "empty", "Times"),
            Column("TimeIn", "empty", "Times"),
            H("TotalTime", "total_time"),
            H("PIC", "pic"),
            H("SIC", "zero"),
            H("Night", "night"),
            H("Solo", "solo"),
            H("CrossCountry", "cross_country"),
            H("ActualInstrument", "actual_instrument"),
            H("SimulatedInstrument", "simulated_instrument"),
            H("DualGiven", "zero"),
            H("DualReceived", "dual_received"),
            Column("DayTakeoffs", "takeoffs:day", "Landings"),
            I("DayLandingsFullStop", "day_landings"),
            Column("NightTakeoffs", "takeoffs:night", "Landings"),
            I("NightLandingsFullStop", "night_landings"),
            Column("AllLandings", "int:all_landings", "Landings"),
            I("Approaches", "approaches", "Instrument"),
            Column("InstructorName", "extra:instructor", "People"),
            Column("PilotComments", "remarks", "Notes"),
        ]
        return SourceStyle(name, "csv", ",", "utf-8", "%Y-%m-%d", True, cols)
    if name == "logten":
        cols = [
            Column("Date", "date", "Flight"),
            Column("Aircraft ID", "tail", "Flight"),
            Column("Aircraft Type", "type", "Flight"),
            Column("From", "from", "Route"),
            Column("To", "to", "Route"),
            H("Total Time", "total_time"),
            H("PIC", "pic"),
            H("Dual Received", "dual_received"),
            H("Solo", "solo"),
            H("Cross Country", "cross_country"),
            H("Night", "night"),
            H("Actual Instrument", "actual_instrument"),
            H("Simulated Instrument", "simulated_instrument"),
            I("Day Landings", "day_landings"),
            I("Night Landings", "night_landings"),
            I("Approaches", "approaches", "Instrument"),
            Column("Remarks", "remarks", "Notes"),
        ]
        return SourceStyle(name, "txt", "\t", "utf-16", "%m/%d/%Y", False, cols)
    if name == "myflightbook":
        cols = [
            Column("Date", "date", "Flight"),
            Column("Tail Number", "tail", "Flight"),
            Column("Model", "type", "Flight"),
            Column("Route", "route_space", "Route"),
            I("Approaches", "approaches", "Instrument"),
            Column("Hold", "empty", "Instrument"),
            Column("Landings", "int:all_landings", "Landings"),
            I("FS Day Landings", "day_landings"),
            I("FS Night Landings", "night_landings"),
            H("X-Country", "cross_country"),
            H("Night", "night"),
            H("Simulated Instrument", "simulated_instrument"),
            H("Ground Simulator", "zero"),
            H("IMC", "actual_instrument"),
            H("Dual Received", "dual_received"),
            H("CFI", "zero"),
            H("SIC", "zero"),
            H("PIC", "pic"),
            H("Solo", "solo"),
            H("Total Flight Time", "total_time"),
            Column("Comments", "remarks", "Notes"),
        ]
        return SourceStyle(name, "csv", ",", "utf-8", "%-m/%-d/%Y", False, cols)
    if name == "garmin":
        cols = [
            Column("Flight Date", "date", "Flight"),
            Column("Tail", "tail", "Flight"),
            Column("Make/Model", "type", "Flight"),
            Column("Origin", "from", "Route"),
            Column("Destination", "to", "Route"),
            H("Total", "total_time"),
            H("Pilot In Command", "pic"),
            H("Dual Rcvd", "dual_received"),
            H("Solo", "solo"),
            H("XC", "cross_country"),
            H("Night", "night"),
            H("Actual IMC", "actual_instrument"),
            H("Simulated IMC", "simulated_instrument"),
            I("Landings Day", "day_landings"),
            I("Landings Night", "night_landings"),
            I("Approach Count", "approaches", "Instrument"),
            Column("Notes", "remarks", "Notes"),
        ]
        return SourceStyle(name, "csv", ",", "utf-8", "%Y-%m-%d %H:%M", False, cols)
    if name == "zululog":
        cols = [
            Column("date", "date", "Flight"),
            Column("tail", "tail", "Flight"),
            Column("type", "type", "Flight"),
            Column("dep", "from", "Route"),
            Column("arr", "to", "Route"),
            H("total", "total_time"),
            H("pic", "pic"),
            H("dual_rcvd", "dual_received"),
            H("solo", "solo"),
            H("xc", "cross_country"),
            H("night", "night"),
            H("imc", "actual_instrument"),
            H("hood", "simulated_instrument"),
            I("ldg_day", "day_landings"),
            I("ldg_night", "night_landings"),
            I("apps", "approaches", "Instrument"),
            Column("notes", "remarks", "Notes"),
        ]
        return SourceStyle(name, "csv", ";", "utf-8", "%m/%d/%Y", False, cols)
    if name == "handtyped":
        cols = [
            Column("DATE", "date", "Flight"),
            Column("AIRCRAFT MAKE & MODEL", "type", "Flight"),
            Column("AIRCRAFT IDENT", "tail", "Flight"),
            Column("FROM", "from", "Route of flight"),
            Column("TO", "to", "Route of flight"),
            I("NR INST APP", "approaches", "Instrument"),
            Column("REMARKS, PROCEDURES, MANEUVERS", "remarks", "Notes"),
            I("NR DAY LDG", "day_landings"),
            I("NR NIGHT LDG", "night_landings"),
            H("CROSS COUNTRY", "cross_country"),
            H("NIGHT", "night"),
            H("ACTUAL INSTRUMENT", "actual_instrument"),
            H("SIMULATED INSTRUMENT", "simulated_instrument"),
            H("DUAL RECEIVED", "dual_received"),
            H("SOLO", "solo"),
            H("PILOT IN COMMAND", "pic"),
            H("TOTAL DURATION OF FLIGHT", "total_time"),
        ]
        ext = rng.choice(["xlsx", "csv"])
        return SourceStyle(
            name,
            ext,
            ",",
            "cp1252",
            "%-m/%-d/%y",
            True,
            cols,
            airport_style=rng.choice(["icao", "faa3", "mixed"]),
            type_style="dashed",
        )
    raise ValueError(f"unknown source {name}")


EXTRA_COLUMNS = [
    ("Hobbs Out", "hobbs_out"),
    ("Hobbs In", "hobbs_in"),
    ("Fuel Added (gal)", "fuel"),
    ("Custom: Endorsement", "endorsement"),
    ("Instructor", "instructor"),
    ("Flight Review", "flight_review"),
    ("Tach", "tach"),
]


# ------------------------------------------------------------------- export


@dataclass
class ExportResult:
    rows: list[list[str]]  # rows as written (strings), including header rows
    truth: list[Flight]
    detail: dict[str, object] = field(default_factory=dict)
    xlsx_native_dates: bool = False


def typo_code(code: str, rng: random.Random) -> str:
    swaps = {"O": "0", "I": "1", "S": "5", "B": "8"}
    spots = [i for i, ch in enumerate(code) if i > 0 and ch in swaps]
    if not spots:
        return code
    i = rng.choice(spots)
    return code[:i] + swaps[code[i]] + code[i + 1 :]


def export(
    flights: list[Flight],
    style: SourceStyle,
    traps: list[str],
    rng: random.Random,
    route_variant_hint: str | None = None,
) -> ExportResult:
    detail: dict[str, object] = {}
    cols = list(style.columns)
    hours_style = "decimal"
    if "hhmm_hours" in traps:
        hours_style = rng.choice(["hhmm", "hhmm_dot"])
        detail["hours_style"] = hours_style
    date_format = style.date_format
    if style.ext == "xlsx":
        date_format = "%Y-%m-%d"  # written as real Excel dates by write_file
    if "day_first_dates" in traps:
        date_format = "%d/%m/%Y" if rng.random() < 0.6 else "%d.%m.%Y"
        detail["day_first_format"] = date_format

    # Route trap: one column, or buried in remarks. MyFlightbook always has one column.
    route_variant = None
    if "route_combined" in traps and style.name != "myflightbook":
        route_variant = route_variant_hint or rng.choice(["column", "remarks"])
        detail["route_variant"] = route_variant
        new_cols: list[Column] = []
        for c in cols:
            if c.kind == "from":
                if route_variant == "column":
                    new_cols.append(Column("Route" if style.name != "zululog" else "route", "route_dash", c.group))
            elif c.kind == "to":
                continue
            else:
                new_cols.append(c)
        cols = new_cols
    truth = [f.model_copy() for f in flights]
    if route_variant == "remarks":
        for f in truth:
            route = f"{f.from_airport}-{f.to_airport}"
            f.remarks = f"{route} {f.remarks}".strip() if rng.random() < 0.5 else f"Route {route}. {f.remarks}".strip()

    if "landings_slash" in traps:
        new_cols = []
        placed = False
        for c in cols:
            if c.kind in ("int:day_landings", "int:night_landings"):
                if not placed:
                    new_cols.append(Column(rng.choice(["Landings D/N", "Ldg (day/night)", "LDG D/N"]), "landings_slash", "Landings"))
                    placed = True
                continue
            new_cols.append(c)
        cols = new_cols

    if "extra_columns" in traps:
        extras = rng.sample(EXTRA_COLUMNS, rng.randint(2, 4))
        detail["extra_columns"] = [e[0] for e in extras]
        for header, kind in extras:
            cols.insert(rng.randint(1, len(cols)), Column(header, f"extra:{kind}", "Custom"))

    if "units_in_header" in traps:
        unit = rng.choice([" (hrs)", " (h)", " [hours]"])
        cols = [
            Column(c.header + unit, c.kind, c.group) if c.kind.startswith("hours:") and rng.random() < 0.8 else c
            for c in cols
        ]
        cols = [Column(c.header + " (#)", c.kind, c.group) if c.kind.startswith("int:") and rng.random() < 0.3 else c for c in cols]
        detail["unit_suffix"] = unit

    instructors = [fake_name(rng) for _ in range(2)]
    hobbs = [round(rng.uniform(1000, 5000), 1)]

    def cell(f: Flight, c: Column, fmt: str) -> str:
        k = c.kind
        if k == "date":
            return fmt_date(f.date, fmt)
        if k == "tail":
            return f.tail_number.lower() if style.name == "handtyped" and rng.random() < 0.15 else f.tail_number
        if k == "type":
            if style.type_style == "dashed" and rng.random() < 0.5:
                return f.aircraft_type[:1] + "-" + f.aircraft_type[1:] if f.aircraft_type[1].isdigit() else f.aircraft_type[:2] + "-" + f.aircraft_type[2:]
            return f.aircraft_type
        if k in ("from", "to"):
            code = f.from_airport if k == "from" else f.to_airport
            if style.airport_style == "faa3" or (style.airport_style == "mixed" and rng.random() < 0.5):
                code = code[1:]
            return code
        if k == "route_dash":
            return f"{f.from_airport}-{f.to_airport}"
        if k == "route_space":
            return f"{f.from_airport} {f.to_airport}"
        if k.startswith("hours:"):
            name = k.split(":", 1)[1]
            value = 0.0 if name == "zero" else float(getattr(f, name))
            return fmt_hours(value, hours_style, style.blank_zero, rng)
        if k.startswith("int:"):
            name = k.split(":", 1)[1]
            value = f.day_landings + f.night_landings if name == "all_landings" else int(getattr(f, name))
            return fmt_int(value, style.blank_zero)
        if k.startswith("takeoffs:"):
            return fmt_int(f.day_landings if k.endswith("day") else f.night_landings, style.blank_zero)
        if k == "landings_slash":
            return f"{f.day_landings}/{f.night_landings}"
        if k == "remarks":
            return f.remarks
        if k == "empty":
            return ""
        if k.startswith("extra:"):
            name = k.split(":", 1)[1]
            if name == "hobbs_out":
                return f"{hobbs[0]:.1f}"
            if name == "hobbs_in":
                hobbs[0] = round(hobbs[0] + f.total_time + 0.2, 1)
                return f"{hobbs[0]:.1f}"
            if name == "tach":
                return f"{hobbs[0] * 0.85:.1f}"
            if name == "fuel":
                return str(rng.choice(["", "", "12", "18.5", "20"]))
            if name == "endorsement":
                return rng.choice(["", "", "", "61.87(n)", "61.93", "BFR"])
            if name == "instructor":
                return rng.choice(instructors) if f.dual_received > 0 else ""
            if name == "flight_review":
                return rng.choice(["", "", "", "", "yes"])
        raise ValueError(f"unknown column kind {k}")

    header = [c.header for c in cols]

    def data_rows(subset: list[Flight], fmt: str) -> list[list[str]]:
        return [[cell(f, c, fmt) for c in cols] for f in subset]

    # Duplicates and airport typos change the written flights, not the truth.
    written = list(truth)
    if "duplicates" in traps:
        k = rng.randint(2, max(2, min(8, len(written) // 10)))
        picks = rng.sample(range(len(written)), k)
        for j in sorted(picks, reverse=True):
            written.insert(min(len(written), j + rng.randint(1, 3)), written[j])
        detail["duplicates_added"] = k
    if "airport_typos" in traps and route_variant != "remarks":
        typo_rows = 0
        new_written = []
        for f in written:
            if rng.random() < 0.08:
                g = f.model_copy()
                if rng.random() < 0.5:
                    g.from_airport = typo_code(g.from_airport, rng)
                else:
                    g.to_airport = typo_code(g.to_airport, rng)
                typo_rows += int(g != f)
                new_written.append(g)
            else:
                new_written.append(f)
        if typo_rows == 0:  # make sure the trap is really there
            for idx, f in enumerate(new_written):
                for code in (f.from_airport,):
                    t = typo_code(code, rng)
                    if t != code:
                        g = f.model_copy()
                        g.from_airport = t
                        new_written[idx] = g
                        typo_rows = 1
                        break
                if typo_rows:
                    break
        written = new_written
        detail["typo_rows"] = typo_rows

    body: list[list[str]] = []
    if "appended_exports" in traps:
        cut = int(len(written) * rng.uniform(0.3, 0.7))
        overlap = rng.randint(1, 4)
        second_format = "%Y-%m-%d" if date_format != "%Y-%m-%d" else "%m/%d/%Y"
        repeat_header = rng.random() < 0.5 and "no_header" not in traps
        detail.update(appended_cut=cut, appended_overlap=overlap, second_date_format=second_format, repeated_header=repeat_header)
        body = data_rows(written[:cut], date_format)
        if repeat_header:
            body.append(list(header))
        body += data_rows(written[max(0, cut - overlap) :], second_format)
    else:
        body = data_rows(written, date_format)

    if "blank_rows" in traps:
        k = rng.randint(2, 8)
        for _ in range(k):
            body.insert(rng.randint(1, len(body)), [""] * len(cols))
        detail["blank_rows_added"] = k

    if "totals_row" in traps:
        totals = []
        for i, c in enumerate(cols):
            if i == 0:
                totals.append(rng.choice(["TOTAL", "Totals", "PAGE TOTAL"]))
            elif c.kind.startswith("hours:"):
                name = c.kind.split(":", 1)[1]
                s = 0.0 if name == "zero" else sum(float(getattr(f, name)) for f in truth)
                totals.append(fmt_hours(round(s, 1), "decimal", False, rng))
            else:
                totals.append("")
        body.append(totals)

    rows: list[list[str]] = []
    if "no_header" not in traps:
        if "two_header_rows" in traps:
            group_row = []
            last = None
            for c in cols:
                group_row.append(c.group if c.group != last else "")
                last = c.group
            rows.append(group_row)
        rows.append(header)
    rows += body

    if style.name == "foreflight":
        rows = foreflight_wrap(rows, flights, len(cols))

    return ExportResult(rows=rows, truth=truth, detail=detail)


def foreflight_wrap(flight_rows: list[list[str]], flights: list[Flight], width: int) -> list[list[str]]:
    """ForeFlight puts an Aircraft table and a Flights table in the same file."""
    makes = {"C152": ("Cessna", "152"), "C172": ("Cessna", "172S"), "PA28": ("Piper", "PA-28-181"),
             "DA40": ("Diamond", "DA40"), "SR22": ("Cirrus", "SR22"), "BE36": ("Beechcraft", "A36")}
    aircraft = sorted({(f.tail_number, f.aircraft_type) for f in flights})
    ac_header = ["AircraftID", "TypeCode", "Year", "Make", "Model", "Category", "Class", "GearType", "EngineType"]

    def pad(r: list[str]) -> list[str]:
        return r + [""] * (width - len(r))

    out = [pad(["ForeFlight Logbook Import"]), pad([]), pad(["Aircraft Table"]), pad(ac_header)]
    for tail, typ in aircraft:
        make, model = makes[typ]
        out.append(pad([tail, typ, str(1975 + (sum(map(ord, tail)) % 45)), make, model, "airplane", "airplane_single_engine_land", "fixed_tricycle", "Piston"]))
    out += [pad([]), pad(["Flights Table"])]
    return out + flight_rows


def write_file(path: Path, rows: list[list[str]], style: SourceStyle) -> None:
    if style.ext == "xlsx":
        wb = Workbook()
        ws = wb.active
        ws.title = "Logbook"
        for r in rows:
            ws.append([to_xlsx_value(v) for v in r])
        wb.save(path)
        return
    buf = io.StringIO()
    writer = csv.writer(buf, delimiter=style.delimiter, lineterminator="\r\n")
    for r in rows:
        if all(v == "" for v in r) and style.delimiter == ",":
            buf.write("\r\n")  # some blank rows are empty lines, not only delimiters
        else:
            writer.writerow(r)
    path.write_bytes(buf.getvalue().encode(style.encoding))


NUMBER_RE = re.compile(r"^\d+(\.\d+)?$")
ISO_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def to_xlsx_value(v: str) -> object:
    """Hand-typed spreadsheets hold real numbers and dates where a person typed them."""
    if v == "":
        return None
    if ISO_DATE_RE.match(v):
        return dt.date.fromisoformat(v)
    if NUMBER_RE.match(v):
        return float(v) if "." in v else int(v)
    return v


def write_truth(path: Path, truth: list[Flight]) -> None:
    with path.open("w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=FIELDS)
        w.writeheader()
        for f in truth:
            d = f.model_dump()
            d["date"] = f.date.isoformat()
            w.writerow(d)


# ------------------------------------------------------------------- planning


INCOMPATIBLE = {
    "no_header": {"two_header_rows", "units_in_header"},
    "two_header_rows": {"no_header"},
    "units_in_header": {"no_header"},
}


def compatible(trap: str, source: str, current: list[str]) -> bool:
    if trap == "no_header" and source == "foreflight":
        return False
    if trap == "route_combined" and source == "myflightbook":
        return False  # it always has the route in one column; counted separately
    return not (INCOMPATIBLE.get(trap, set()) & set(current))


def plan_split(split: str, rng: random.Random) -> list[tuple[str, list[str]]]:
    n = N_FILES[split]
    sources = [SOURCES[i % len(SOURCES)] for i in range(n)]
    rng.shuffle(sources)
    traps: list[list[str]] = [[] for _ in range(n)]
    for trap in TRAPS:
        need = TRAPS_PER_SPLIT[split]
        if trap == "route_combined":
            need -= sum(1 for s in sources if s == "myflightbook") // 2
            need = max(need, 2)
        order = sorted(range(n), key=lambda i: (len(traps[i]), rng.random()))
        for i in order:
            if need == 0:
                break
            if compatible(trap, sources[i], traps[i]):
                traps[i].append(trap)
                need -= 1
    return [(sources[i], traps[i]) for i in range(n)]


def generate(out_dir: Path = DATA_DIR, seed: int = SEED) -> dict[str, list[dict[str, object]]]:
    rng = random.Random(seed)
    summary: dict[str, list[dict[str, object]]] = {}
    for split in ("dev", "test"):
        split_dir = out_dir / split
        if split_dir.exists():
            shutil.rmtree(split_dir)
        split_dir.mkdir(parents=True)
        metas = []
        route_hints = ["remarks", "column", "remarks"]
        for idx, (source, traps) in enumerate(plan_split(split, rng), start=1):
            hint = route_hints.pop(0) if ("route_combined" in traps and route_hints) else None
            n = rng.randint(20, 400)
            flights = make_logbook(rng, n)
            style = source_style(source, rng)
            result = export(flights, style, traps, rng, route_variant_hint=hint)
            present = list(traps)
            if source == "myflightbook" and "route_combined" not in present:
                present.append("route_combined")
                result.detail["route_variant"] = "column"
            stem = f"{split}_{idx:02d}"
            path = split_dir / f"{stem}.{style.ext}"
            write_file(path, result.rows, style)
            write_truth(split_dir / f"{stem}.truth.csv", result.truth)
            meta = {
                "file": path.name,
                "split": split,
                "source": source,
                "traps": sorted(present, key=TRAPS.index),
                "trap_details": result.detail,
                "n_flights": len(result.truth),
                "rows_written": len(result.rows),
                "encoding": style.encoding if style.ext != "xlsx" else "xlsx",
                "delimiter": style.delimiter if style.ext != "xlsx" else None,
                "date_format": style.date_format,
                "airport_style": style.airport_style,
            }
            (split_dir / f"{stem}.meta.json").write_text(json.dumps(meta, indent=2))
            metas.append(meta)
            log.info("wrote %s: source=%s flights=%d traps=%s", path.name, source, len(result.truth), meta["traps"])
        summary[split] = metas
    return summary


def coverage(summary: dict[str, list[dict[str, object]]]) -> dict[str, dict[str, int]]:
    return {
        split: {t: sum(1 for m in metas if t in m["traps"]) for t in TRAPS}  # type: ignore[operator]
        for split, metas in summary.items()
    }


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    summary = generate()
    cov = coverage(summary)
    print(f"{'trap':<20} dev test")
    ok = True
    for t in TRAPS:
        d, s = cov["dev"][t], cov["test"][t]
        ok &= d >= 3 and s >= 2
        print(f"{t:<20} {d:>3} {s:>4}")
    print(f"files: dev={len(summary['dev'])} test={len(summary['test'])}; coverage ok={ok}")
    if not ok:
        raise SystemExit("trap coverage below the spec minimum")


if __name__ == "__main__":
    main()
