"""Claude mapper, with structured outputs.

Input: the target schema with its rules, the column profiles, and a masked
30-row sample. Output: JSON that matches a pydantic schema: one entry per
target field (source column, steps from the menu, parameters, confidence),
the row-level steps, and questions for a person.
"""

from __future__ import annotations

import copy
import json
import logging
from typing import Any

from pydantic import BaseModel, ValidationError

from logbook.llm import CachedClient, LLMResponse
from logbook.read import ColumnProfile, Masker, Segment, masked_sample, profile_segment
from logbook.schema import FIELDS, FieldName, schema_description
from logbook.steps import (
    DurationUnit,
    FieldMapping,
    Mapping,
    PatternName,
    RowStepName,
    StepCall,
    StepName,
    menu_description,
)

log = logging.getLogger(__name__)

MODELS = {"haiku": "claude-haiku-5-5", "sonnet": "claude-sonnet-5-5"}
EFFORT = "low"
MAX_TOKENS = 16000


# ------------------------------------------------------------------- output schema (all fields required)


class OutParams(BaseModel):
    format: str | None
    unit: DurationUnit | None
    separator: str | None
    part: int | None
    pattern: PatternName | None
    value: str | None


class OutStep(BaseModel):
    step: StepName
    params: OutParams


class OutField(BaseModel):
    field: FieldName
    source_column: str | None
    steps: list[OutStep]
    confidence: float
    reason: str


class OutRowStep(BaseModel):
    step: RowStepName
    keys: list[FieldName]


class OutCandidate(BaseModel):
    label: str
    source_column: str | None
    steps: list[OutStep]


class OutQuestion(BaseModel):
    field: FieldName | None
    question: str
    why_unsure: str
    candidates: list[OutCandidate]


class MapperOutput(BaseModel):
    fields: list[OutField]
    row_steps: list[OutRowStep]
    questions: list[OutQuestion]


class AgentMapping(BaseModel):
    fields: list[OutField]
    row_steps: list[OutRowStep]


def strict_schema(model: type[BaseModel]) -> dict[str, Any]:
    """Pydantic JSON schema -> the subset structured outputs and strict tools accept:
    refs inlined, every property required, no extra properties."""
    raw = model.model_json_schema()
    defs = raw.pop("$defs", {})

    def walk(node: Any) -> Any:
        if isinstance(node, dict):
            if "$ref" in node:
                return walk(copy.deepcopy(defs[node["$ref"].split("/")[-1]]))
            out = {k: walk(v) for k, v in node.items() if k not in ("title", "default")}
            if out.get("type") == "object" and "properties" in out:
                out["required"] = list(out["properties"].keys())
                out["additionalProperties"] = False
            return out
        if isinstance(node, list):
            return [walk(x) for x in node]
        return node

    return walk(raw)


MAPPER_SCHEMA = strict_schema(MapperOutput)


def to_mapping(out: MapperOutput | AgentMapping) -> Mapping:
    """Model output -> a full Mapping with exactly one entry per target field."""
    data = out.model_dump(mode="json")
    seen: dict[str, FieldMapping] = {}
    for f in data["fields"]:
        fm = FieldMapping.model_validate(f)
        if fm.field.value not in seen:
            if fm.confidence is not None:
                fm.confidence = max(0.0, min(1.0, fm.confidence))
            seen[fm.field.value] = fm
    fields = [
        seen.get(f) or FieldMapping(field=FieldName(f), source_column=None, steps=[StepCall(step=StepName.skip)],
                                    confidence=0.0, reason="missing from model output")
        for f in FIELDS
    ]
    return Mapping.model_validate({"fields": [f.model_dump() for f in fields], "row_steps": data["row_steps"],
                                   "questions": data.get("questions", [])})


# ------------------------------------------------------------------- prompt

