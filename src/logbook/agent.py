"""Agent loop for hard files: files where the mapper failed twice.

Tools (strict tool use): profile_column, show_rows, try_mapping, ask_human,
submit_mapping. Limits: 8 steps, $0.10 per file, 120 seconds. If it hits a
limit, the file goes to the human queue with its best mapping attached.
Every step is traced to runs/traces/<file>.jsonl.

Replay eval: uv run python -m logbook.agent --replay runs/dev_<config>
"""

from __future__ import annotations

import argparse
import json
import logging
import time
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, Field, ValidationError

from logbook.llm import CachedClient, LLMResponse
from logbook.mapper import AgentMapping, OutRowStep, compact_profiles, sample_table, segment_context, strict_schema, to_mapping
from logbook.queue import SimulatedHuman
from logbook.read import Masker, RawFile, Segment, column_values, profile_column
from logbook.runner import MappingError, run_file, run_segment
from logbook.schema import FIELDS, FieldName, schema_description
from logbook.queue import apply_answer
from logbook.steps import Candidate, Mapping, PatternName, StepName, menu_description
from logbook.validate import validate

log = logging.getLogger(__name__)

MAX_STEPS = 8
MAX_COST_USD = 0.10
MAX_SECONDS = 120.0
SLICE_ROWS = 200

# Strict tools allow at most 16 nullable (union) parameters in all. The tool schemas therefore use
# plain strings: "" or "none" means "not used". unflatten() turns them back into nulls.


class TParams(BaseModel):
    format: str
    unit: Literal["decimal", "hhmm", "none"]
    separator: str
    part: int
    pattern: Literal[tuple([p.value for p in PatternName] + ["none"])]  # type: ignore[valid-type]
    value: str


class TStep(BaseModel):
    step: StepName
    params: TParams


class TField(BaseModel):
    field: FieldName
    source_column: str
    steps: list[TStep]
    confidence: float
    reason: str


class TMapping(BaseModel):
    fields: list[TField]
    row_steps: list[OutRowStep]


class TCandidate(BaseModel):
    label: str
    source_column: str
    steps: list[TStep]


def unflatten_steps(steps: list[dict[str, Any]]) -> list[dict[str, Any]]:
    out = []
    for st in steps:
        params = {k: (None if v in ("", "none") else v) for k, v in dict(st.get("params", {})).items()}
        if st.get("step") != StepName.split.value:
            params["part"] = None
        out.append({"step": st.get("step"), "params": params})
    return out


def unflatten_mapping(data: dict[str, Any]) -> dict[str, Any]:
    fields = []
    for f in data.get("fields", []):
        fields.append({**f, "source_column": f.get("source_column") or None, "steps": unflatten_steps(f.get("steps", []))})
    return {"fields": fields, "row_steps": data.get("row_steps", [])}


def unflatten_candidate(c: dict[str, Any]) -> dict[str, Any]:
    return {"label": c.get("label", ""), "source_column": c.get("source_column") or None, "steps": unflatten_steps(c.get("steps", []))}


MAPPING_SCHEMA = strict_schema(TMapping)
CANDIDATE_SCHEMA = strict_schema(TCandidate)
FIELD_ENUM = {"type": "string", "enum": FIELDS + ["none"]}


def obj(props: dict[str, Any]) -> dict[str, Any]:
    return {"type": "object", "properties": props, "required": list(props), "additionalProperties": False}


TOOLS: list[dict[str, Any]] = [
    {
        "name": "profile_column",
        "description": "Profile one column over a row range (0-based, end exclusive): type, shapes, blanks, min/max, masked examples.",
        "strict": True,
        "input_schema": obj({"column": {"type": "string"}, "row_start": {"type": "integer"}, "row_end": {"type": "integer"}}),
    },
    {
        "name": "show_rows",
        "description": "Show n masked rows from row start (0-based). At most 30 rows.",
        "strict": True,
        "input_schema": obj({"start": {"type": "integer"}, "n": {"type": "integer"}}),
    },
    {
        "name": "try_mapping",
        "description": f"Dry-run a mapping on the first {SLICE_ROWS} rows of this segment. Returns row counts, drop reasons, validator errors and example output rows.",
        "strict": True,
        "input_schema": obj({"mapping": MAPPING_SCHEMA}),
    },
    {
        "name": "ask_human",
        "description": "Ask a support person one question about one field. Give evidence and 2-4 candidate answers (full source_column and steps). Each question costs a person's time: ask only when the data cannot settle it.",
        "strict": True,
        "input_schema": obj({
            "question": {"type": "string"},
            "evidence": {"type": "string"},
            "field": FIELD_ENUM,
            "candidates": {"type": "array", "items": CANDIDATE_SCHEMA},
        }),
    },
    {
        "name": "submit_mapping",
        "description": "Submit the mapping of one try_mapping attempt (its attempt number) as final. It runs on every row of the segment. If validation fails you get the errors back.",
        "strict": True,
        "input_schema": obj({"attempt": {"type": "integer"}}),
    },
]

