"""Scoring and reports.

Run one configuration on a split:
    uv run python -m logbook.evals --split dev --config <name>
Pick the best dev configuration, then run it once on the held-out test set:
    uv run python -m logbook.evals --select-best
    uv run python -m logbook.evals --split test --config best
Compare dev runs:
    uv run python -m logbook.evals --compare
"""

from __future__ import annotations

import argparse
import csv
import json
import logging
import shutil
from collections import defaultdict
from pathlib import Path
from typing import Any

from pydantic import BaseModel, Field

from logbook.costs import ROOT, total_spend
from logbook.fingerprint import MappingStore, fingerprint
from logbook.generate import TRAPS
from logbook.llm import CachedClient
from logbook.mapper import build_request
from logbook.pipeline import CONFIGS, Config, Context, FileOutcome, process_file
from logbook.queue import HumanQueue, SimulatedHuman
from logbook.read import Masker, RawFile, read_file
from logbook.runner import MappingError, run_file
from logbook.schema import FIELD_TYPES, FIELDS, normalize_value, values_equal
from logbook.steps import Mapping
from logbook.validate import validate

log = logging.getLogger(__name__)

DATA_DIR = ROOT / "data" / "generated"
RUNS_DIR = ROOT / "runs"
BEST_FILE = RUNS_DIR / "best_config.json"
DEV_RUN_ORDER = ["baseline", "haiku", "sonnet"]

TARGETS = {
    "no_touch_rate": (">=", 0.80, "Imports with no human touch"),
    "min_field_accuracy": (">=", 0.99, "Accuracy per field (lowest field)"),
    "human_minutes_per_import": ("<=", 2.0, "Average human minutes per import"),
    "model_cost_per_import": ("<=", 0.25, "Model cost per import (USD)"),
    "share_within_10_min": (">=", 0.95, "Imports finished within 10 minutes"),
}


# ------------------------------------------------------------------- data


def list_files(split: str) -> list[dict[str, Any]]:
    metas = []
    for p in sorted((DATA_DIR / split).glob("*.meta.json")):
        m = json.loads(p.read_text())
        m["path"] = str(DATA_DIR / split / m["file"])
        metas.append(m)
    return metas


def load_meta(split: str, file: str) -> dict[str, Any]:
    stem = file.rsplit(".", 1)[0]
    m = json.loads((DATA_DIR / split / f"{stem}.meta.json").read_text())
    m["path"] = str(DATA_DIR / split / m["file"])
    return m


def load_truth(split: str, file: str) -> list[dict[str, Any]]:
    stem = file.rsplit(".", 1)[0]
    with (DATA_DIR / split / f"{stem}.truth.csv").open(encoding="utf-8") as fh:
        rows = list(csv.DictReader(fh))
    out = []
    for r in rows:
        d: dict[str, Any] = {}
        for f in FIELDS:
            v: Any = r[f]
            if FIELD_TYPES[f] == "hours":
                v = float(v)
            elif FIELD_TYPES[f] == "int":
                v = int(v)
            d[f] = normalize_value(f, v)
        out.append(d)
    return out


# ------------------------------------------------------------------- scoring


class FileScore(BaseModel):
    truth_rows: int
    output_rows: int
    matched: int
    missing: int
    extra: int
    cells: int
    correct: int
    field_correct: dict[str, int]
    perfect: bool
    wrong: list[dict[str, Any]] = Field(default_factory=list)

    @property
    def accuracy(self) -> float:
        return self.correct / self.cells if self.cells else 1.0


def match_rows(out: list[dict[str, Any]], truth: list[dict[str, Any]]) -> tuple[list[tuple[int, int]], list[int], list[int]]:
    """Pair output rows with truth rows on (date, tail_number, total_time), total within 0.1 h."""
    by_key: dict[tuple[Any, Any], list[int]] = defaultdict(list)
    for ti, t in enumerate(truth):
        by_key[(t["date"], t["tail_number"])].append(ti)
    used: set[int] = set()
    pairs: list[tuple[int, int]] = []
    extra: list[int] = []
    for oi, o in enumerate(out):
        cands = [ti for ti in by_key.get((o.get("date"), o.get("tail_number")), []) if ti not in used]
        best = None
        for ti in cands:
            if o.get("total_time") is None:
                continue
            diff = abs(o["total_time"] - truth[ti]["total_time"])
            if diff <= 0.1 + 1e-9 and (best is None or diff < best[0]):
                best = (diff, ti)
        if best is None:
            extra.append(oi)
        else:
            used.add(best[1])
            pairs.append((oi, best[1]))
    missing = [ti for ti in range(len(truth)) if ti not in used]
    return pairs, missing, extra


