"""Mapper schema, cost math, scoring, routing and the agent loop, with a fake model."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Callable

import pytest

from logbook.agent import MAX_STEPS, run_agent
from logbook.baseline import baseline_mapping
from logbook.costs import Usage, cost_usd
from logbook.evals import load_truth, match_rows, score_rows
from logbook.fingerprint import MappingStore, fingerprint
from logbook.llm import LLMResponse
from logbook.mapper import MAPPER_SCHEMA, MapperOutput, build_request, parse_response, to_mapping
from logbook.pipeline import CONFIGS, Context, low_confidence_questions, process_file
from logbook.queue import HumanQueue, SimulatedHuman
from logbook.read import Masker, read_file
from logbook.schema import FIELDS
from logbook.steps import Mapping
from tests.conftest import first_with


# ------------------------------------------------------------------- schema


def walk(node: Any, fn: Callable[[dict], None]) -> None:
    if isinstance(node, dict):
        fn(node)
        for v in node.values():
            walk(v, fn)
    elif isinstance(node, list):
        for v in node:
            walk(v, fn)


def test_mapper_schema_is_strict() -> None:
    def check(n: dict) -> None:
        assert "$ref" not in n
        if n.get("type") == "object" and "properties" in n:
            assert n["additionalProperties"] is False
            assert set(n["required"]) == set(n["properties"])

    walk(MAPPER_SCHEMA, check)


def test_step_names_are_an_enum_of_the_menu() -> None:
    found: list[list[str]] = []
    walk(MAPPER_SCHEMA, lambda n: found.append(n["enum"]) if "enum" in n and "rename" in n["enum"] else None)
    assert found and set(found[0]) == {"rename", "parse_date", "parse_duration", "split", "parse_landings",
                                       "extract_from_remarks", "fix_airport_code", "constant", "skip"}


def to_output(m: Mapping, confidence: float) -> MapperOutput:
    data = m.model_dump(mode="json")
    for f in data["fields"]:
        f["confidence"] = confidence
        for s in f["steps"]:
            s["params"] = {k: s["params"].get(k) for k in ("format", "unit", "separator", "part", "pattern", "value")}
    return MapperOutput.model_validate(data)


def test_to_mapping_fills_missing_fields(dev_metas) -> None:
    raw = read_file(dev_metas[0]["path"])
    out = to_output(baseline_mapping(raw.flight_segments[0]), 0.95)
    out.fields = out.fields[:5]
    m = to_mapping(out)
    assert [f.field.value for f in m.fields] == FIELDS
    assert m.get("remarks").confidence == 0.0


def test_parse_response_rejects_bad_json() -> None:
    resp = LLMResponse(content=[{"type": "text", "text": "{not json"}], stop_reason="end_turn", model="claude-haiku-5-5",
                       usage=Usage(), latency_s=0, cached=True, batch=False, cost_usd=0)
    assert parse_response(resp).mapping is None


def test_request_uses_structured_outputs_and_masks(dev_metas) -> None:
    m = first_with(dev_metas, "route_combined", route_variant="remarks")
    raw = read_file(m["path"])
    req = build_request("claude-haiku-5-5", m["source"], raw.flight_segments[0], Masker(salt=m["file"]))
    assert req["output_config"]["format"]["type"] == "json_schema"
    text = req["messages"][0]["content"]
    for t in {r["tail_number"] for r in load_truth("dev", m["file"])}:
        assert t not in text


# ------------------------------------------------------------------- costs and scoring


def test_cost_math_uses_the_price_table() -> None:
    u = Usage(input_tokens=1_000_000, output_tokens=1_000_000)
    assert cost_usd("claude-haiku-5-5", u) == pytest.approx(0.60)
    assert cost_usd("claude-sonnet-5-5", u) == pytest.approx(12.0)
    assert cost_usd("claude-sonnet-5-5", u, batch=True) == pytest.approx(6.0)
    cached = Usage(cache_read_input_tokens=1_000_000)
    assert cost_usd("claude-sonnet-5-5", cached) == pytest.approx(0.2)


def row(**kw: Any) -> dict[str, Any]:
    base = {f: 0 for f in FIELDS}
    base.update(date="2023-01-01", tail_number="N1", total_time=1.0, remarks="", aircraft_type="C172",
                from_airport="KSFO", to_airport="KOAK")
    base.update(kw)
    return base


def test_match_rows_tolerance_missing_and_extra() -> None:
    truth = [row(), row(date="2023-01-02")]
    out = [row(total_time=1.1), row(date="2023-01-03")]
    pairs, missing, extra = match_rows(out, truth)
    assert pairs == [(0, 0)] and missing == [1] and extra == [1]


def test_score_counts_wrong_cells() -> None:
    truth = [row(), row(date="2023-01-02")]
    s = score_rows([row(), row(date="2023-01-02", night=0.5)], truth)
    assert s.correct == s.cells - 1 and not s.perfect
    assert s.wrong[0]["field"] == "night"
    assert score_rows(list(truth), truth).perfect


# ------------------------------------------------------------------- fake model


class FakeClient:
    """Returns the baseline mapping as model output, with a chosen confidence."""

    def __init__(self, confidence: float) -> None:
        self.confidence = confidence
        self.calls = 0

    def create(self, params: dict[str, Any], *, purpose: str, file: str, batch: bool = False) -> LLMResponse:
        self.calls += 1
        raise_if_agent(purpose)
        return self.reply(params)

    def reply(self, params: dict[str, Any]) -> LLMResponse:
        raw = read_file(self.path)
        m = baseline_mapping(raw.flight_segments[0])
        text = to_output(m, self.confidence).model_dump_json()
        return LLMResponse(content=[{"type": "text", "text": text}], stop_reason="end_turn", model="claude-haiku-5-5",
                           usage=Usage(input_tokens=5000, output_tokens=800), latency_s=2.0, cached=True,
                           batch=False, cost_usd=cost_usd("claude-haiku-5-5", Usage(input_tokens=5000, output_tokens=800)))


def raise_if_agent(purpose: str) -> None:
    assert purpose in ("mapper", "mapper_retry"), purpose


def ctx_for(tmp_path: Path, client: Any, truth: list[dict] | None) -> Context:
    return Context(config=CONFIGS["haiku"], store=MappingStore(tmp_path / "maps"), queue=HumanQueue(tmp_path / "q.json"),
                   client=client, human=SimulatedHuman(truth) if truth is not None else None, traces_dir=tmp_path / "traces")


def easy_meta(dev_metas) -> dict:
    """A one-segment dev file that the baseline maps correctly."""
    hard = {"no_header", "appended_exports", "hhmm_hours", "route_combined"}
    return next(m for m in dev_metas if m["source"] in ("garmin", "zululog", "logten") and not hard & set(m["traps"]))


def test_high_confidence_valid_file_imports_automatically_and_is_saved(tmp_path, dev_metas) -> None:
    meta = easy_meta(dev_metas)
    client = FakeClient(0.97)
    client.path = meta["path"]
    truth = load_truth("dev", meta["file"])
    ctx = ctx_for(tmp_path, client, truth)
    out = process_file(Path(meta["path"]), meta["source"], ctx, truth_rows=truth)
    assert out.status == "auto" and out.human_minutes == 0 and score_rows(out.final_rows, truth).perfect
    seg = read_file(meta["path"]).flight_segments[0]
    assert ctx.store.get_approved(fingerprint(meta["source"], seg)) is not None
    calls = client.calls
    out2 = process_file(Path(meta["path"]), meta["source"], ctx, truth_rows=truth)
    assert out2.saved_mapping_hits == 1 and client.calls == calls  # no model call for a known layout


def test_low_confidence_goes_to_the_queue_and_answers_are_saved(tmp_path, dev_metas) -> None:
    meta = easy_meta(dev_metas)
    client = FakeClient(0.6)
    client.path = meta["path"]
    truth = load_truth("dev", meta["file"])
    ctx = ctx_for(tmp_path, client, truth)
    out = process_file(Path(meta["path"]), meta["source"], ctx, truth_rows=truth)
    assert out.status == "answered"
    assert out.questions == len(FIELDS) and out.human_minutes == len(FIELDS)
    assert all(i.status == "answered" for i in ctx.queue.items)
    sm = ctx.store.all()[0]
    assert sm.approved and sm.approved_by == "simulated human" and len(sm.answers) == len(FIELDS)


def test_low_confidence_questions_cover_every_unsure_field(dev_metas) -> None:
    raw = read_file(dev_metas[0]["path"])
    m = to_mapping(to_output(baseline_mapping(raw.flight_segments[0]), 0.95))
    m.fields[0].confidence = 0.5
    qs = low_confidence_questions(m)
    assert [q.field.value for q in qs] == [m.fields[0].field.value]


class ScriptedAgentClient:
    """Plays a fixed list of assistant turns."""

    def __init__(self, turns: list[list[dict[str, Any]]]) -> None:
        self.turns = turns
        self.i = 0

    def create(self, params: dict[str, Any], *, purpose: str, file: str, batch: bool = False) -> LLMResponse:
        assert params["tools"] and all(t["strict"] for t in params["tools"])
        content = self.turns[min(self.i, len(self.turns) - 1)]
        self.i += 1
        return LLMResponse(content=content, stop_reason="tool_use", model="claude-haiku-5-5",
                           usage=Usage(input_tokens=1000, output_tokens=100), latency_s=1.0, cached=True,
                           batch=False, cost_usd=0.0002)


def agent_inputs(dev_metas):
    meta = easy_meta(dev_metas)
    raw = read_file(meta["path"])
    seg = raw.flight_segments[0]
    good = to_output(baseline_mapping(seg), 0.95).model_dump(mode="json")
    good.pop("questions")
    return meta, raw, seg, good


def test_agent_submits_and_traces(tmp_path, dev_metas) -> None:
    meta, raw, seg, good = agent_inputs(dev_metas)
    client = ScriptedAgentClient([
        [{"type": "tool_use", "id": "t1", "name": "show_rows", "input": {"start": 0, "n": 5}}],
        [{"type": "tool_use", "id": "t2", "name": "try_mapping", "input": {"mapping": good}}],
        [{"type": "tool_use", "id": "t3", "name": "submit_mapping", "input": {"attempt": 1}}],
    ])
    res = run_agent(client, "claude-haiku-5-5", meta["source"], raw, seg, {}, Masker(salt="x"), meta["file"],
                    start_mapping=None, errors="test", trace_dir=tmp_path)
    assert res.status == "submitted" and res.steps == 3 and res.mapping is not None
    lines = [json.loads(x) for x in Path(res.trace_path).read_text().splitlines()]
    tools = [e["tool"] for e in lines if e.get("event") == "tool"]
    assert tools == ["show_rows", "try_mapping", "submit_mapping"]
    assert all({"tokens", "cost_usd", "latency_s"} <= set(e) for e in lines if e.get("event") == "model")


def test_agent_stops_at_the_step_limit(tmp_path, dev_metas) -> None:
    meta, raw, seg, good = agent_inputs(dev_metas)
    client = ScriptedAgentClient([[{"type": "tool_use", "id": "t", "name": "show_rows", "input": {"start": 0, "n": 3}}]])
    start = to_mapping(MapperOutput.model_validate(good | {"questions": []}))
    res = run_agent(client, "claude-haiku-5-5", meta["source"], raw, seg, {}, Masker(salt="x"), meta["file"],
                    start_mapping=start, errors="test", trace_dir=tmp_path)
    assert res.status == "limit" and res.limit_hit == "steps" and res.steps == MAX_STEPS
    assert res.best_mapping is not None  # the file goes to the queue with its best mapping


def test_agent_tool_errors_are_returned_not_raised(tmp_path, dev_metas) -> None:
    meta, raw, seg, good = agent_inputs(dev_metas)
    client = ScriptedAgentClient([
        [{"type": "tool_use", "id": "t1", "name": "profile_column", "input": {"column": "nope", "row_start": 0, "row_end": 10}}],
        [{"type": "tool_use", "id": "t2", "name": "submit_mapping", "input": {"attempt": 1}}],
        [{"type": "tool_use", "id": "t3", "name": "try_mapping", "input": {"mapping": good}}],
        [{"type": "tool_use", "id": "t4", "name": "submit_mapping", "input": {"attempt": 1}}],
    ])
    res = run_agent(client, "claude-haiku-5-5", meta["source"], raw, seg, {}, Masker(salt="x"), meta["file"],
                    start_mapping=None, errors="test", trace_dir=tmp_path)
    lines = [json.loads(x) for x in Path(res.trace_path).read_text().splitlines()]
    assert next(e for e in lines if e.get("tool") == "profile_column")["is_error"] is True
    assert next(e for e in lines if e.get("tool") == "submit_mapping")["is_error"] is True  # no attempt yet
    assert res.status == "submitted" and res.steps == 4
