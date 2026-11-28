"""Build a static copy of the web app, for hosting with no server (GitHub Pages).

Run: uv run python -m logbook.static_site --out dist

Every API answer becomes a JSON file under api/. Every run the Pipeline tab can start is
recorded once here, from the model-call cache with no network, and replayed in the browser:
one file at a time, and all files of a split in eval order ("first N" is the start of "all").
"""

from __future__ import annotations

import argparse
import json
import logging
import shutil
import tempfile
from pathlib import Path
from typing import Any

import logbook.server as server
from logbook.evals import list_files

log = logging.getLogger(__name__)

# The configurations the Pipeline tab offers.
UI_CONFIGS = ["baseline", "haiku", "sonnet", "haiku_agent", "sonnet_agent", "sonnet_agent_batch"]


def write_json(path: Path, data: Any) -> int:
    path.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(data, default=str, separators=(",", ":"))
    path.write_text(text)
    return len(text)


def record_run(split: str, files: list[str], config: str) -> list[dict[str, Any]]:
    """Run the files through the pipeline exactly as the server does, with live calls off."""
    req = server.RunRequest(split=split, files=files, config=config, live=False)
    if not server.RUN_GATE.acquire(blocking=False):
        raise RuntimeError("another run holds the run gate")
    run = server.Run(req)
    server.execute(run)  # releases the gate
    return run.events


def build(out: Path, configs: list[str] = UI_CONFIGS, splits: tuple[str, ...] = ("dev", "test")) -> dict[str, int]:
    if out.exists():
        shutil.rmtree(out)
    shutil.copytree(server.WEB_DIR, out)
    index = out / "index.html"
    html = index.read_text()
    marker = '<meta name="logbook-mode" content="server">'
    if marker not in html:
        raise ValueError("index.html lost its logbook-mode meta tag")
    index.write_text(html.replace(marker, '<meta name="logbook-mode" content="static">'))

    api = out / "api"
    overview = server.overview() | {"live_allowed": False, "static": True}
    write_json(api / "overview.json", overview)
    write_json(api / "evals.json", server.evals())
    for config in configs:
        write_json(api / "cache" / f"{config}.json", server.cache_status(config))
    for split in splits:
        for m in list_files(split):
            write_json(api / "file" / split / f"{m['file']}.json", server.file_detail(split, m["file"]))

    counts = {"runs": 0, "events": 0, "errors": 0}
    with tempfile.TemporaryDirectory() as tmp:
        server.APP_RUNS = Path(tmp)  # run folders (mappings, queue, traces) are thrown away
        for config in configs:
            for split in splits:
                names = [m["file"] for m in list_files(split)]
                plans = [("all", names)] + [(f"one/{n}", [n]) for n in names]
                for key, files in plans:
                    events = record_run(split, files, config)
                    write_json(api / "replay" / config / split / f"{key}.json", events)
                    counts["runs"] += 1
                    counts["events"] += len(events)
                    counts["errors"] += sum(1 for e in events if e["kind"] == "error")
                log.info("recorded %s on %s: %d files", config, split, len(names))
    size = sum(p.stat().st_size for p in out.rglob("*") if p.is_file())
    counts["bytes"] = size
    log.info("static site in %s: %d runs, %d events, %d errors (files not in the cache), %.1f MB",
             out, counts["runs"], counts["events"], counts["errors"], size / 1e6)
    return counts


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    logging.getLogger().setLevel(logging.WARNING)  # the pipeline logs every file; keep only this module's lines
    log.setLevel(logging.INFO)
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", type=Path, default=Path("dist"))
    args = ap.parse_args()
    build(args.out)


if __name__ == "__main__":
    main()