SYSTEM = f"""You fix the mapping of one segment of a pilot-logbook export that failed validation twice.
You do not write code. You fill in a mapping from a fixed menu of steps, and you test it with tools.

Target schema (one row per flight):
{schema_description()}

{menu_description()}

How to work:
- Read the errors. Look at the data with show_rows or profile_column only where it helps.
- Test a full mapping with try_mapping (it returns an attempt number), then fix it. When an attempt is clean, call submit_mapping with that attempt number.
- Give exactly one entry per target field, all {len(FIELDS)}. source_column must be an exact column name or null.
- Every step lists all params. Fill only the ones the step uses; put "" (or "none", or 0 for part) in the rest.
  source_column is "" for constant and skip. Airport fields end with fix_airport_code.
- Confidence (0-1) is your probability that the field is right for every row. Use 0.9 or more only when the data makes it clear.
- If only a person can settle a field (the data cannot), call ask_human once for it, with candidates.
- You have at most {MAX_STEPS} steps. Data is masked: names and tail numbers are fake but keep their format."""


class AgentInputs(BaseModel):
    """What the loop started from, so a replay can run it again."""

    start_mapping: Mapping | None = None
    errors: str = ""
    others: dict[int, Mapping] = Field(default_factory=dict)


class AgentResult(BaseModel):
    status: str  # submitted | limit | gave_up
    mapping: Mapping | None = None
    best_mapping: Mapping | None = None
    best_bad_share: float | None = None
    steps: int = 0
    cost_usd: float = 0.0
    seconds: float = 0.0
    questions_asked: int = 0
    limit_hit: str | None = None
    trace_path: str | None = None
    inputs: AgentInputs = Field(default_factory=AgentInputs)
    responses: list[LLMResponse] = Field(default_factory=list)

    def summary(self) -> dict[str, Any]:
        return {
            "status": self.status, "steps": self.steps, "cost_usd": round(self.cost_usd, 5),
            "seconds": round(self.seconds, 2), "questions_asked": self.questions_asked,
            "limit_hit": self.limit_hit, "best_bad_share": self.best_bad_share, "trace": self.trace_path,
            "inputs": self.inputs.model_dump(mode="json"),
        }


class Tracer:
    def __init__(self, path: Path | None) -> None:
        self.path = path
        if path is not None:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("")

    def write(self, **entry: Any) -> None:
        if self.path is None:
            return
        with self.path.open("a") as fh:
            fh.write(json.dumps(entry, default=str) + "\n")


