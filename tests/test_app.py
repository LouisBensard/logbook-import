"""The Streamlit app: all three screens render with no exception."""

from __future__ import annotations

from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

from logbook.evals import RUNS_DIR

APP = str(Path(__file__).resolve().parents[1] / "app" / "streamlit_app.py")


@pytest.mark.skipif(not list(RUNS_DIR.glob("*/metrics.json")), reason="needs at least one eval run in runs/")
@pytest.mark.parametrize("screen", ["Review queue", "Dashboard", "File inspector"])
def test_screen_renders(screen: str) -> None:
    at = AppTest.from_file(APP, default_timeout=60)
    at.run()
    at.sidebar.radio[0].set_value(screen).run()
    assert not at.exception, at.exception
    assert any(screen in h.value for h in at.header)