def score_rows(out: list[dict[str, Any]], truth: list[dict[str, Any]], keep_wrong: int = 200) -> FileScore:
    pairs, missing, extra = match_rows(out, truth)
    field_correct = {f: 0 for f in FIELDS}
    wrong: list[dict[str, Any]] = []
    for oi, ti in pairs:
        for f in FIELDS:
            if values_equal(f, out[oi].get(f), truth[ti][f]):
                field_correct[f] += 1
            elif len(wrong) < keep_wrong:
                wrong.append({"truth_row": ti, "field": f, "got": out[oi].get(f), "want": truth[ti][f]})
    cells = len(truth) * len(FIELDS)
    correct = sum(field_correct.values())
    return FileScore(
        truth_rows=len(truth), output_rows=len(out), matched=len(pairs), missing=len(missing), extra=len(extra),
        cells=cells, correct=correct, field_correct=field_correct,
        perfect=(correct == cells and not extra), wrong=wrong,
    )


def field_accuracy_for(raw: RawFile, mappings: dict[int, Mapping], truth: list[dict[str, Any]], field: str, seg_index: int) -> float:
    """Used by the simulated human: how right is one field under these mappings?"""
    try:
        good = validate(raw, mappings, run_file(raw, mappings))[1]
    except MappingError:
        return 0.0
    s = score_rows([r.values for r in good if r.segment == seg_index], truth, keep_wrong=0)
    seg = next(x for x in raw.segments if x.index == seg_index)
    data_rows = sum(1 for r in seg.rows if any(c.strip() for c in r))
    # Rows a candidate drops count as wrong, so a candidate cannot win by quarantining rows.
    return s.field_correct[field] / max(1, data_rows)


# ------------------------------------------------------------------- one run


def run_dir_for(split: str, config: str) -> Path:
    return RUNS_DIR / f"{split}_{config}"


def resolve_config(name: str) -> Config:
    if name == "best":
        if not BEST_FILE.exists():
            raise SystemExit("no best config yet: run --select-best on dev first")
        name = json.loads(BEST_FILE.read_text())["config"]
    if name not in CONFIGS:
        raise SystemExit(f"unknown config {name}; choose from {sorted(CONFIGS)} or best")
    return CONFIGS[name]


def prefetch_batch(cfg: Config, files: list[dict[str, Any]], client: CachedClient) -> None:
    """Batch mode: send the first mapper request of every new layout in one Message Batch."""
    assert cfg.model is not None
    seen: set[str] = set()
    items = []
    for meta in files:
        raw = read_file(meta["path"])
        masker = Masker(salt=meta["file"])
        for seg in raw.flight_segments:
            fp = fingerprint(meta["source"], seg)
            if fp in seen:
                continue
            seen.add(fp)
            items.append((build_request(cfg.model, meta["source"], seg, masker), "mapper", meta["file"]))
    log.info("prefetching %d mapper requests in one batch", len(items))
    client.prefetch_batch(items)


