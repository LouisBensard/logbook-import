from __future__ import annotations

import json
from pathlib import Path

import pytest

from logbook.generate import DATA_DIR, generate


@pytest.fixture(scope="session")
def dev_metas() -> list[dict]:
    """The generated dev files. Generated once if missing (the generator is seeded)."""
    if not (DATA_DIR / "dev").exists() or not list((DATA_DIR / "dev").glob("*.meta.json")):
        generate()
    metas = []
    for p in sorted((DATA_DIR / "dev").glob("*.meta.json")):
        m = json.loads(p.read_text())
        m["path"] = str(DATA_DIR / "dev" / m["file"])
        metas.append(m)
    return metas


def first_with(metas: list[dict], trap: str, **kw: str) -> dict:
    for m in metas:
        if trap in m["traps"] and all(m["trap_details"].get(k) == v for k, v in kw.items()):
            return m
    raise LookupError(f"no dev file with trap {trap} {kw}")


@pytest.fixture
def tmp_csv(tmp_path: Path):
    def make(text: str, name: str = "f.csv", encoding: str = "utf-8") -> Path:
        p = tmp_path / name
        p.write_bytes(text.encode(encoding))
        return p

    return make