class AgentTools:
    def __init__(self, raw: RawFile, seg: Segment, others: dict[int, Mapping], masker: Masker,
                 human: SimulatedHuman | None) -> None:
        self.raw = raw
        self.seg = seg
        self.others = others
        self.masker = masker
        self.human = human
        self.questions = 0
        self.best: tuple[float, Mapping] | None = None
        self.answered: dict[str, Candidate] = {}
        self.attempts: list[Mapping] = []  # every mapping tried, by attempt number (1-based)

    def _mapping(self, data: dict[str, Any]) -> Mapping:
        m = to_mapping(AgentMapping.model_validate(unflatten_mapping(data)))
        for field, cand in self.answered.items():  # a person's answer always wins
            m = apply_answer(m, field, cand)
        return m

    def profile_column(self, column: str, row_start: int, row_end: int) -> dict[str, Any]:
        if column not in self.seg.columns:
            raise ValueError(f"no column {column!r}; columns are {self.seg.columns}")
        vals = column_values(self.seg, column, max(0, row_start), max(row_start + 1, row_end))
        return profile_column(column, self.seg.columns.index(column), vals, self.masker).model_dump()

    def show_rows(self, start: int, n: int) -> dict[str, Any]:
        n = max(1, min(30, n))
        rows = self.seg.rows[max(0, start) : max(0, start) + n]
        return {"columns": self.seg.columns, "rows": [self.masker.row(r) for r in rows], "segment_rows": len(self.seg.rows)}

    def _report(self, mapping: Mapping, seg: Segment) -> tuple[dict[str, Any], float, bool]:
        res = run_segment(seg, mapping)
        sub = self.raw.model_copy(update={"segments": [seg]})
        v, good = validate(sub, {seg.index: mapping}, res)
        examples = []
        for r in good[:3]:
            vals = dict(r.values)
            vals["remarks"] = self.masker.value(vals.get("remarks") or "")
            vals["tail_number"] = self.masker.value(vals.get("tail_number") or "")
            examples.append(vals)
        bad_lines = [q.model_dump() for q in v.quarantine[:5]]
        for q in bad_lines:
            q["reason"] = q["reason"][:200]
        report = {
            "passed": v.passed, "rows_in": v.rows_in, "rows_out": v.rows_out, "rows_dropped": v.rows_dropped,
            "drop_reasons": v.drop_reasons, "quarantined": v.rows_quarantined, "bad_share": v.bad_share,
            "rule_counts": dict(sorted(v.rule_counts.items(), key=lambda x: -x[1])[:10]),
            "column_issues": [i.model_dump() for i in v.column_issues],
            "example_bad_rows": bad_lines, "example_output_rows": examples,
        }
        return report, v.bad_share, v.passed

    def try_mapping(self, mapping: dict[str, Any]) -> dict[str, Any]:
        m = self._mapping(mapping)
        self.attempts.append(m)
        attempt = len(self.attempts)
        seg = self.seg.model_copy(update={"rows": self.seg.rows[:SLICE_ROWS], "line_numbers": self.seg.line_numbers[:SLICE_ROWS]})
        try:
            report, bad, _ = self._report(m, seg)
        except MappingError as e:
            return {"attempt": attempt, "passed": False, "error": str(e)}
        self._remember(m, bad)
        return {"attempt": attempt, **report}

    def submit(self, attempt: int) -> tuple[dict[str, Any], Mapping, bool]:
        if not 1 <= attempt <= len(self.attempts):
            raise ValueError(f"no try_mapping attempt {attempt}; there are {len(self.attempts)}")
        m = self.attempts[attempt - 1]
        for field, cand in self.answered.items():  # answers given after the attempt also apply
            m = apply_answer(m, field, cand)
        try:
            report, bad, passed = self._report(m, self.seg)
        except MappingError as e:
            return {"passed": False, "error": str(e)}, m, False
        self._remember(m, bad)
        return report, m, passed

    def _remember(self, m: Mapping, bad: float) -> None:
        if self.best is None or bad < self.best[0]:
            self.best = (bad, m)

    def ask_human(self, question: str, evidence: str, field: str | None, candidates: list[dict[str, Any]]) -> dict[str, Any]:
        cands = [Candidate.model_validate(unflatten_candidate(c)) for c in candidates]
        field = None if field in (None, "", "none") else field
        self.questions += 1
        if self.human is None:
            return {"answer": "queued for a person; no answer yet. Continue with your best guess and a low confidence."}
        mappings = dict(self.others)
        base = self.best[1] if self.best else None
        if base is None:
            return {"answer": "try a full mapping first, then ask"}
        mappings[self.seg.index] = base
        chosen, text = self.human.answer(self.raw, mappings, self.seg.index, field, cands)
        if chosen is not None and field is not None:
            self.answered[field] = chosen
        return {"answer": text, "chosen": chosen.model_dump(mode="json") if chosen else None,
                "note": "This answer is now fixed in every mapping you try or submit."}


def first_message(source: str, seg: Segment, masker: Masker, start: Mapping | None, errors: str) -> str:
    from logbook.read import profile_segment

    profiles = profile_segment(seg, masker)
    prev = start.model_dump_json(exclude={"questions"}) if start else "none"
    return (
        f"{segment_context(source, seg)}\n\n"
        f"Column profiles:\n{compact_profiles(profiles)}\n\n"
        f"Masked sample:\n{sample_table(seg, masker)}\n\n"
        f"Last mapping tried:\n{prev}\n\nValidation errors:\n{errors}"
    )