def run_eval(split: str, config_name: str, force: bool = False) -> dict[str, Any]:
    cfg = resolve_config(config_name)
    label = "best" if config_name == "best" else cfg.name
    rdir = run_dir_for(split, label)
    if split == "test":
        if config_name != "best":
            raise SystemExit("the test set is held out: run it only with --config best")
        if rdir.exists() and not force:
            raise SystemExit(f"{rdir} exists: the test set runs once (use --force only to re-score from the cache)")
    if rdir.exists():
        shutil.rmtree(rdir)
    (rdir / "files").mkdir(parents=True)
    spend_before = total_spend()
    client = CachedClient() if cfg.mapper != "baseline" else None
    ctx = Context(config=cfg, store=MappingStore(rdir / "mappings"), queue=HumanQueue(rdir / "queue.json"),
                  client=client, traces_dir=rdir / "traces")
    files = list_files(split)
    if cfg.batch and client is not None:
        prefetch_batch(cfg, files, client)
    results = []
    for meta in files:
        truth = load_truth(split, meta["file"])
        ctx.human = SimulatedHuman(truth)
        outcome = process_file(Path(meta["path"]), meta["source"], ctx, truth_rows=truth, traps=meta["traps"])
        final = score_rows(outcome.final_rows, truth)
        auto = score_rows(outcome.auto_rows, truth, keep_wrong=0)
        record = {"outcome": outcome.model_dump(mode="json"), "score": final.model_dump(), "auto_score": auto.model_dump()}
        (rdir / "files" / f"{meta['file']}.json").write_text(json.dumps(record["outcome"], indent=1))
        (rdir / "files" / f"{meta['file']}.score.json").write_text(json.dumps({"score": record["score"], "auto_score": record["auto_score"]}, indent=1))
        results.append((meta, outcome, final, auto))
    metrics = aggregate(results)
    metrics["config"] = cfg.model_dump() | {"label": label, "model": cfg.model}
    metrics["split"] = split
    metrics["api_spend_this_run_usd"] = round(total_spend() - spend_before, 4)
    metrics["api_spend_total_usd"] = round(total_spend(), 4)
    (rdir / "config.json").write_text(json.dumps(metrics["config"], indent=2))
    (rdir / "metrics.json").write_text(json.dumps(metrics, indent=2))
    (rdir / "report.md").write_text(report_md(metrics))
    log.info("run %s done: %s", rdir.name, json.dumps(metrics["headline"]))
    return metrics


# ------------------------------------------------------------------- metrics


def pct(values: list[float], q: float) -> float:
    if not values:
        return 0.0
    vs = sorted(values)
    k = (len(vs) - 1) * q
    lo, hi = int(k), min(int(k) + 1, len(vs) - 1)
    return vs[lo] + (vs[hi] - vs[lo]) * (k - lo)


def group_metrics(items: list[tuple[dict[str, Any], FileOutcome, FileScore, FileScore]]) -> dict[str, Any]:
    n = len(items)
    cells = sum(s.cells for _, _, s, _ in items)
    correct = sum(s.correct for _, _, s, _ in items)
    return {
        "files": n,
        "accuracy": round(correct / cells, 5) if cells else None,
        "perfect_rate": round(sum(s.perfect for _, _, s, _ in items) / n, 4) if n else None,
        "no_touch_rate": round(sum(o.status == "auto" for _, o, _, _ in items) / n, 4) if n else None,
        "human_minutes_per_import": round(sum(o.human_minutes for _, o, _, _ in items) / n, 3) if n else None,
        "model_cost_per_import": round(sum(o.model_cost_usd for _, o, _, _ in items) / n, 5) if n else None,
    }


def aggregate(results: list[tuple[dict[str, Any], FileOutcome, FileScore, FileScore]]) -> dict[str, Any]:
    n = len(results)
    field_cells = {f: sum(s.truth_rows for _, _, s, _ in results) for f in FIELDS}
    field_correct = {f: sum(s.field_correct[f] for _, _, s, _ in results) for f in FIELDS}
    per_field = {f: round(field_correct[f] / field_cells[f], 5) if field_cells[f] else None for f in FIELDS}
    sent = [o.status != "auto" for _, o, _, _ in results]
    auto_error = [not a.perfect for _, _, _, a in results]
    tp = sum(1 for s, e in zip(sent, auto_error) if s and e)
    precision = tp / sum(sent) if sum(sent) else None
    recall = tp / sum(auto_error) if sum(auto_error) else None
    times = [o.time_s for _, o, _, _ in results]
    g = group_metrics(results)
    headline = {
        "files": n,
        "no_touch_rate": g["no_touch_rate"],
        "accuracy": g["accuracy"],
        "min_field_accuracy": min(v for v in per_field.values() if v is not None),
        "perfect_rate": g["perfect_rate"],
        "routing_precision": round(precision, 4) if precision is not None else None,
        "routing_recall": round(recall, 4) if recall is not None else None,
        "human_minutes_per_import": g["human_minutes_per_import"],
        "model_cost_per_import": g["model_cost_per_import"],
        "time_p50_s": round(pct(times, 0.5), 2),
        "time_p95_s": round(pct(times, 0.95), 2),
        "share_within_10_min": round(sum(t <= 600 for t in times) / n, 4) if n else None,
        "manual_files": sum(o.status == "manual" for _, o, _, _ in results),
        "answered_files": sum(o.status == "answered" for _, o, _, _ in results),
        "silent_errors": sum(1 for _, o, s, _ in results if o.status == "auto" and not s.perfect),
        "missing_rows": sum(s.missing for _, _, s, _ in results),
        "extra_rows": sum(s.extra for _, _, s, _ in results),
        "model_calls": sum(o.model_calls for _, o, _, _ in results),
        "saved_mapping_hits": sum(o.saved_mapping_hits for _, o, _, _ in results),
        "files_reaching_agent": sum(1 for _, o, _, _ in results if o.agent),
    }
    by_source: dict[str, list[Any]] = defaultdict(list)
    by_trap: dict[str, list[Any]] = defaultdict(list)
    for item in results:
        by_source[item[0]["source"]].append(item)
        for t in item[0]["traps"]:
            by_trap[t].append(item)
    files = []
    for meta, o, s, a in results:
        files.append({
            "file": meta["file"], "source": meta["source"], "traps": meta["traps"], "status": o.status,
            "accuracy": round(s.accuracy, 5), "perfect": s.perfect, "auto_perfect": a.perfect, "missing": s.missing,
            "extra": s.extra, "human_minutes": o.human_minutes, "questions": o.questions,
            "model_cost_usd": o.model_cost_usd, "time_s": o.time_s, "route": o.route,
            "min_confidence": o.min_confidence, "wrong_fields": sorted({w["field"] for w in s.wrong}),
        })
    return {
        "headline": headline,
        "targets": target_table(headline),
        "per_field": per_field,
        "per_source": {k: group_metrics(v) for k, v in sorted(by_source.items())},
        "per_trap": {t: group_metrics(by_trap[t]) for t in TRAPS if t in by_trap},
        "files": files,
    }


