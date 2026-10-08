"""Reading and profiling files. Plain code only.

- Detect the encoding, the delimiter and the header rows.
- Split files into segments: separate tables, repeated header rows, and
  format changes found by profiling in windows of 50 rows.
- Profile each column.
- Make masked samples for the model: remarks become fake text of the same
  length, and tail numbers become fake ones in the same format.
"""

from __future__ import annotations

import csv
import datetime as dt
import hashlib
import io
import logging
import random
import re
from collections import Counter
from pathlib import Path

from openpyxl import load_workbook
from pydantic import BaseModel, Field

from logbook.schema import AIRCRAFT_TYPES, AIRPORT_SET

log = logging.getLogger(__name__)

WINDOW = 50
DELIMITERS = [",", "\t", ";", "|"]


# ------------------------------------------------------------------- models


class Segment(BaseModel):
    index: int
    role: str = "flights"  # flights | lookup
    title: str | None = None
    has_header: bool = True
    header_rows: int = 1
    columns: list[str]
    rows: list[list[str]]
    line_numbers: list[int]  # 1-based line in the file for each row
    split_reason: str = "start of file"
    first_line: int = 1


class RawFile(BaseModel):
    path: str
    kind: str  # csv | xlsx
    encoding: str
    delimiter: str | None
    n_lines: int
    segments: list[Segment]
    notes: list[str] = Field(default_factory=list)

    @property
    def flight_segments(self) -> list[Segment]:
        return [s for s in self.segments if s.role == "flights"]


class ShapeCount(BaseModel):
    shape: str
    share: float


class ColumnProfile(BaseModel):
    name: str
    position: int
    inferred_type: str
    shapes: list[ShapeCount]
    blank_share: float
    distinct: int
    min: str | None
    max: str | None
    examples: list[str]
    notes: list[str] = Field(default_factory=list)


# ------------------------------------------------------------------- value shapes

NUM_RE = re.compile(r"^-?\d+(\.\d+)?$")
INT_RE = re.compile(r"^\d+$")
HHMM_RE = re.compile(r"^\d{1,2}:\d{2}$")
HDOTMM_RE = re.compile(r"^\d{1,2}\.\d{2}$")
SLASH_INT_RE = re.compile(r"^\d{1,2}\s*/\s*\d{1,2}$")
DATE_NUMERIC_RE = re.compile(r"^(\d{1,4})[/\-.](\d{1,2})[/\-.](\d{1,4})(\s+\d{1,2}:\d{2}(:\d{2})?)?$")
DATE_MONTHNAME_RE = re.compile(r"^\d{1,2}[\- ][A-Za-z]{3}[\- ]\d{2,4}$|^[A-Za-z]{3} \d{1,2}, \d{4}$")
ROUTE_RE = re.compile(r"^[A-Za-z0-9]{3,4}(\s*[-–>\s]\s*[A-Za-z0-9]{3,4})+$")
TAIL_LIKE_RE = re.compile(r"^[Nn][0-9][0-9A-Za-z]{0,4}$")
CODE_RE = re.compile(r"^[A-Za-z0-9]{3,4}$")


def shape(value: str) -> str:
    """Value shape like 'dd/dd/dddd' or 'd:dd'. Long free text becomes 'text'."""
    v = value.strip()
    if not v:
        return "blank"
    if not is_date_like(v) and len(v) > 14 or (" " in v and re.search(r"[A-Za-z]{3,}", v) and not DATE_MONTHNAME_RE.match(v)):
        return "text"
    out = []
    for ch in v:
        if ch.isdigit():
            out.append("d")
        elif ch.isalpha():
            out.append("A" if ch.isupper() else "a")
        else:
            out.append(ch)
    return "".join(out)


def family(value: str) -> str:
    """Coarse shape for format-change detection: digit and letter runs collapsed."""
    s = shape(value)
    if s in ("blank", "text"):
        return s
    return re.sub(r"a+", "a", re.sub(r"A+", "A", re.sub(r"d+", "9", s)))


def is_date_like(v: str) -> bool:
    v = v.strip()
    return bool(DATE_NUMERIC_RE.match(v) or DATE_MONTHNAME_RE.match(v))


def is_number_like(v: str) -> bool:
    v = v.strip()
    return bool(NUM_RE.match(v) or HHMM_RE.match(v) or SLASH_INT_RE.match(v))


# ------------------------------------------------------------------- reading


def detect_encoding(data: bytes) -> str:
    if data.startswith(b"\xef\xbb\xbf"):
        return "utf-8-sig"
    if data.startswith(b"\xff\xfe") or data.startswith(b"\xfe\xff"):
        return "utf-16"
    try:
        data.decode("utf-8")
        return "utf-8"
    except UnicodeDecodeError:
        return "cp1252"


