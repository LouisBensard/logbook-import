"""The static copy for hosting with no server: API answers as files, runs recorded for replay."""

from __future__ import annotations

import json
from pathlib import Path

from logbook.static_site import build


def test_static_build_writes_answers_and_replays(tmp_path: Path) -> None:
    out = tmp_path / "site"
    counts = build(out, configs=["baseline"], splits=("dev",))
    assert '<meta name="logbook-mode" content="static">' in (out / "index.html").read_text()
    overview = json.loads((out / "api" / "overview.json").read_text())
    assert overview["static"] is True and overview["live_allowed"] is False
    assert (out / "api" / "file" / "dev" / "dev_02.csv.json").exists()
    events = json.loads((out / "api" / "replay" / "baseline" / "dev" / "all.json").read_text())
    assert events[0]["kind"] == "run_start" and events[-1]["kind"] == "run_done"
    assert sum(e["kind"] == "scored" for e in events) == 25
    assert counts["runs"] == 26 and counts["errors"] == 0