def target_table(h: dict[str, Any]) -> list[dict[str, Any]]:
    rows = []
    for key, (op, thr, label) in TARGETS.items():
        val = h.get(key)
        met = val is not None and (val >= thr if op == ">=" else val <= thr)
        rows.append({"target": label, "metric": key, "threshold": f"{op} {thr}", "result": val, "met": met})
    return rows


def report_md(m: dict[str, Any]) -> str:
    h = m["headline"]
    lines = [f"# Run {m['split']}_{m['config']['label']}", "", "## Headline", ""]
    lines += [f"- {k}: {v}" for k, v in h.items()]
    lines += ["", "## Targets", "", "| Target | Threshold | Result | Met |", "|---|---|---|---|"]
    lines += [f"| {t['target']} | {t['threshold']} | {t['result']} | {'met' if t['met'] else 'missed'} |" for t in m["targets"]]
    lines += ["", "## Per field", "", "| Field | Accuracy |", "|---|---|"]
    lines += [f"| {f} | {v} |" for f, v in m["per_field"].items()]
    for title, key in (("Per source", "per_source"), ("Per trap", "per_trap")):
        lines += ["", f"## {title}", "", "| Group | Files | Accuracy | Perfect | No-touch | Minutes | Cost |", "|---|---|---|---|---|---|---|"]
        for k, g in m[key].items():
            lines.append(f"| {k} | {g['files']} | {g['accuracy']} | {g['perfect_rate']} | {g['no_touch_rate']} | {g['human_minutes_per_import']} | {g['model_cost_per_import']} |")
    lines += ["", "## Files", "", "| File | Source | Status | Accuracy | Perfect | Minutes | Cost | Route |", "|---|---|---|---|---|---|---|---|"]
    for f in m["files"]:
        lines.append(f"| {f['file']} | {f['source']} | {f['status']} | {f['accuracy']} | {f['perfect']} | {f['human_minutes']} | {f['model_cost_usd']} | {' > '.join(f['route'])} |")
    return "\n".join(lines) + "\n"


# ------------------------------------------------------------------- comparison and best config


def load_metrics(split: str, label: str) -> dict[str, Any] | None:
    p = run_dir_for(split, label) / "metrics.json"
    return json.loads(p.read_text()) if p.exists() else None


def dev_runs() -> list[dict[str, Any]]:
    out = []
    for p in sorted(RUNS_DIR.glob("dev_*/metrics.json")):
        out.append(json.loads(p.read_text()))
    return out


