"""Fixtures of the synced logic tests, which upstream keeps in its shared conftest."""

from datetime import datetime, timedelta
import json
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

FIXTURES = Path(__file__).parent / "fixtures"


@pytest.fixture
def prices_2026_12_06() -> list[dict]:
    """The quarter-hour prices of 2026-12-06 in Germany: a flat day with one evening peak around 17:00-20:30."""
    start = datetime(2026, 12, 6, tzinfo=ZoneInfo("Europe/Berlin"))
    prices = json.loads((FIXTURES / "prices_2026_12_06.json").read_text(encoding="utf-8"))
    return [
        {"startsAt": start + timedelta(minutes=15 * i), "total": price / 100, "level": "NORMAL"}
        for i, price in enumerate(prices)
    ]
