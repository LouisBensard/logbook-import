from __future__ import annotations

from pathlib import Path

import pytest

from logbook.baseline import baseline_mapping
from logbook.read import read_file
from logbook.runner import MappingError, run_file, run_segment
from logbook.steps import (
    FieldMapping,
    Mapping,
    RowStep,
    RowStepName,
    StepCall,
    StepName,
    StepParams,
    UnknownStepError,
)
from logbook.validate import MAX_BAD_SHARE, row_rule_errors, validate

HEADER = "Date,Tail,Type,From,To,Total,PIC,Dual,Solo,XC,Night,IMC,Hood,DayLdg,NightLdg,Apps,Remarks\n"
ROW = "2023-04-{d:02d},N123AB,C172,KSFO,KOAK,1.5,0.0,1.5,0.0,0.0,0.0,0.0,0.0,1,0,0,Pattern\n"


def make_file(tmp_csv, n: int = 10, extra: str = "") -> Path:
    return tmp_csv(HEADER + "".join(ROW.format(d=i + 1) for i in range(n)) + extra)


def base_map(path: Path) -> Mapping:
    raw = read_file(path)
    return baseline_mapping(raw.flight_segments[0])


GOOD = {
    "date": "2023-04-12", "aircraft_type": "C172", "tail_number": "N123AB", "from_airport": "KSFO",
    "to_airport": "KOAK", "total_time": 1.5, "pic": 0.0, "dual_received": 1.5, "solo": 0.0,
    "cross_country": 0.0, "night": 0.0, "actual_instrument": 0.0, "simulated_instrument": 0.0,
    "day_landings": 1, "night_landings": 0, "approaches": 0, "remarks": "",
}


def test_runner_rejects_unknown_step(tmp_csv) -> None:
    p = make_file(tmp_csv)
    m = base_map(p)
    bad = StepCall.model_construct(step="run_python", params=StepParams())
    m.fields[0] = FieldMapping.model_construct(field=m.fields[0].field, source_column="Date", steps=[bad], confidence=1.0, reason="")
    with pytest.raises(UnknownStepError):
        run_segment(read_file(p).flight_segments[0], m)


def test_runner_rejects_missing_column(tmp_csv) -> None:
    p = make_file(tmp_csv)
    m = base_map(p)
    m.fields[0].source_column = "Nope"
    with pytest.raises(MappingError):
        run_segment(read_file(p).flight_segments[0], m)


def test_runner_maps_rows(tmp_csv) -> None:
    p = make_file(tmp_csv, n=3)
    raw = read_file(p)
    res = run_file(raw, {0: base_map(p)})
    assert len(res.rows) == 3
    assert res.rows[0].values["date"] == "2023-04-01"
    assert res.rows[0].values["dual_received"] == 1.5
    assert not res.rows[0].errors


def test_runner_dedupe_and_drops_balance(tmp_csv) -> None:
    p = make_file(tmp_csv, n=5, extra=ROW.format(d=1) + ",,,,,,,,,,,,,,,,\nTOTAL,,,,,7.5,,,,,,,,,,,\n")
    raw = read_file(p)
    m = base_map(p)
    res = run_file(raw, {0: m})
    reasons = sorted(d.reason.split(" of")[0] for d in res.drops)
    assert reasons == ["blank row", "duplicate", "totals row"]
    v, good = validate(raw, {0: m}, res)
    assert v.accounting_ok and v.passed
    assert v.rows_in == len(good) + v.rows_dropped + v.rows_quarantined == 8


def test_without_row_steps_blank_rows_are_bad(tmp_csv) -> None:
    p = make_file(tmp_csv, n=5, extra=",,,,,,,,,,,,,,,,\n")
    raw = read_file(p)
    m = base_map(p)
    m.row_steps = [RowStep(step=RowStepName.dedupe)]
    v, _ = validate(raw, {0: m}, run_file(raw, {0: m}))
    assert v.rows_quarantined == 1


