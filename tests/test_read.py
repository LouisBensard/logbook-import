"""The profiler on every trap, plus encoding, delimiter and masking."""

from __future__ import annotations

import csv
import re

import pytest

from logbook.baseline import norm_header
from logbook.read import (
    Masker,
    detect_delimiter,
    is_blank,
    masked_sample,
    profile_segment,
    read_file,
    shape,
)
from logbook.steps import is_totals_row
from tests.conftest import first_with

HOUR_HEADERS = re.compile(r"total|pic|night|dual|solo|xc|country|instrument|imc|hood|time", re.I)


def profiles(meta: dict, seg: int = 0):
    raw = read_file(meta["path"])
    return raw, profile_segment(raw.flight_segments[seg])


def test_shapes() -> None:
    assert shape("12/04/2023") == "dd/dd/dddd"
    assert shape("1:30") == "d:dd"
    assert shape("KSFO") == "AAAA"
    assert shape("2023-04-12 14:05") == "dddd-dd-dd dd:dd"
    assert shape("Pattern work with CFI") == "text"


def test_encoding_and_delimiter(tmp_csv) -> None:
    p = tmp_csv("Date;Tail;Remarks\n2023-01-01;N1;Zoë says hi\n", encoding="cp1252")
    raw = read_file(p)
    assert raw.encoding == "cp1252" and raw.delimiter == ";"
    assert raw.flight_segments[0].rows[0][2] == "Zoë says hi"
    p16 = tmp_csv("Date\tTail\tTotal\n2023-01-01\tN1\t1.0\n", name="u.txt", encoding="utf-16")
    assert read_file(p16).encoding == "utf-16"
    assert detect_delimiter("a|b|c\n1|2|3\n") == "|"


def test_trap_hhmm_colon(dev_metas) -> None:
    m = first_with(dev_metas, "hhmm_hours", hours_style="hhmm")
    _, profs = profiles(m)
    hour_cols = [p for p in profs if HOUR_HEADERS.search(p.name) and not re.search(r"land|ldg|app", p.name, re.I)
                 and p.blank_share < 0.9 and p.inferred_type != "date"]
    assert hour_cols and all(p.inferred_type == "duration_hhmm" for p in hour_cols)
    assert any("'.' instead of ':'" in n for p in hour_cols for n in p.notes)


def test_trap_hhmm_dots_flagged(dev_metas) -> None:
    m = first_with(dev_metas, "hhmm_hours", hours_style="hhmm_dot")
    _, profs = profiles(m)
    total = next(p for p in profs if re.search(r"total", p.name, re.I))
    assert total.inferred_type in ("decimal", "duration_hhmm")
    assert any("h.mm" in n or "'.' instead" in n for n in total.notes)


def test_trap_day_first(dev_metas) -> None:
    m = first_with(dev_metas, "day_first_dates")
    _, profs = profiles(m)
    date = next(p for p in profs if p.inferred_type == "date")
    assert any("day-first" in n for n in date.notes)


def test_trap_appended_exports_split(dev_metas) -> None:
    for m in [x for x in dev_metas if "appended_exports" in x["traps"]]:
        raw = read_file(m["path"])
        assert len(raw.flight_segments) == 2, m["file"]
        reason = raw.flight_segments[1].split_reason
        assert "repeated header" in reason or "format" in reason


def test_no_extra_segments_without_trap(dev_metas) -> None:
    for m in [x for x in dev_metas if "appended_exports" not in x["traps"]]:
        assert len(read_file(m["path"]).flight_segments) == 1, m["file"]


def test_trap_no_header(dev_metas) -> None:
    m = first_with(dev_metas, "no_header")
    raw, profs = profiles(m)
    seg = raw.flight_segments[0]
    assert not seg.has_header and seg.columns[0] == "col_1"
    assert profs[0].inferred_type == "date"
    assert len(seg.rows) >= m["n_flights"]  # the first data row is not lost as a header


def test_trap_route_in_column(dev_metas) -> None:
    m = first_with(dev_metas, "route_combined", route_variant="column")
    _, profs = profiles(m)
    assert any(p.inferred_type == "route" for p in profs)