SYSTEM = f"""You map one segment of a pilot-logbook export to SkyLog's target schema.
You do not write code. You only fill in a mapping from a fixed menu of steps.
A support person will read your mapping, so keep each reason short and plain.

Target schema (one row per flight):
{schema_description()}

{menu_description()}

Rules for the mapping:
- Give exactly one entry per target field, all {len(FIELDS)} of them.
- source_column must be an exact column name from the profiles, or null for constant and skip.
- Steps run in order; the first step reads source_column. Fill only the params that step uses; set the rest to null.
- Airport fields: end with fix_airport_code (after rename, split or extract_from_remarks).
- Hours fields: use parse_duration with the unit that matches the values. Read the profile notes.
- Dates: give the full strptime format, including a time part if the values have one.
- Row steps: use drop_blank_rows and drop_totals_row when such rows can appear, and dedupe when flights can repeat (for example two exports appended).
- The data is masked: names and tail numbers in the sample are fake, but every value keeps its format.

Confidence (0 to 1) is your probability that the field mapping is right for every row.
Use 0.9 or more only when the column name and the values make it clear. Use less than 0.9 when you
choose between columns or formats, for example day/month order, h:mm against decimal hours, a file
with no header row, or a field you skip although the source might have it.
For each field under 0.9, add one question for a support person, with 2 to 4 candidates
(each a full source_column and steps), best first. Ask nothing about fields at 0.9 or more."""


def compact_profiles(profiles: list[ColumnProfile]) -> str:
    lines = []
    for p in profiles:
        d = p.model_dump(exclude={"position"})
        d["shapes"] = [f"{s.shape} {s.share:.0%}" for s in p.shapes]
        lines.append(json.dumps(d, ensure_ascii=False))
    return "\n".join(lines)


def sample_table(seg: Segment, masker: Masker) -> str:
    rows = masked_sample(seg, masker, 30)
    out = ["\t".join(seg.columns)]
    out += ["\t".join(r) for r in rows]
    return "\n".join(out)


def segment_context(source: str, seg: Segment) -> str:
    return (
        f"Source app (declared by the student): {source}\n"
        f"Segment {seg.index}: {len(seg.rows)} rows; header row: {'yes' if seg.has_header else 'no (columns are named col_1, col_2, ...)'}"
        f"; header rows combined: {seg.header_rows}; why the segment starts here: {seg.split_reason}"
    )


def build_request(
    model: str, source: str, seg: Segment, masker: Masker,
    previous: Mapping | None = None, errors: str | None = None,
) -> dict[str, Any]:
    profiles = profile_segment(seg, masker)
    user = (
        f"{segment_context(source, seg)}\n\n"
        f"Column profiles (one JSON object per column; examples are masked):\n{compact_profiles(profiles)}\n\n"
        f"Masked sample (tab-separated, first line is the column names):\n{sample_table(seg, masker)}"
    )
    if previous is not None:
        user += (
            "\n\nYour previous mapping for this segment failed validation.\n"
            f"Previous mapping:\n{previous.model_dump_json(exclude={'questions'})}\n\n"
            f"Validation errors:\n{errors}\n\nFix the mapping. Lower the confidence of fields you are not sure about."
        )
    return {
        "model": model,
        "max_tokens": MAX_TOKENS,
        "system": SYSTEM,
        "messages": [{"role": "user", "content": user}],
        "output_config": {"effort": EFFORT, "format": {"type": "json_schema", "schema": MAPPER_SCHEMA}},
    }


class MapperResult(BaseModel):
    mapping: Mapping | None
    response: LLMResponse
    error: str | None = None


def parse_response(resp: LLMResponse) -> MapperResult:
    if resp.stop_reason not in ("end_turn", "stop_sequence"):
        return MapperResult(mapping=None, response=resp, error=f"stop_reason={resp.stop_reason}")
    try:
        out = MapperOutput.model_validate_json(resp.text())
        return MapperResult(mapping=to_mapping(out), response=resp)
    except (ValidationError, ValueError) as e:
        return MapperResult(mapping=None, response=resp, error=f"bad output: {e}"[:500])


def map_segment(
    client: CachedClient, model: str, source: str, seg: Segment, masker: Masker, file: str,
    previous: Mapping | None = None, errors: str | None = None, batch: bool = False,
) -> MapperResult:
    params = build_request(model, source, seg, masker, previous, errors)
    purpose = "mapper_retry" if previous is not None else "mapper"
    resp = client.create(params, purpose=purpose, file=file, batch=batch)
    result = parse_response(resp)
    if result.error:
        log.warning("mapper output for %s segment %d: %s", file, seg.index, result.error)
    return result
