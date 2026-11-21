"""Self-hosted web app: the engagement, the data, the pipeline running live, and the evals.

Run: uv run python -m logbook.server        (http://127.0.0.1:8000)

The JSON API lives under /api; the static front end (web/) is served at /.
Runs started from the app replay model calls from the disk cache ($0).
Live API calls are locked: the server refuses them unless it was started with --allow-live.
Even then they are opt-in per run and count against the same budget stop as the evals.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import logging
import threading
import time
import uuid
from pathlib import Path
from typing import Any

import uvicorn
from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from openpyxl import load_workbook
from pydantic import BaseModel

from logbook.costs import BUDGET_STOP_USD, BUDGET_USD, total_spend
from logbook.evals import BEST_FILE, RUNS_DIR, list_files, load_meta, load_truth, score_rows
from logbook.fingerprint import MappingStore, fingerprint
from logbook.llm import CachedClient, NoNetwork
from logbook.mapper import build_request
from logbook.pipeline import CONFIGS, Context, FileOutcome, process_file
from logbook.queue import HumanQueue, SimulatedHuman
from logbook.read import Masker, masked_sample, profile_segment, read_file
from logbook.schema import FIELDS

log = logging.getLogger(__name__)

ROOT = Path(__file__).resolve().parents[2]
WEB_DIR = ROOT / "web"
APP_RUNS = RUNS_DIR / "app"
# Set only by `--allow-live` on the command line. A web request can never turn it on.
ALLOW_LIVE = False

EVAL_RUN_ORDER = ["dev_baseline", "dev_haiku", "dev_haiku_agent", "dev_sonnet", "dev_sonnet_agent",
                  "dev_sonnet_agent_batch", "test_best"]

app = FastAPI(title="Logbook Import", docs_url="/api/docs", openapi_url="/api/openapi.json")


@app.middleware("http")
async def no_stale_assets(request, call_next):  # type: ignore[no-untyped-def]
    """The front end has no build step: tell browsers to re-check files so edits show at once."""
    response = await call_next(request)
    if not request.url.path.startswith("/api/"):
        response.headers["Cache-Control"] = "no-cache"
    return response


# ------------------------------------------------------------------- files and data


def file_meta(split: str) -> list[dict[str, Any]]:
    return [{k: m[k] for k in ("file", "split", "source", "traps", "n_flights", "rows_written", "encoding", "delimiter")}
            for m in list_files(split)]


_cache_map: dict[str, dict[str, bool]] = {}


def first_call_cached(config: str) -> dict[str, bool]:
    """For each file: is the first mapper request of every segment in the disk cache?"""
    if config in _cache_map:
        return _cache_map[config]
    cfg = CONFIGS[config]
    client = CachedClient(allow_network=False)
    out: dict[str, bool] = {}
    for split in ("dev", "test"):
        for m in list_files(split):
            if cfg.model is None:
                out[m["file"]] = True
                continue
            raw = read_file(m["path"])
            masker = Masker(salt=m["file"])
            out[m["file"]] = all(
                client.is_cached(build_request(cfg.model, m["source"], seg, masker), batch=cfg.batch)
                for seg in raw.flight_segments
            )
    _cache_map[config] = out
    return out


def raw_lines(path: Path, encoding: str, n: int = 80) -> list[str]:
    if path.suffix == ".xlsx":
        wb = load_workbook(path, read_only=True, data_only=True)
        rows = []
        for i, r in enumerate(wb.worksheets[0].iter_rows(values_only=True)):
            if i >= n:
                break
            rows.append("\t".join("" if v is None else str(v) for v in r))
        return rows
    text = path.read_bytes().decode(encoding if encoding not in ("xlsx", None) else "utf-8", errors="replace")
    return text.splitlines()[:n]


@app.get("/api/overview")
def overview() -> dict[str, Any]:
    best = json.loads(BEST_FILE.read_text())["config"] if BEST_FILE.exists() else None
    return {
        "spend_usd": round(total_spend(), 4),
        "budget_usd": BUDGET_USD,
        "budget_stop_usd": BUDGET_STOP_USD,
        "live_allowed": ALLOW_LIVE,
        "best_config": best,
        "configs": [
            {"name": c.name, "mapper": c.mapper, "model": c.model, "agent": c.agent, "batch": c.batch}
            for c in CONFIGS.values()
        ],
        "files": {"dev": file_meta("dev"), "test": file_meta("test")},
    }


@app.get("/api/cache/{config}")
def cache_status(config: str) -> dict[str, bool]:
    if config not in CONFIGS:
        raise HTTPException(404, f"unknown config {config}")
    return first_call_cached(config)


@app.get("/api/file/{split}/{name}")
def file_detail(split: str, name: str) -> dict[str, Any]:
    if split not in ("dev", "test"):
        raise HTTPException(404, "split must be dev or test")
    try:
        meta = load_meta(split, name)
    except FileNotFoundError as e:
        raise HTTPException(404, f"no file {name}") from e
    path = Path(meta["path"])
    raw = read_file(path)
    masker = Masker(salt=name)
    segs = []
    for s in raw.segments:
        seg: dict[str, Any] = {
            "index": s.index, "role": s.role, "title": s.title, "has_header": s.has_header,
            "header_rows": s.header_rows, "why": s.split_reason, "rows": len(s.rows), "first_line": s.first_line,
            "columns": s.columns,
        }
        if s.role == "flights":
            sample_idx = list(range(min(6, len(s.rows))))
            seg["raw_sample"] = [s.rows[i] for i in sample_idx]
            seg["masked_sample"] = masked_sample(s.model_copy(update={"rows": [s.rows[i] for i in sample_idx]}), masker, 6)
            seg["profiles"] = [p.model_dump() for p in profile_segment(s, masker)]
            seg["fingerprint"] = fingerprint(meta["source"], s)
        segs.append(seg)
    truth = load_truth(split, name)
    return {
        "meta": {k: meta[k] for k in meta if k != "path"},
        "raw_lines": raw_lines(path, meta["encoding"]),
        "segments": segs,
        "notes": raw.notes,
        "truth_head": truth[:6],
        "fields": FIELDS,
    }


# ------------------------------------------------------------------- evals


def routing_and_calibration(label: str) -> dict[str, Any]:
    """Confusion matrix of 'sent to a person' against 'automatic output had an error', and
    (min confidence, automatic output right?) points for calibration."""
    files_dir = RUNS_DIR / label / "files"
    tp = fp = fn = tn = 0
    points = []
    for p in sorted(files_dir.glob("*.json")):
        if p.name.endswith(".score.json"):
            continue
        o = FileOutcome.model_validate_json(p.read_text())
        sc = json.loads((files_dir / f"{o.file}.score.json").read_text())
        auto_ok = sc["auto_score"]["perfect"]
        sent = o.status != "auto"
        if sent and not auto_ok:
            tp += 1
        elif sent and auto_ok:
            fp += 1
        elif not sent and not auto_ok:
            fn += 1
        else:
            tn += 1
        points.append({"file": o.file, "min_confidence": o.min_confidence, "auto_ok": auto_ok, "status": o.status,
                       "questions": o.questions})
    return {"confusion": {"sent_needed": tp, "sent_not_needed": fp, "auto_wrong": fn, "auto_right": tn},
            "calibration": points}


@app.get("/api/evals")
def evals() -> dict[str, Any]:
    runs: dict[str, Any] = {}
    for label in EVAL_RUN_ORDER:
        mpath = RUNS_DIR / label / "metrics.json"
        if not mpath.exists():
            continue
        m = json.loads(mpath.read_text())
        m |= routing_and_calibration(label)
        runs[label] = m
    replay = RUNS_DIR / "dev_haiku_agent" / "agent_replay.json"
    manual = json.loads((WEB_DIR / "content" / "manual_baseline.json").read_text())
    failures = RUNS_DIR / "failure_analysis_all.json"
    return {
        "runs": runs,
        "order": [r for r in EVAL_RUN_ORDER if r in runs],
        "best_config": json.loads(BEST_FILE.read_text()) if BEST_FILE.exists() else None,
        "manual": manual,
        "agent_replay": json.loads(replay.read_text()) if replay.exists() else None,
        "failures": json.loads(failures.read_text()) if failures.exists() else None,
        "spend_usd": round(total_spend(), 4),
    }


# ------------------------------------------------------------------- live runs


class RunRequest(BaseModel):
    split: str
    files: list[str]
    config: str
    live: bool = False


class Run:
    def __init__(self, req: RunRequest) -> None:
        self.id = uuid.uuid4().hex[:10]
        self.req = req
        self.events: list[dict[str, Any]] = []
        self.done = False
        self.lock = threading.Lock()

    def add(self, event: dict[str, Any]) -> None:
        with self.lock:
            event = {"seq": len(self.events), "t": round(time.time(), 3), **event}
            self.events.append(event)


RUNS: dict[str, Run] = {}
RUN_GATE = threading.Lock()  # one run at a time: runs share the budget and the CPU


def execute(run: Run) -> None:
    req = run.req
    cfg = CONFIGS[req.config]
    rdir = APP_RUNS / run.id
    client = CachedClient(allow_network=req.live) if cfg.model else None
    ctx = Context(config=cfg, store=MappingStore(rdir / "mappings"), queue=HumanQueue(rdir / "queue.json"),
                  client=client, traces_dir=rdir / "traces", on_event=run.add)
    spend_before = total_spend()
    summary = {"files": 0, "auto": 0, "answered": 0, "manual": 0, "errors": 0, "cost": 0.0, "minutes": 0.0,
               "cells": 0, "correct": 0, "perfect": 0, "calls": 0, "cached_calls": 0, "time_s": 0.0}
    run.add({"kind": "run_start", "config": cfg.model_dump() | {"model": cfg.model}, "files": req.files,
             "split": req.split, "live": req.live})
    try:
        for name in req.files:
            meta = load_meta(req.split, name)
            truth = load_truth(req.split, name)
            ctx.human = SimulatedHuman(truth)
            run.add({"kind": "file_start", "file": name, "source": meta["source"], "traps": meta["traps"],
                     "flights": meta["n_flights"]})
            ev_start = len(run.events)
            try:
                o = process_file(Path(meta["path"]), meta["source"], ctx, truth_rows=truth, traps=meta["traps"])
            except NoNetwork as e:
                summary["errors"] += 1
                run.add({"kind": "error", "file": name, "reason": "not_cached",
                         "message": f"{e}. This file needs a live API call: run it in order with the files before it, or start the server with --allow-live."})
                continue
            except Exception as e:  # show the failure in the app instead of losing the run
                log.exception("run %s file %s failed", run.id, name)
                summary["errors"] += 1
                run.add({"kind": "error", "file": name, "reason": "exception", "message": str(e)[:400]})
                continue
            s = score_rows(o.final_rows, truth, keep_wrong=0)
            a = score_rows(o.auto_rows, truth, keep_wrong=0)
            step_events = [e for e in run.events[ev_start:] if e["kind"] in ("mapper", "agent_step") and e.get("via") != "rules"]
            summary["files"] += 1
            summary[o.status if o.status in ("auto", "answered", "manual") else "manual"] += 1
            summary["cost"] += o.model_cost_usd
            summary["minutes"] += o.human_minutes
            summary["cells"] += s.cells
            summary["correct"] += s.correct
            summary["perfect"] += int(s.perfect)
            summary["calls"] += o.model_calls
            summary["cached_calls"] += sum(1 for e in step_events if e.get("cached"))
            summary["time_s"] += o.time_s
            run.add({"kind": "scored", "file": name, "status": o.status, "accuracy": round(s.accuracy, 5),
                     "perfect": s.perfect, "auto_accuracy": round(a.accuracy, 5), "auto_perfect": a.perfect,
                     "missing": s.missing, "extra": s.extra, "cost": o.model_cost_usd, "minutes": o.human_minutes,
                     "time_s": o.time_s, "route": o.route,
                     "mappings": {str(k): v.model_dump(mode="json", exclude={"questions"}) for k, v in o.mappings.items()}})
    finally:
        summary["spent_now_usd"] = round(total_spend() - spend_before, 6)
        summary["spend_total_usd"] = round(total_spend(), 4)
        summary["cost"] = round(summary["cost"], 6)
        run.add({"kind": "run_done", **summary})
        run.done = True
        RUN_GATE.release()


@app.post("/api/runs")
def start_run(req: RunRequest) -> dict[str, str]:
    if req.config not in CONFIGS:
        raise HTTPException(400, f"unknown config {req.config}")
    if req.split not in ("dev", "test"):
        raise HTTPException(400, "split must be dev or test")
    known = {m["file"] for m in list_files(req.split)}
    bad = [f for f in req.files if f not in known]
    if bad or not req.files:
        raise HTTPException(400, f"unknown files: {bad}" if bad else "pick at least one file")
    if req.live and not ALLOW_LIVE:
        raise HTTPException(403, "live API calls are off on this server; start it with --allow-live to allow them")
    if req.live and total_spend() >= BUDGET_STOP_USD:
        raise HTTPException(400, f"the budget stop (${BUDGET_STOP_USD:.2f}) is reached; live calls are off")
    if not RUN_GATE.acquire(blocking=False):
        raise HTTPException(409, "a run is already going; wait for it to finish")
    run = Run(req)
    RUNS[run.id] = run
    threading.Thread(target=execute, args=(run,), daemon=True).start()
    return {"run_id": run.id}


@app.get("/api/runs/{run_id}/events")
async def run_events(run_id: str, after: int = -1) -> StreamingResponse:
    run = RUNS.get(run_id)
    if run is None:
        raise HTTPException(404, "unknown run")

    async def stream():  # server-sent events
        i = after + 1
        while True:
            while i < len(run.events):
                yield f"data: {json.dumps(run.events[i], default=str)}\n\n"
                i += 1
            if run.done and i >= len(run.events):
                break
            await asyncio.sleep(0.05)

    return StreamingResponse(stream(), media_type="text/event-stream", headers={"Cache-Control": "no-cache"})


# ------------------------------------------------------------------- static front end


@app.get("/")
def index() -> FileResponse:
    return FileResponse(WEB_DIR / "index.html")


app.mount("/", StaticFiles(directory=WEB_DIR), name="web")


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    for noisy in ("httpx", "httpx2", "anthropic"):
        logging.getLogger(noisy).setLevel(logging.WARNING)
    ap = argparse.ArgumentParser()
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=8000)
    ap.add_argument("--allow-live", action="store_true",
                    help="let the app make real Claude API calls for requests missing from the cache (costs money)")
    args = ap.parse_args()
    global ALLOW_LIVE
    ALLOW_LIVE = args.allow_live
    print(f"Logbook Import: http://{args.host}:{args.port}")
    print("Live API calls: ON (real money, budget stop applies)" if ALLOW_LIVE else "Live API calls: off (cache replay only)")
    uvicorn.run(app, host=args.host, port=args.port, log_level="warning")


if __name__ == "__main__":
    main()
