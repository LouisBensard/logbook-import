"""Token and dollar accounting.

Model cost per import comes from the real token counts times this price table.
Every fresh (not cached) API call is logged to runs/costs.jsonl, so the total
real spend is always known.
"""

from __future__ import annotations

import datetime as dt
import json
import logging
from pathlib import Path

from pydantic import BaseModel

log = logging.getLogger(__name__)

ROOT = Path(__file__).resolve().parents[2]
COST_LOG = ROOT / "runs" / "costs.jsonl"
BUDGET_USD = 5.00
BUDGET_STOP_USD = 4.50  # stop making new calls before the hard limit

# Dollars per million tokens: (input, output).
PRICES: dict[str, tuple[float, float]] = {
    "claude-haiku-5-5": (0.10, 0.50),
    "claude-sonnet-5-5": (2.00, 10.00),
}
BATCH_DISCOUNT = 0.5
CACHE_WRITE_MULT = 1.25  # prompt-cache writes cost 1.25x input
CACHE_READ_MULT = 0.10  # prompt-cache reads cost 0.1x input


class Usage(BaseModel):
    input_tokens: int = 0
    output_tokens: int = 0
    cache_creation_input_tokens: int = 0
    cache_read_input_tokens: int = 0

    def __add__(self, other: "Usage") -> "Usage":
        return Usage(
            input_tokens=self.input_tokens + other.input_tokens,
            output_tokens=self.output_tokens + other.output_tokens,
            cache_creation_input_tokens=self.cache_creation_input_tokens + other.cache_creation_input_tokens,
            cache_read_input_tokens=self.cache_read_input_tokens + other.cache_read_input_tokens,
        )


class BudgetExceeded(RuntimeError):
    pass


def cost_usd(model: str, usage: Usage, batch: bool = False) -> float:
    if model not in PRICES:
        raise KeyError(f"no price for model {model!r}")
    p_in, p_out = PRICES[model]
    dollars = (
        usage.input_tokens * p_in
        + usage.cache_creation_input_tokens * p_in * CACHE_WRITE_MULT
        + usage.cache_read_input_tokens * p_in * CACHE_READ_MULT
        + usage.output_tokens * p_out
    ) / 1_000_000
    return dollars * (BATCH_DISCOUNT if batch else 1.0)


def log_spend(model: str, usage: Usage, batch: bool, purpose: str, file: str, cost: float, path: Path = COST_LOG) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    entry = {
        "ts": dt.datetime.now(dt.UTC).isoformat(timespec="seconds"),
        "model": model,
        "batch": batch,
        "purpose": purpose,
        "file": file,
        "usage": usage.model_dump(),
        "cost_usd": round(cost, 6),
    }
    with path.open("a") as fh:
        fh.write(json.dumps(entry) + "\n")


def total_spend(path: Path = COST_LOG) -> float:
    if not path.exists():
        return 0.0
    return sum(json.loads(line)["cost_usd"] for line in path.read_text().splitlines() if line.strip())


def spend_by(key: str, path: Path = COST_LOG) -> dict[str, float]:
    out: dict[str, float] = {}
    if not path.exists():
        return out
    for line in path.read_text().splitlines():
        if line.strip():
            e = json.loads(line)
            k = str(e.get(key))
            out[k] = out.get(k, 0.0) + e["cost_usd"]
    return out


def check_budget(path: Path = COST_LOG) -> None:
    spent = total_spend(path)
    if spent >= BUDGET_STOP_USD:
        raise BudgetExceeded(f"spent ${spent:.2f}; the stop line is ${BUDGET_STOP_USD:.2f}")