def run_agent(
    client: CachedClient, model: str, source: str, raw: RawFile, seg: Segment, mappings: dict[int, Mapping],
    masker: Masker, file: str, start_mapping: Mapping | None, errors: str,
    human: SimulatedHuman | None = None, trace_dir: Path | None = None, on_event: Any = None,
) -> AgentResult:
    def emit(kind: str, **data: Any) -> None:
        if on_event is not None:
            on_event({"kind": kind, "file": file, "segment": seg.index, **data})

    t0 = time.monotonic()
    trace_path = (trace_dir / f"{file}.seg{seg.index}.jsonl") if trace_dir else None
    tracer = Tracer(trace_path)
    tools = AgentTools(raw, seg, {k: v for k, v in mappings.items() if k != seg.index}, masker, human)
    if start_mapping is not None:
        tools.best = (1.0, start_mapping)
    messages: list[dict[str, Any]] = [{"role": "user", "content": first_message(source, seg, masker, start_mapping, errors)}]
    result = AgentResult(
        status="gave_up", trace_path=str(trace_path) if trace_path else None,
        inputs=AgentInputs(start_mapping=start_mapping, errors=errors, others=tools.others),
    )
    model_seconds = 0.0
    real_api_seconds = 0.0

    def elapsed() -> float:
        return (time.monotonic() - t0) - real_api_seconds + model_seconds

    while True:
        if result.steps >= MAX_STEPS:
            result.limit_hit = "steps"
        elif result.cost_usd >= MAX_COST_USD:
            result.limit_hit = "cost"
        elif elapsed() >= MAX_SECONDS:
            result.limit_hit = "time"
        if result.limit_hit:
            result.status = "limit"
            tracer.write(step=result.steps, event="limit", limit=result.limit_hit)
            break
        params = {
            "model": model, "max_tokens": 16000, "system": SYSTEM, "tools": TOOLS, "messages": messages,
            "output_config": {"effort": "low"}, "cache_control": {"type": "ephemeral"},
        }
        try:
            resp = client.create(params, purpose="agent", file=file)
        except Exception as e:  # an API error ends the loop; the file goes to the queue
            if type(e).__module__.split(".")[0] != "anthropic":
                raise
            result.status = "error"
            tracer.write(step=result.steps, event="api_error", error=str(e)[:500])
            log.warning("agent %s: API error: %s", file, e)
            break
        result.responses.append(resp)
        result.steps += 1
        result.cost_usd += resp.cost_usd
        model_seconds += resp.latency_s
        if not resp.cached:
            real_api_seconds += resp.latency_s
        tracer.write(step=result.steps, event="model", stop_reason=resp.stop_reason,
                     tokens=resp.usage.model_dump(), cost_usd=round(resp.cost_usd, 6), latency_s=resp.latency_s,
                     cached=resp.cached, text=resp.text()[:500])
        messages.append({"role": "assistant", "content": resp.content})
        uses = resp.tool_uses()
        emit("agent_step", step=result.steps, tools=[u["name"] for u in uses], cost=round(resp.cost_usd, 6),
             cached=resp.cached, latency=resp.latency_s, tokens_in=resp.usage.input_tokens + resp.usage.cache_read_input_tokens,
             tokens_out=resp.usage.output_tokens)
        if not uses:
            messages.append({"role": "user", "content": "Use the tools: try_mapping, then submit_mapping, or ask_human."})
            continue
        results: list[dict[str, Any]] = []
        done = False
        for u in uses:
            t_tool = time.monotonic()
            name, args = u["name"], u.get("input", {})
            is_error = False
            try:
                if name == "profile_column":
                    output: Any = tools.profile_column(**args)
                elif name == "show_rows":
                    output = tools.show_rows(**args)
                elif name == "try_mapping":
                    output = tools.try_mapping(args["mapping"])
                elif name == "ask_human":
                    output = tools.ask_human(**args)
                elif name == "submit_mapping":
                    output, m, passed = tools.submit(int(args["attempt"]))
                    if passed:
                        result.mapping = m
                        result.status = "submitted"
                        done = True
                        output = {"accepted": True, **output}
                else:
                    raise ValueError(f"unknown tool {name}")
            except (ValidationError, ValueError, KeyError, TypeError) as e:
                output, is_error = {"error": str(e)[:800]}, True
            text = json.dumps(output, default=str)
            tracer.write(step=result.steps, event="tool", tool=name, input=args, output=json.loads(text) if len(text) < 20000 else text[:20000],
                         is_error=is_error, seconds=round(time.monotonic() - t_tool, 3))
            results.append({"type": "tool_result", "tool_use_id": u["id"], "content": text[:30000], "is_error": is_error})
        messages.append({"role": "user", "content": results})
        if done:
            break
    result.questions_asked = tools.questions
    result.seconds = elapsed()
    if tools.best is not None:
        result.best_bad_share, result.best_mapping = tools.best[0], tools.best[1]
    emit("agent_end", status=result.status, steps=result.steps, cost=round(result.cost_usd, 6),
         questions=result.questions_asked, limit=result.limit_hit)
    tracer.write(event="end", status=result.status, steps=result.steps, cost_usd=round(result.cost_usd, 6),
                 seconds=round(result.seconds, 2), questions=result.questions_asked)
    log.info("agent %s seg %d: %s steps=%d cost=$%.4f questions=%d", file, seg.index, result.status, result.steps,
             result.cost_usd, result.questions_asked)
    return result