def test_good_row_has_no_rule_errors() -> None:
    assert row_rule_errors(GOOD) == []


@pytest.mark.parametrize(
    ("change", "rule"),
    [
        ({"date": "1969-12-31"}, "date"),
        ({"date": "2999-01-01"}, "date"),
        ({"aircraft_type": ""}, "aircraft_type"),
        ({"tail_number": "C-GABC"}, "tail_number"),
        ({"from_airport": "KSF0"}, "from_airport"),
        ({"to_airport": "OAK"}, "to_airport"),
        ({"total_time": 0.0, "dual_received": 0.0}, "total_time"),
        ({"total_time": 15.1, "dual_received": 0.0}, "total_time"),
        ({"night": 2.0}, "night"),
        ({"solo": -0.1}, "solo"),
        ({"pic": 1.5, "dual_received": 1.5}, "pic + dual_received"),
        ({"day_landings": 0}, "landings"),
        ({"night_landings": 1}, "night_landings > 0"),
        ({"approaches": -1}, "approaches"),
    ],
)
def test_each_row_rule(change: dict, rule: str) -> None:
    errs = row_rule_errors(GOOD | change)
    assert any(e.startswith(rule) for e in errs), errs


def test_file_fails_above_two_percent(tmp_csv) -> None:
    bad = "2023-05-01,N123AB,C172,KSFO,KOAK,1.5,1.5,1.5,0.0,0.0,0.0,0.0,0.0,1,0,0,x\n"  # pic + dual > total
    p_ok = make_file(tmp_csv, n=27, extra=bad)
    raw = read_file(p_ok)
    m = base_map(p_ok)
    v, _ = validate(raw, {0: m}, run_file(raw, {0: m}))
    assert v.bad_share > MAX_BAD_SHARE and not v.passed
    p_fine = tmp_csv(HEADER + "".join(ROW.format(d=i % 28 + 1).replace("N123AB", f"N{i + 100}") for i in range(60)) + bad, name="g.csv")
    raw2 = read_file(p_fine)
    m2 = base_map(p_fine)
    v2, good2 = validate(raw2, {0: m2}, run_file(raw2, {0: m2}))
    assert v2.rows_quarantined == 1 and v2.bad_share <= MAX_BAD_SHARE and v2.passed
    assert len(good2) == 60


def test_column_check_flags_hmm_read_as_decimal(tmp_csv) -> None:
    rows = "".join(ROW.format(d=i + 1).replace(",1.5,0.0,1.5,", ",1.30,0.00,1.30,") for i in range(10))
    p = tmp_csv(HEADER + rows)
    raw = read_file(p)
    m = base_map(p)
    v, _ = validate(raw, {0: m}, run_file(raw, {0: m}))
    assert any("h.mm" in i.message for i in v.column_issues)
    assert not v.passed


def test_column_check_flags_skipped_required_field(tmp_csv) -> None:
    p = make_file(tmp_csv)
    raw = read_file(p)
    m = base_map(p)
    idx = next(i for i, f in enumerate(m.fields) if f.field.value == "tail_number")
    m.fields[idx] = FieldMapping(field=m.fields[idx].field, source_column=None, steps=[StepCall(step=StepName.skip)])
    v, _ = validate(raw, {0: m}, run_file(raw, {0: m}))
    assert any(i.field == "tail_number" and "skipped" in i.message for i in v.column_issues)


def test_file_check_flags_duplicate_flights_without_dedupe(tmp_csv) -> None:
    p = make_file(tmp_csv, n=5, extra=ROW.format(d=1))
    raw = read_file(p)
    m = base_map(p)
    m.row_steps = [RowStep(step=RowStepName.drop_blank_rows)]
    v, _ = validate(raw, {0: m}, run_file(raw, {0: m}))
    assert not v.passed and any("repeat an earlier flight" in i.message for i in v.column_issues)
