from __future__ import annotations

import pytest

from logbook.steps import (
    MENU,
    DurationUnit,
    PatternName,
    StepError,
    StepName,
    StepParams,
    UnknownStepError,
    fix_airport,
    get_step,
    is_blank_row,
    is_totals_row,
    step_constant,
    step_extract_from_remarks,
    step_fix_airport_code,
    step_parse_date,
    step_parse_duration,
    step_parse_landings,
    step_rename,
    step_skip,
    step_split,
)


def P(**kw) -> StepParams:
    return StepParams(**kw)


def test_menu_has_every_step() -> None:
    assert set(MENU) == set(StepName)


def test_rename_copies_value() -> None:
    assert step_rename("N123AB", P()) == "N123AB"


@pytest.mark.parametrize(
    ("value", "fmt", "want"),
    [
        ("2023-04-12", "%Y-%m-%d", "2023-04-12"),
        ("04/12/2023", "%m/%d/%Y", "2023-04-12"),
        ("12/04/2023", "%d/%m/%Y", "2023-04-12"),
        ("4/12/23", "%m/%d/%y", "2023-04-12"),
        ("12.04.2023", "%d.%m.%Y", "2023-04-12"),
        ("2023-04-12 14:05", "%Y-%m-%d %H:%M", "2023-04-12"),
    ],
)
def test_parse_date_formats(value: str, fmt: str, want: str) -> None:
    assert step_parse_date(value, P(format=fmt)) == want


def test_parse_date_rejects_mismatch() -> None:
    with pytest.raises(StepError):
        step_parse_date("13/25/2023", P(format="%m/%d/%Y"))


def test_parse_date_rejects_blank() -> None:
    with pytest.raises(StepError):
        step_parse_date("", P(format="%Y-%m-%d"))


def test_parse_date_rejects_unsafe_format() -> None:
    with pytest.raises(StepError):
        step_parse_date("2023-04-12", P(format="%Y-%m-%d%z"))


@pytest.mark.parametrize(
    ("value", "unit", "want"),
    [
        ("1.5", DurationUnit.decimal, 1.5),
        ("1,5", DurationUnit.decimal, 1.5),
        ("", DurationUnit.decimal, 0.0),
        ("1:30", DurationUnit.hhmm, 1.5),
        ("0:42", DurationUnit.hhmm, 0.7),
        ("1.30", DurationUnit.hhmm, 1.5),  # the ambiguous "1.30" in an h:mm column
        ("1.3", DurationUnit.hhmm, 1.5),  # a spreadsheet dropped the trailing zero
        ("2", DurationUnit.hhmm, 2.0),
        ("", DurationUnit.hhmm, 0.0),
    ],
)
def test_parse_duration(value: str, unit: DurationUnit, want: float) -> None:
    assert step_parse_duration(value, P(unit=unit)) == pytest.approx(want)


def test_parse_duration_decimal_rejects_hhmm() -> None:
    with pytest.raises(StepError):
        step_parse_duration("1:30", P(unit=DurationUnit.decimal))


def test_parse_duration_hhmm_rejects_bad_minutes() -> None:
    with pytest.raises(StepError):
        step_parse_duration("1:75", P(unit=DurationUnit.hhmm))


def test_parse_duration_needs_unit() -> None:
    with pytest.raises(StepError):
        step_parse_duration("1.5", P())


@pytest.mark.parametrize(
    ("value", "sep", "part", "want"),
    [
        ("KSFO-KOAK", "-", 0, "KSFO"),
        ("KSFO-KOAK", "-", -1, "KOAK"),
        ("KSFO - KPAO - KOAK", "-", -1, "KOAK"),
        ("KSFO  KOAK", " ", 1, "KOAK"),
    ],
)
def test_split(value: str, sep: str, part: int, want: str) -> None:
    assert step_split(value, P(separator=sep, part=part)) == want


def test_split_missing_part_raises() -> None:
    with pytest.raises(StepError):
        step_split("KSFO", P(separator="-", part=3))


def test_split_needs_params() -> None:
    with pytest.raises(StepError):
        step_split("KSFO-KOAK", P(separator="-"))


@pytest.mark.parametrize(
    ("value", "pattern", "want"),
    [
        ("2/1", PatternName.day_of_day_night, 2),
        ("2/1", PatternName.night_of_day_night, 1),
        (" 3 / 0 ", PatternName.night_of_day_night, 0),
        ("4", PatternName.integer, 4),
        ("", PatternName.integer, 0),
    ],
)
def test_parse_landings(value: str, pattern: PatternName, want: int) -> None:
    assert step_parse_landings(value, P(pattern=pattern)) == want


def test_parse_landings_rejects_text() -> None:
    with pytest.raises(StepError):
        step_parse_landings("two", P(pattern=PatternName.integer))


def test_parse_landings_rejects_remarks_pattern() -> None:
    with pytest.raises(StepError):
        step_parse_landings("2/1", P(pattern=PatternName.route_from))


@pytest.mark.parametrize(
    ("text", "pattern", "want"),
    [
        ("KSFO-KOAK Pattern work with CFI Dana", PatternName.route_from, "KSFO"),
        ("Route KSFO-KOAK. Gusty", PatternName.route_to, "KOAK"),
        ("KSFO-KPAO-KOAK", PatternName.route_to, "KOAK"),
        ("Flew 2 ILS at KSFO", PatternName.approach_count, 2),
        ("no approaches today", PatternName.approach_count, 0),
    ],
)
def test_extract_from_remarks(text: str, pattern: PatternName, want: object) -> None:
    assert step_extract_from_remarks(text, P(pattern=pattern)) == want


def test_extract_route_not_found_raises() -> None:
    with pytest.raises(StepError):
        step_extract_from_remarks("Pattern work", P(pattern=PatternName.route_from))


@pytest.mark.parametrize(
    ("code", "want"),
    [("KSFO", "KSFO"), ("ksfo", "KSFO"), ("SFO", "KSFO"), ("KSF0", "KSFO"), ("K8OI", "KBOI"), ("SF0", "KSFO")],
)
def test_fix_airport_code(code: str, want: str) -> None:
    assert step_fix_airport_code(code, P()) == want


def test_fix_airport_unknown_raises() -> None:
    with pytest.raises(StepError):
        fix_airport("KZZZ")


def test_constant_and_skip() -> None:
    assert step_constant("ignored", P(value="C172")) == "C172"
    assert step_skip("anything", P()) is None


def test_unknown_step_name_raises() -> None:
    with pytest.raises(UnknownStepError):
        get_step("run_python")


def test_row_step_blank_and_totals() -> None:
    assert is_blank_row(["", " ", ""])
    assert not is_blank_row(["", "x"])
    assert is_totals_row(["TOTAL", "", "123.4"])
    assert is_totals_row(["", "Page total", "1"])
    assert not is_totals_row(["2023-01-01", "N123", "Total landings practice"])