def detect_delimiter(text: str) -> str:
    lines = [ln for ln in text.splitlines() if ln.strip()][:40]
    best, best_score = ",", -1.0
    for d in DELIMITERS:
        counts = [len(r) for r in csv.reader(lines, delimiter=d)]
        if not counts:
            continue
        mode, freq = Counter(counts).most_common(1)[0]
        if mode < 2:
            continue
        score = freq / len(counts) * mode
        if score > best_score:
            best, best_score = d, score
    return best


def cell_to_str(v: object) -> str:
    if v is None:
        return ""
    if isinstance(v, dt.datetime):
        if v.time() == dt.time(0, 0):
            return v.date().isoformat()
        return v.isoformat(sep=" ")
    if isinstance(v, dt.date):
        return v.isoformat()
    if isinstance(v, dt.time):
        return f"{v.hour}:{v.minute:02d}"
    if isinstance(v, float):
        return repr(v) if v != int(v) else f"{v:.1f}"
    return str(v).strip()


def read_rows(path: Path) -> tuple[list[list[str]], str, str, str | None]:
    """Return (rows, kind, encoding, delimiter)."""
    data = path.read_bytes()
    if data[:2] == b"PK":
        wb = load_workbook(io.BytesIO(data), read_only=True, data_only=True)
        ws = wb.worksheets[0]
        rows = [[cell_to_str(v) for v in r] for r in ws.iter_rows(values_only=True)]
        return rows, "xlsx", "xlsx", None
    encoding = detect_encoding(data)
    text = data.decode(encoding)
    delimiter = detect_delimiter(text)
    rows = [[c.strip() for c in r] for r in csv.reader(io.StringIO(text), delimiter=delimiter)]
    return rows, "csv", encoding, delimiter


def normalize_width(rows: list[list[str]]) -> list[list[str]]:
    width = max((len(r) for r in rows), default=0)
    rows = [r + [""] * (width - len(r)) for r in rows]
    # Drop columns that are empty in every row (padding).
    keep = [j for j in range(width) if any(r[j] for r in rows)]
    return [[r[j] for j in keep] for r in rows]


def is_blank(row: list[str]) -> bool:
    return all(not c for c in row)


def is_title(row: list[str]) -> bool:
    cells = [c for c in row if c]
    return len(cells) == 1 and len(row) > 2 and not is_number_like(cells[0]) and not is_date_like(cells[0])


def is_header_like(row: list[str]) -> bool:
    cells = [c for c in row if c]
    if len(cells) < 3:
        return False
    if any(is_number_like(c) or is_date_like(c) for c in cells):
        return False
    return sum(bool(re.search(r"[A-Za-z]", c)) for c in cells) / len(cells) >= 0.9


def combine_headers(header_rows: list[list[str]]) -> list[str]:
    """Combine stacked header rows. Group labels are filled forward."""
    if len(header_rows) == 1:
        return [c or f"col_{j + 1}" for j, c in enumerate(header_rows[0])]
    width = len(header_rows[0])
    filled: list[list[str]] = []
    for r in header_rows[:-1]:
        last = ""
        fr = []
        for c in r:
            last = c or last
            fr.append(last)
        filled.append(fr)
    names = []
    for j in range(width):
        parts = [fr[j] for fr in filled if fr[j]] + ([header_rows[-1][j]] if header_rows[-1][j] else [])
        names.append(" / ".join(parts) if parts else f"col_{j + 1}")
    return names


def unique_names(names: list[str]) -> list[str]:
    seen: Counter[str] = Counter()
    out = []
    for n in names:
        seen[n] += 1
        out.append(n if seen[n] == 1 else f"{n} ({seen[n]})")
    return out