def test_trap_route_in_remarks(dev_metas) -> None:
    m = first_with(dev_metas, "route_combined", route_variant="remarks")
    raw, profs = profiles(m)
    assert not any(p.inferred_type == "airport_code" and p.distinct > 1 for p in profs)
    sample = masked_sample(raw.flight_segments[0], Masker(), 30)
    text = " ".join(" ".join(r) for r in sample)
    assert re.search(r"\bK[A-Z]{3}-K[A-Z]{3}\b", text)  # routes survive masking


def test_trap_landings_slash(dev_metas) -> None:
    m = first_with(dev_metas, "landings_slash")
    _, profs = profiles(m)
    assert any(p.inferred_type == "slash_pair" for p in profs)


def test_trap_totals_row(dev_metas) -> None:
    m = first_with(dev_metas, "totals_row")
    raw = read_file(m["path"])
    rows = [r for r in raw.flight_segments[-1].rows if not is_blank(r)]
    assert is_totals_row(rows[-1])


def test_trap_two_header_rows(dev_metas) -> None:
    m = first_with(dev_metas, "two_header_rows")
    raw = read_file(m["path"])
    seg = raw.flight_segments[0]
    assert seg.header_rows == 2
    assert any(" / " in c for c in seg.columns)


def test_trap_blank_rows(dev_metas) -> None:
    m = first_with(dev_metas, "blank_rows")
    raw = read_file(m["path"])
    assert any(is_blank(r) for s in raw.flight_segments for r in s.rows)


def test_trap_duplicates(dev_metas) -> None:
    m = first_with(dev_metas, "duplicates")
    raw = read_file(m["path"])
    keys = [tuple(r[:5]) for s in raw.flight_segments for r in s.rows if not is_blank(r)]
    assert len(keys) > len(set(keys))  # repeated flights (hours may be written differently)


def test_trap_airport_typos(dev_metas) -> None:
    m = first_with(dev_metas, "airport_typos")
    _, profs = profiles(m)
    shapes = {s.shape for p in profs if p.inferred_type in ("airport_code", "route", "text") for s in p.shapes}
    assert any("d" in s and "A" in s for s in shapes)


def test_trap_units_in_header(dev_metas) -> None:
    m = first_with(dev_metas, "units_in_header")
    raw = read_file(m["path"])
    cols = raw.flight_segments[0].columns
    with_units = [c for c in cols if re.search(r"\((hrs|h|#)\)|\[hours\]", c)]
    assert with_units
    assert all(re.fullmatch(r"[a-z0-9]+", norm_header(c)) for c in with_units)


def test_trap_extra_columns(dev_metas) -> None:
    m = first_with(dev_metas, "extra_columns")
    raw = read_file(m["path"])
    cols = raw.flight_segments[0].columns
    assert all(any(e.split(" (")[0] in c for c in cols) for e in m["trap_details"]["extra_columns"])


def test_foreflight_lookup_join(dev_metas) -> None:
    m = next(x for x in dev_metas if x["source"] == "foreflight")
    raw = read_file(m["path"])
    assert any(s.role == "lookup" for s in raw.segments)
    assert any(c.endswith("Aircraft.TypeCode") for c in raw.flight_segments[0].columns)


@pytest.mark.parametrize("trap", ["route_combined", "no_header", "two_header_rows"])
def test_masking_hides_names_and_tails(dev_metas, trap: str) -> None:
    m = first_with(dev_metas, trap)
    stem = m["path"].rsplit(".", 1)[0]
    with open(stem + ".truth.csv", encoding="utf-8") as fh:
        truth = list(csv.DictReader(fh))
    tails = {t["tail_number"] for t in truth}
    raw = read_file(m["path"])
    seg = raw.flight_segments[0]
    sample = masked_sample(seg, Masker(salt=m["file"]), 30)
    text = " ".join(" ".join(r) for r in sample)
    for t in tails:
        assert not re.search(rf"\b{t}\b", text, re.I), t
    from logbook.generate import FIRST_NAMES, LAST_NAMES

    for name in FIRST_NAMES + LAST_NAMES:
        assert name not in text


def test_masked_text_keeps_length() -> None:
    mk = Masker()
    v = "Stage check w/ Dana Whitfield"
    out = mk.value(v)
    assert len(out) == len(v) and "Dana" not in out and "Stage check" in out
    assert mk.value("N123AB") != "N123AB" and len(mk.value("N123AB")) == 6
    assert mk.value("N123AB") == mk.value("N123AB")
