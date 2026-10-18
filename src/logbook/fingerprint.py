"""Layout fingerprints and saved mappings.

A fingerprint is a hash of the source, the column count and the header names
(or the column types when there is no header), plus the shape family of the
date columns. If an approved mapping exists for a fingerprint, the pipeline
reuses it with no model call.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import json
import logging
from collections import Counter
from pathlib import Path

from pydantic import BaseModel, Field

from logbook.read import Segment, column_values, family, infer_type
from logbook.steps import Mapping

log = logging.getLogger(__name__)


def date_families(seg: Segment) -> list[str]:
    out = []
    for c in seg.columns:
        vals = [v for v in column_values(seg, c) if v]
        if vals and infer_type(vals) == "date":
            out.append(Counter(family(v) for v in vals).most_common(1)[0][0])
    return out


def fingerprint_basis(source: str, seg: Segment) -> dict[str, object]:
    if seg.has_header:
        cols: object = seg.columns
    else:
        cols = [infer_type(column_values(seg, c)) for c in seg.columns]
    return {"source": source, "n_columns": len(seg.columns), "columns": cols, "date_shapes": date_families(seg)}


def fingerprint(source: str, seg: Segment) -> str:
    basis = json.dumps(fingerprint_basis(source, seg), sort_keys=True)
    return hashlib.sha256(basis.encode()).hexdigest()[:16]


class Answer(BaseModel):
    question: str
    field: str | None
    answer: str
    by: str  # "simulated human" or a support person's name
    at: str


class SavedMapping(BaseModel):
    fingerprint: str
    source: str
    columns: list[str]
    mapping: Mapping
    approved: bool = False
    approved_by: str = ""
    approved_at: str = ""
    files: list[str] = Field(default_factory=list)
    answers: list[Answer] = Field(default_factory=list)
    pending_file: str | None = None  # a file waiting for answers before this mapping is approved


class MappingStore:
    """Saved mappings, one JSON file per fingerprint. People can read and approve them."""

    def __init__(self, root: Path) -> None:
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True)

    def path(self, fp: str) -> Path:
        return self.root / f"{fp}.json"

    def load(self, fp: str) -> SavedMapping | None:
        p = self.path(fp)
        if not p.exists():
            return None
        return SavedMapping.model_validate_json(p.read_text())

    def get_approved(self, fp: str) -> SavedMapping | None:
        sm = self.load(fp)
        return sm if sm is not None and sm.approved else None

    def save(self, sm: SavedMapping) -> None:
        self.path(sm.fingerprint).write_text(sm.model_dump_json(indent=2))
        log.info("saved mapping %s (approved=%s, by=%s)", sm.fingerprint, sm.approved, sm.approved_by)

    def approve(
        self, fp: str, source: str, seg: Segment, mapping: Mapping, by: str, file: str,
        answers: list[Answer] | None = None,
    ) -> SavedMapping:
        sm = self.load(fp) or SavedMapping(fingerprint=fp, source=source, columns=seg.columns, mapping=mapping)
        sm.mapping = mapping
        sm.approved = True
        sm.approved_by = by
        sm.approved_at = dt.datetime.now(dt.UTC).isoformat(timespec="seconds")
        if file not in sm.files:
            sm.files.append(file)
        sm.answers += answers or []
        self.save(sm)
        return sm

    def save_pending(self, fp: str, source: str, seg: Segment, mapping: Mapping, file_path: str) -> SavedMapping:
        """Keep a mapping that waits for a person's answers. It is not used until approved."""
        sm = self.load(fp) or SavedMapping(fingerprint=fp, source=source, columns=seg.columns, mapping=mapping)
        if not sm.approved:
            sm.mapping = mapping
        sm.pending_file = file_path
        self.save(sm)
        return sm

    def all(self) -> list[SavedMapping]:
        return [SavedMapping.model_validate_json(p.read_text()) for p in sorted(self.root.glob("*.json"))]
