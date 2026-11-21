"""The web app's API: overview, file detail, evals, and a run replayed from the cache."""

from __future__ import annotations

import json
import time

import pytest
from fastapi.testclient import TestClient

from logbook.evals import RUNS_DIR
from logbook.llm import CACHE_DIR
from logbook.server import RUNS, app

client = TestClient(app)
needs_runs = pytest.mark.skipif(not (RUNS_DIR / "test_best" / "metrics.json").exists(), reason="needs the stored eval runs in runs/")
needs_cache = pytest.mark.skipif(not any(CACHE_DIR.glob("*.json")), reason="needs the model-call cache in runs/cache/")


def test_front_end_is_served() -> None:
    r = client.get("/")
    assert r.status_code == 200 and "Logbook Import" in r.text
    assert r.headers["cache-control"] == "no-cache"
    assert client.get("/js/app.js").status_code == 200


def test_overview_lists_files_and_configs() -> None:
    o = client.get("/api/overview").json()
    assert len(o["files"]["dev"]) == 25 and len(o["files"]["test"]) == 15
    assert {"baseline", "haiku", "sonnet"} <= {c["name"] for c in o["configs"]}


def test_file_detail_has_masked_sample() -> None:
    d = client.get("/api/file/dev/dev_02.csv").json()
    seg = next(s for s in d["segments"] if s["role"] == "flights")
    assert seg["profiles"] and seg["raw_sample"] and seg["masked_sample"]
    tails = {r["tail_number"] for r in d["truth_head"]}
    masked = json.dumps(seg["masked_sample"])
    assert not any(t in masked for t in tails)


def test_unknown_file_is_404() -> None:
    assert client.get("/api/file/dev/nope.csv").status_code == 404


@needs_runs
def test_evals_has_runs_manual_baseline_and_routing() -> None:
    ev = client.get("/api/evals").json()
    assert "test_best" in ev["runs"] and ev["manual"]["metrics"]
    c = ev["runs"]["test_best"]["confusion"]
    assert sum(c.values()) == 15


def test_run_rejects_bad_input() -> None:
    assert client.post("/api/runs", json={"split": "dev", "files": ["nope.csv"], "config": "haiku"}).status_code == 400
    assert client.post("/api/runs", json={"split": "dev", "files": ["dev_01.csv"], "config": "gpt"}).status_code == 400


def wait_for(run_id: str) -> list[dict]:
    for _ in range(600):
        if RUNS[run_id].done:
            return RUNS[run_id].events
        time.sleep(0.05)
    raise TimeoutError(run_id)


def test_rules_only_run_streams_every_stage() -> None:
    r = client.post("/api/runs", json={"split": "dev", "files": ["dev_02.csv"], "config": "baseline"})
    events = wait_for(r.json()["run_id"])
    kinds = [e["kind"] for e in events]
    for k in ("run_start", "file_start", "read", "fingerprint", "mapper", "validate", "route", "done", "scored", "run_done"):
        assert k in kinds, k
    scored = next(e for e in events if e["kind"] == "scored")
    assert scored["status"] == "auto" and scored["perfect"]
    assert events[-1]["spent_now_usd"] == 0


@needs_cache
def test_agent_run_replays_from_the_cache_for_free() -> None:
    r = client.post("/api/runs", json={"split": "dev", "files": ["dev_09.csv"], "config": "haiku_agent", "live": False})
    events = wait_for(r.json()["run_id"])
    assert any(e["kind"] == "agent_step" for e in events)
    assert all(e.get("cached", True) for e in events if e["kind"] in ("mapper", "agent_step"))
    done = events[-1]
    assert done["kind"] == "run_done" and done["errors"] == 0 and done["spent_now_usd"] == 0


def test_live_calls_are_locked_by_default() -> None:
    assert client.get("/api/overview").json()["live_allowed"] is False
    r = client.post("/api/runs", json={"split": "dev", "files": ["dev_02.csv"], "config": "sonnet", "live": True})
    assert r.status_code == 403 and "--allow-live" in r.json()["detail"]


def test_allow_live_flag_unlocks_live_requests(monkeypatch: pytest.MonkeyPatch) -> None:
    import logbook.server as server

    monkeypatch.setattr(server, "ALLOW_LIVE", True)
    assert client.get("/api/overview").json()["live_allowed"] is True
    # Rules only makes no model call, so this costs nothing even with live calls allowed.
    r = client.post("/api/runs", json={"split": "dev", "files": ["dev_02.csv"], "config": "baseline", "live": True})
    assert r.status_code == 200
    assert wait_for(r.json()["run_id"])[-1]["spent_now_usd"] == 0