def split_by_tables(rows: list[list[str]]) -> list[Segment]:
    segments: list[Segment] = []
    cur: Segment | None = None
    pending_title: str | None = None
    pending_headers: list[tuple[int, list[str]]] = []
    width = len(rows[0]) if rows else 0
    for i, row in enumerate(rows, start=1):
        if is_blank(row):
            if cur is not None:
                cur.rows.append(row)
                cur.line_numbers.append(i)
            continue
        if is_title(row) and not pending_headers:
            pending_title = next(c for c in row if c)
            cur = None
            continue
        if is_header_like(row):
            pending_headers.append((i, row))
            continue
        if pending_headers or cur is None:
            if pending_headers:
                names = unique_names(combine_headers([r for _, r in pending_headers]))
                reason = "repeated header row" if (cur is not None and cur.has_header) else (
                    "new table" if segments else "start of file")
                if pending_title:
                    reason = f"table titled '{pending_title}'"
                seg = Segment(
                    index=len(segments), title=pending_title, has_header=True,
                    header_rows=len(pending_headers), columns=names, rows=[], line_numbers=[],
                    split_reason=reason, first_line=pending_headers[0][0],
                )
            else:
                seg = Segment(
                    index=len(segments), title=pending_title, has_header=False, header_rows=0,
                    columns=[f"col_{j + 1}" for j in range(width)], rows=[], line_numbers=[],
                    split_reason="start of file (no header row)", first_line=i,
                )
            segments.append(seg)
            cur = seg
            pending_headers = []
            pending_title = None
        cur.rows.append(row)
        cur.line_numbers.append(i)
    return segments


def trim_columns(seg: Segment) -> Segment:
    """Keep only the columns that have a header or any value in this segment."""
    keep = [
        j for j, name in enumerate(seg.columns)
        if not name.startswith("col_") or any(r[j] for r in seg.rows)
    ]
    if not seg.has_header:
        keep = [j for j in range(len(seg.columns)) if any(r[j] for r in seg.rows)]
    seg.columns = [seg.columns[j] for j in keep]
    if not seg.has_header:
        seg.columns = [f"col_{k + 1}" for k in range(len(keep))]
    seg.rows = [[r[j] for j in keep] for r in seg.rows]
    return seg


def join_lookups(segments: list[Segment], notes: list[str]) -> None:
    """A small table keyed by a column of a later table (like ForeFlight's Aircraft
    table) becomes a lookup. Its columns are added to the main table."""
    for lk in segments:
        if not lk.has_header or not lk.columns:
            continue
        key = lk.columns[0]
        keys = [r[0] for r in lk.rows if not is_blank(r)]
        if not keys or len(set(keys)) != len(keys):
            continue
        for main in segments:
            names = [c.split(" / ")[-1] for c in main.columns]
            if main is lk or key not in names or len(main.rows) < len(lk.rows):
                continue
            lk.role = "lookup"
            prefix = (lk.title or key).replace("Table", "").strip() or key
            table = {r[0]: r for r in lk.rows if not is_blank(r)}
            kj = names.index(key)
            for cj, cname in enumerate(lk.columns[1:], start=1):
                main.columns.append(f"{prefix}.{cname}")
                for r in main.rows:
                    r.append(table[r[kj]][cj] if r[kj] in table else "")
            notes.append(f"joined lookup table '{prefix}' into segment {main.index} on '{key}'")
            break


def format_change_point(seg: Segment) -> tuple[int, str] | None:
    """Find a row where a column's value format changes, using windows of 50 rows."""
    data_idx = [i for i, r in enumerate(seg.rows) if not is_blank(r)]
    if len(data_idx) < 2 * 10:
        return None
    for j, name in enumerate(seg.columns):
        fams = [family(seg.rows[i][j]) for i in data_idx]
        windows = [fams[k : k + WINDOW] for k in range(0, len(fams), WINDOW)]
        prev = None
        for w_i, w in enumerate(windows):
            vals = [f for f in w if f != "blank"]
            if len(vals) < 10:
                continue
            fam, cnt = Counter(vals).most_common(1)[0]
            if cnt / len(vals) < 0.8 or not re.search(r"[/\-.:]", fam):
                continue  # a mixed window: keep the last clear format
            if prev is not None and fam != prev:
                lo = max(0, (w_i - 1) * WINDOW)
                for k in range(lo, len(fams)):
                    if fams[k] != fam:
                        continue
                    ahead = [f for f in fams[k : k + 20] if f != "blank"]
                    if ahead and sum(f == fam for f in ahead) / len(ahead) >= 0.8:
                        if k < 5 or len(fams) - k < 5:
                            break
                        return data_idx[k], f"value format of '{name}' changes from {prev} to {fam}"
            prev = fam
    return None


def split_by_format(seg: Segment, next_index: int) -> list[Segment]:
    out = [seg]
    while True:
        point = format_change_point(out[-1])
        if point is None:
            return out
        row_i, reason = point
        last = out[-1]
        # Move blank rows just before the change to the new segment's start? Keep them in the old one.
        new = Segment(
            index=next_index, role=last.role, title=last.title, has_header=last.has_header,
            header_rows=0, columns=list(last.columns), rows=last.rows[row_i:],
            line_numbers=last.line_numbers[row_i:], split_reason=reason,
            first_line=last.line_numbers[row_i],
        )
        next_index += 1
        last.rows = last.rows[:row_i]
        last.line_numbers = last.line_numbers[:row_i]
        out.append(new)