# ------------------------------------------------------------------- replay eval


def replay(run_dir: Path) -> dict[str, Any]:
    """Re-run the agent loop on every file that reached it in a run, with the same inputs and the
    same simulated human, and score the agent's own mapping (before the human queue).
    Every model turn comes from the cache, so a replay costs nothing and must match the trace."""
    from logbook.evals import load_meta, load_truth, score_rows
    from logbook.pipeline import FileOutcome
    from logbook.read import read_file

    outcomes = [FileOutcome.model_validate_json(p.read_text()) for p in sorted((run_dir / "files").glob("*.json"))
                if not p.name.endswith(".score.json")]
    reached = [o for o in outcomes if o.agent]
    split = run_dir.name.split("_")[0]
    cfg = json.loads((run_dir / "config.json").read_text())
    client = CachedClient(allow_network=False)
    rows = []
    for o in reached:
        meta = load_meta(split, o.file)
        raw = read_file(Path(meta["path"]))
        truth = load_truth(split, o.file)
        masker = Masker(salt=o.file)
        agent_maps = dict(o.mappings)
        same_as_trace = True
        statuses = []
        for seg in raw.flight_segments:
            info = o.agent.get(f"seg{seg.index}")
            if info is None:
                continue
            inputs = AgentInputs.model_validate(info["inputs"])
            res = run_agent(client, cfg["model"], o.source, raw, seg, inputs.others, masker, o.file,
                            start_mapping=inputs.start_mapping, errors=inputs.errors,
                            human=SimulatedHuman(truth), trace_dir=None)
            same_as_trace &= res.steps == info["steps"] and res.status == info["status"]
            statuses.append(res.status)
            best = res.mapping or res.best_mapping
            if best is not None:
                agent_maps[seg.index] = best
        try:
            out_rows = [r.values for r in validate(raw, agent_maps, run_file(raw, agent_maps))[1]]
        except MappingError:
            out_rows = []
        s = score_rows(out_rows, truth)
        rows.append({"file": o.file, "agent_status": statuses, "replay_matches_trace": same_as_trace,
                     "accuracy": round(s.accuracy, 4), "perfect": s.perfect, "missing": s.missing,
                     "extra": s.extra, "final_status": o.status})
    report = {
        "run": run_dir.name, "n": len(rows),
        "agent_alone_perfect": sum(r["perfect"] for r in rows),
        "mean_accuracy": round(sum(r["accuracy"] for r in rows) / len(rows), 4) if rows else None,
        "all_replays_match_traces": all(r["replay_matches_trace"] for r in rows),
        "files": rows,
    }
    (run_dir / "agent_replay.json").write_text(json.dumps(report, indent=2))
    return report


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    ap = argparse.ArgumentParser()
    ap.add_argument("--replay", type=Path, required=True, help="run directory, e.g. runs/dev_sonnet_agent")
    args = ap.parse_args()
    print(json.dumps(replay(args.replay), indent=2))


if __name__ == "__main__":
    main()
