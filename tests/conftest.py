import datetime as dt
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))
import data  # noqa: E402


@pytest.fixture(autouse=True)
def collector_is_fresh(monkeypatch):
    """No test reaches Hugging Face for the collector's freshness; tests of that check pass their own commits."""
    now = dt.datetime.now(dt.timezone.utc).isoformat()
    monkeypatch.setattr(data, "fetch_commits", lambda: [{"title": "Update listing today: 0 new rows", "date": now}])