def read_file(path: str | Path) -> RawFile:
    path = Path(path)
    rows, kind, encoding, delimiter = read_rows(path)
    n_lines = len(rows)
    rows = normalize_width(rows)
    notes: list[str] = []
    segments = split_by_tables(rows)
    segments = [trim_columns(s) for s in segments]
    join_lookups(segments, notes)
    final: list[Segment] = []
    for s in segments:
        if s.role == "flights":
            final.extend(split_by_format(s, len(segments) + len(final)))
        else:
            final.append(s)
    for i, s in enumerate(final):
        s.index = i
    log.info(
        "read %s: kind=%s encoding=%s delimiter=%r lines=%d segments=%d",
        path.name, kind, encoding, delimiter, n_lines, len(final),
    )
    return RawFile(
        path=str(path), kind=kind, encoding=encoding, delimiter=delimiter,
        n_lines=n_lines, segments=final, notes=notes,
    )


# ------------------------------------------------------------------- profiling


def infer_type(values: list[str]) -> str:
    vals = [v for v in values if v]
    if not vals:
        return "empty"

    def share(pred) -> float:  # type: ignore[no-untyped-def]
        return sum(1 for v in vals if pred(v)) / len(vals)

    if share(is_date_like) >= 0.9:
        return "date"
    if share(lambda v: bool(SLASH_INT_RE.match(v))) >= 0.9:
        return "slash_pair"
    if share(lambda v: bool(HHMM_RE.match(v))) >= 0.5 and share(lambda v: bool(HHMM_RE.match(v) or HDOTMM_RE.match(v))) >= 0.9:
        return "duration_hhmm"
    if share(lambda v: bool(INT_RE.match(v))) >= 0.95:
        return "integer"
    if share(lambda v: bool(NUM_RE.match(v))) >= 0.95:
        return "decimal"
    if share(lambda v: bool(TAIL_LIKE_RE.match(v))) >= 0.9:
        return "tail_number"
    if share(lambda v: re.sub(r"[\s\-]", "", v).upper() in AIRCRAFT_TYPES) >= 0.9:
        return "aircraft_type"
    if share(lambda v: v.upper() in AIRPORT_SET or ("K" + v.upper()) in AIRPORT_SET or bool(re.match(r"^[A-Za-z0-9]{3,4}$", v))) >= 0.9:
        return "airport_code"
    if share(lambda v: bool(ROUTE_RE.match(v))) >= 0.9:
        return "route"
    return "text"


def profile_notes(itype: str, vals: list[str]) -> list[str]:
    notes: list[str] = []
    if itype == "date":
        parts = [DATE_NUMERIC_RE.match(v) for v in vals]
        parts = [p for p in parts if p]
        if parts:
            p1 = [int(p.group(1)) for p in parts]
            p2 = [int(p.group(2)) for p in parts]
            notes.append(f"numeric date parts: first part max={max(p1)}, second part max={max(p2)}")
            if max(p1) > 12 and max(p1) <= 31 and max(p2) <= 12:
                notes.append("first part goes above 12: day-first dates")
            elif max(p2) > 12 and max(p1) <= 12:
                notes.append("second part goes above 12: month-first dates")
    if itype == "duration_hhmm":
        dots = sum(1 for v in vals if HDOTMM_RE.match(v))
        if dots:
            notes.append(f"{dots} values use '.' instead of ':' (like '1.30'); in an h:mm column they mean hours.minutes")
    if itype == "decimal":
        two_dp = [v for v in vals if HDOTMM_RE.match(v)]
        if two_dp and len(two_dp) >= 0.5 * len(vals) and all(int(v.split(".")[1]) < 60 for v in two_dp):
            notes.append("most values have 2 decimals and all are below .60: they may be h.mm, not decimal hours")
    return notes