def select_best() -> dict[str, Any]:
    """Pick the dev configuration that meets the most targets; then most no-touch,
    then highest accuracy, then lowest cost. Uses dev only."""
    runs = dev_runs()
    if not runs:
        raise SystemExit("no dev runs yet")

    def key(m: dict[str, Any]) -> tuple[float, ...]:
        h = m["headline"]
        return (sum(t["met"] for t in m["targets"]), h["no_touch_rate"] or 0, h["accuracy"] or 0, -(h["model_cost_per_import"] or 0))

    best = max(runs, key=key)
    choice = {
        "config": best["config"]["name"],
        "reason": "most targets met on dev, then highest no-touch rate, then accuracy, then lowest cost",
        "dev_scores": {m["config"]["name"]: {"targets_met": sum(t["met"] for t in m["targets"]), **m["headline"]} for m in runs},
    }
    BEST_FILE.write_text(json.dumps(choice, indent=2))
    return choice


def compare_table() -> str:
    runs = dev_runs()
    cols = ["no_touch_rate", "accuracy", "min_field_accuracy", "perfect_rate", "routing_precision", "routing_recall",
            "human_minutes_per_import", "model_cost_per_import", "time_p50_s", "time_p95_s", "silent_errors"]
    lines = ["| Config | " + " | ".join(cols) + " |", "|---|" + "---|" * len(cols)]
    for m in runs:
        h = m["headline"]
        lines.append(f"| {m['config']['name']} | " + " | ".join(str(h.get(c)) for c in cols) + " |")
    return "\n".join(lines)


# ------------------------------------------------------------------- failure analysis


def failure_analysis(labels: list[str]) -> dict[str, Any]:
    """Worst files and most common wrong fields, from the automatic output (before any person),
    plus the fields people were asked about. Reads stored runs only."""
    files = []
    wrong_fields: dict[str, int] = defaultdict(int)
    asked: dict[str, int] = defaultdict(int)
    for label in labels:
        rdir = RUNS_DIR / label
        split = label.split("_")[0]
        for p in sorted((rdir / "files").glob("*.json")):
            if p.name.endswith(".score.json"):
                continue
            o = FileOutcome.model_validate_json(p.read_text())
            truth = load_truth(split, o.file)
            auto = score_rows(o.auto_rows, truth, keep_wrong=100000)
            per_field: dict[str, int] = defaultdict(int)
            for w in auto.wrong:
                per_field[w["field"]] += 1
            for f, n in per_field.items():
                wrong_fields[f] += 1  # files with this field wrong
            q = HumanQueue(rdir / "queue.json")
            for item in q.items:
                if item.file == o.file and item.field:
                    asked[item.field] += 1
            files.append({
                "run": label, "file": o.file, "source": o.source, "traps": o.traps, "status": o.status,
                "human_minutes": o.human_minutes, "auto_accuracy": round(auto.accuracy, 4),
                "auto_missing": auto.missing, "auto_extra": auto.extra,
                "auto_wrong_fields": dict(sorted(per_field.items(), key=lambda x: -x[1])),
                "min_confidence": o.min_confidence, "route": o.route,
            })
    rank = {"manual": 0, "answered": 1, "pending": 1, "auto": 2}
    worst = sorted(files, key=lambda f: (rank[f["status"]], -f["human_minutes"], f["auto_accuracy"]))[:10]
    return {
        "worst_files": worst,
        "wrong_fields_in_auto_output": dict(sorted(wrong_fields.items(), key=lambda x: -x[1])),
        "fields_asked": dict(sorted(asked.items(), key=lambda x: -x[1])),
    }


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    for noisy in ("httpx", "httpx2", "anthropic"):
        logging.getLogger(noisy).setLevel(logging.WARNING)
    ap = argparse.ArgumentParser()
    ap.add_argument("--split", choices=["dev", "test"])
    ap.add_argument("--config")
    ap.add_argument("--select-best", action="store_true")
    ap.add_argument("--compare", action="store_true")
    ap.add_argument("--force", action="store_true")
    ap.add_argument("--failures", nargs="+", metavar="RUN", help="failure analysis over stored runs, e.g. dev_sonnet_agent_batch test_best")
    args = ap.parse_args()
    if args.select_best:
        print(json.dumps(select_best(), indent=2))
        return
    if args.failures:
        print(json.dumps(failure_analysis(args.failures), indent=1))
        return
    if args.compare:
        print(compare_table())
        return
    if not args.split or not args.config:
        ap.error("--split and --config are required")
    m = run_eval(args.split, args.config, force=args.force)
    print(json.dumps(m["headline"], indent=2))
    for t in m["targets"]:
        print(f"{t['target']:<45} {t['threshold']:>8}  {t['result']!s:>8}  {'met' if t['met'] else 'MISSED'}")


if __name__ == "__main__":
    main()
