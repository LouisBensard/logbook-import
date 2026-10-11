"""A Claude client that caches every call on disk.

The cache key is a hash of the request (and of the API mode: direct or batch),
so a re-run costs nothing. Each cache entry keeps the real token counts and
the real latency, so cost and time metrics stay true on re-runs.
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import time
from pathlib import Path
from typing import Any

from pydantic import BaseModel

from logbook.costs import ROOT, Usage, check_budget, cost_usd, log_spend

log = logging.getLogger(__name__)

CACHE_DIR = ROOT / "runs" / "cache"
BATCH_POLL_S = 10.0


class LLMResponse(BaseModel):
    content: list[dict[str, Any]]
    stop_reason: str | None
    model: str
    usage: Usage
    latency_s: float
    cached: bool
    batch: bool
    cost_usd: float

    def text(self) -> str:
        return "".join(b.get("text", "") for b in self.content if b.get("type") == "text")

    def tool_uses(self) -> list[dict[str, Any]]:
        return [b for b in self.content if b.get("type") == "tool_use"]


class NoNetwork(RuntimeError):
    """A call missed the cache and network calls are turned off."""


def request_key(params: dict[str, Any], batch: bool) -> str:
    blob = json.dumps({"batch": batch, **params}, sort_keys=True, default=str)
    return hashlib.sha256(blob.encode()).hexdigest()


def usage_from(u: Any) -> Usage:
    get = (lambda k: u.get(k)) if isinstance(u, dict) else (lambda k: getattr(u, k, None))
    return Usage(
        input_tokens=get("input_tokens") or 0,
        output_tokens=get("output_tokens") or 0,
        cache_creation_input_tokens=get("cache_creation_input_tokens") or 0,
        cache_read_input_tokens=get("cache_read_input_tokens") or 0,
    )


class CachedClient:
    def __init__(self, cache_dir: Path = CACHE_DIR, allow_network: bool = True) -> None:
        self.cache_dir = Path(cache_dir)
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        self.allow_network = allow_network
        self._client: Any = None

    # -- plumbing

    def client(self) -> Any:
        if self._client is None:
            import anthropic
            from dotenv import load_dotenv

            load_dotenv(ROOT / ".env")
            if not os.environ.get("ANTHROPIC_API_KEY"):
                raise NoNetwork("ANTHROPIC_API_KEY is not set; put it in .env")
            self._client = anthropic.Anthropic(max_retries=4)
        return self._client

    def _path(self, key: str) -> Path:
        return self.cache_dir / f"{key}.json"

    def _load(self, key: str) -> dict[str, Any] | None:
        p = self._path(key)
        return json.loads(p.read_text()) if p.exists() else None

    def _store(self, key: str, message: Any, latency: float, batch: bool) -> dict[str, Any]:
        msg = message.model_dump(mode="json", exclude_none=True) if hasattr(message, "model_dump") else message
        entry = {"message": msg, "latency_s": round(latency, 3), "batch": batch}
        self._path(key).write_text(json.dumps(entry))
        return entry

    def _response(self, entry: dict[str, Any], cached: bool) -> LLMResponse:
        msg = entry["message"]
        usage = usage_from(msg.get("usage", {}))
        return LLMResponse(
            content=msg.get("content", []),
            stop_reason=msg.get("stop_reason"),
            model=msg.get("model", ""),
            usage=usage,
            latency_s=entry["latency_s"],
            cached=cached,
            batch=entry["batch"],
            cost_usd=cost_usd(self._price_model(msg.get("model", "")), usage, entry["batch"]),
        )

    @staticmethod
    def _price_model(model: str) -> str:
        for name in ("claude-haiku-5-5", "claude-sonnet-5-5"):
            if model.startswith(name):
                return name
        return model

    # -- public

    def is_cached(self, params: dict[str, Any], batch: bool = False) -> bool:
        return self._path(request_key(params, batch)).exists()

    def create(self, params: dict[str, Any], *, purpose: str, file: str, batch: bool = False) -> LLMResponse:
        key = request_key(params, batch)
        entry = self._load(key)
        if entry is not None:
            return self._response(entry, cached=True)
        if not self.allow_network:
            raise NoNetwork(f"cache miss for {purpose} on {file}")
        check_budget()
        if batch:
            self.prefetch_batch([(params, purpose, file)])
            entry = self._load(key)
            assert entry is not None
            return self._response(entry, cached=False)
        t0 = time.monotonic()
        message = self.client().messages.create(**params)
        entry = self._store(key, message, time.monotonic() - t0, batch=False)
        resp = self._response(entry, cached=False)
        log_spend(params["model"], resp.usage, False, purpose, file, resp.cost_usd)
        log.info("api call %s %s: in=%d out=%d $%.4f %.1fs", purpose, file, resp.usage.input_tokens,
                 resp.usage.output_tokens, resp.cost_usd, resp.latency_s)
        return resp

    def prefetch_batch(self, items: list[tuple[dict[str, Any], str, str]]) -> None:
        """Send every uncached request in one Message Batch and cache the results."""
        from anthropic.types.message_create_params import MessageCreateParamsNonStreaming
        from anthropic.types.messages.batch_create_params import Request

        todo: dict[str, tuple[dict[str, Any], str, str]] = {}
        for params, purpose, file in items:
            key = request_key(params, True)
            if not self._path(key).exists():
                todo[key[:64]] = (params, purpose, file)
        if not todo:
            return
        if not self.allow_network:
            raise NoNetwork(f"{len(todo)} batch requests are not cached")
        check_budget()
        client = self.client()
        t0 = time.monotonic()
        batch = client.messages.batches.create(
            requests=[Request(custom_id=cid, params=MessageCreateParamsNonStreaming(**p)) for cid, (p, _, _) in todo.items()]
        )
        log.info("batch %s: %d requests submitted", batch.id, len(todo))
        while True:
            batch = client.messages.batches.retrieve(batch.id)
            if batch.processing_status == "ended":
                break
            time.sleep(BATCH_POLL_S)
        latency = time.monotonic() - t0
        log.info("batch %s ended after %.0fs: %s", batch.id, latency, batch.request_counts)
        for result in client.messages.batches.results(batch.id):
            cid = result.custom_id
            params, purpose, file = todo[cid]
            if result.result.type != "succeeded":
                log.warning("batch request %s for %s: %s", cid, file, result.result.type)
                continue
            key = request_key(params, True)
            entry = self._store(key, result.result.message, latency, batch=True)
            resp = self._response(entry, cached=False)
            log_spend(params["model"], resp.usage, True, purpose, file, resp.cost_usd)