def profile_column(name: str, position: int, values: list[str], mask: "Masker | None" = None) -> ColumnProfile:
    n = len(values)
    vals = [v for v in values if v]
    itype = infer_type(values)
    shapes = Counter(shape(v) for v in vals)
    top = [ShapeCount(shape=s, share=round(c / max(1, len(vals)), 3)) for s, c in shapes.most_common(5)]
    distinct = len(set(vals))
    lo = hi = None
    if itype in ("integer", "decimal"):
        nums = [float(v) for v in vals if NUM_RE.match(v)]
        if nums:
            lo, hi = f"{min(nums):g}", f"{max(nums):g}"
    elif itype in ("duration_hhmm", "date", "airport_code", "aircraft_type", "slash_pair"):
        lo, hi = min(vals), max(vals)
    uniq = list(dict.fromkeys(vals))
    step = max(1, len(uniq) // 5)
    examples = uniq[::step][:5]
    if mask is not None:
        examples = [mask.value(v) for v in examples]
    return ColumnProfile(
        name=name, position=position, inferred_type=itype, shapes=top,
        blank_share=round(1 - len(vals) / max(1, n), 3), distinct=distinct,
        min=lo, max=hi, examples=examples, notes=profile_notes(itype, vals),
    )


def column_values(seg: Segment, column: str, start: int = 0, end: int | None = None) -> list[str]:
    j = seg.columns.index(column)
    rows = [r for r in seg.rows[start:end] if not is_blank(r)]
    return [r[j] for r in rows]


def profile_segment(seg: Segment, mask: "Masker | None" = None) -> list[ColumnProfile]:
    return [profile_column(c, j, column_values(seg, c), mask) for j, c in enumerate(seg.columns)]


# ------------------------------------------------------------------- masking

SAFE_WORDS = {
    w.lower()
    for w in """route to from and with w/ the a of for in at on solo dual night day xc cross country
    pattern work landings landing takeoffs approach approaches ils rnav vor ndb gps loc hold holds hood
    instrument actual simulated stage check checkride checkout before rental practice area smooth air
    steep turns slow flight stalls short soft field ground reference maneuvers engine out currency
    gusty crosswind first discovery safety pilot instructor cfi cfii total totals page time flight
    yes no bfr ipc airplane piston cessna piper cirrus diamond beechcraft fixed tricycle single
    land sea flew review endorsement""".split()
}


class Masker:
    """Masks personal data. The same real value always gets the same fake value."""

    def __init__(self, salt: str = "skylog") -> None:
        self.salt = salt

    def _rng(self, value: str) -> random.Random:
        return random.Random(hashlib.sha256((self.salt + value).encode()).hexdigest())

    def fake_tail(self, tail: str) -> str:
        rng = self._rng(tail.upper())
        out = [tail[0]]
        for ch in tail[1:]:
            if ch.isdigit():
                out.append(str(rng.randint(1 if len(out) == 1 else 0, 9)))
            elif ch.isalpha():
                letter = rng.choice("ABCDEFGHJKLMNPRSTUVWXYZ")
                out.append(letter if ch.isupper() else letter.lower())
            else:
                out.append(ch)
        return "".join(out)

    def fake_word(self, word: str) -> str:
        rng = self._rng(word)
        out = []
        for ch in word:
            if ch.isalpha():
                c = rng.choice("abcdefghijklmnopqrstuvwxyz")
                out.append(c.upper() if ch.isupper() else c)
            else:
                out.append(ch)
        return "".join(out)

    def value(self, v: str) -> str:
        s = v.strip()
        if not s:
            return v
        if TAIL_LIKE_RE.match(s):
            return self.fake_tail(s)
        if is_date_like(s) or is_number_like(s) or ROUTE_RE.match(s) and s.upper() == s:
            return v
        if re.sub(r"[\s\-]", "", s).upper() in AIRCRAFT_TYPES or CODE_RE.match(s) and s.upper() == s:
            return v
        return " ".join(self.mask_word(w) for w in s.split(" "))

    def mask_word(self, w: str) -> str:
        core = w.strip(".,;:!?()")
        if not core:
            return w
        if core.lower() in SAFE_WORDS:
            return w
        if re.match(r"^[A-Z0-9]{3,4}(-[A-Z0-9]{3,4})*$", core):  # airport codes and routes
            return w
        if re.match(r"^[\d.:/\-()a-z]*\d[\d.:/\-()a-z]*$", core):  # numbers like 61.87(n)
            return w
        if TAIL_LIKE_RE.match(core):
            return w.replace(core, self.fake_tail(core))
        return w.replace(core, self.fake_word(core))

    def row(self, row: list[str]) -> list[str]:
        return [self.value(c) for c in row]


def sample_rows(seg: Segment, n: int = 30) -> list[int]:
    """Row positions for a sample: the first 10 rows, then rows spread over the segment."""
    idx = list(range(len(seg.rows)))
    if len(idx) <= n:
        return idx
    head = idx[:10]
    rest = idx[10:]
    step = len(rest) / (n - 10)
    spread = [rest[int(k * step)] for k in range(n - 10)]
    return sorted(set(head + spread))


def masked_sample(seg: Segment, masker: Masker, n: int = 30) -> list[list[str]]:
    return [masker.row(seg.rows[i]) for i in sample_rows(seg, n)]
