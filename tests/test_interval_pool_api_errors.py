"""Which API errors the interval pool falls back to its cache for, and which it passes on."""

from datetime import timedelta
from typing import Any
from unittest.mock import AsyncMock, MagicMock

import pytest

from custom_components.electricity_prices.api import ElectricityPricesHome
from custom_components.electricity_prices.api.exceptions import (
    ElectricityPricesApiClientAuthenticationError,
    ElectricityPricesApiClientPermissionError,
)
from custom_components.electricity_prices.coordinator.interval_pool.manager import ElectricityPricesIntervalPool
from homeassistant.util import dt as dt_util

HOME_ID = "test_home_id"
HOME = ElectricityPricesHome(id=HOME_ID, timezone="Europe/Berlin")


def _pool_covering_now(error: Exception) -> tuple[ElectricityPricesIntervalPool, Any, Any]:
    """Return a pool whose cache covers the current hour but not the next one, and whose source raises ``error``."""
    provider = MagicMock()
    provider.async_get_prices = AsyncMock(side_effect=error)
    pool = ElectricityPricesIntervalPool(home_id=HOME_ID, provider=provider)
    pool.set_home_source(lambda: HOME)
    start = dt_util.now().replace(minute=0, second=0, microsecond=0)
    cached = [
        {"startsAt": (start + timedelta(minutes=15 * step)).isoformat(), "total": 0.2, "energy": 0.1, "tax": 0.1}
        for step in range(4)
    ]
    pool._add_intervals(cached, start.isoformat())  # noqa: SLF001
    return pool, start, start + timedelta(hours=2)


@pytest.mark.unit
async def test_rejected_token_is_not_answered_from_the_cache() -> None:
    """A 401 reaches the coordinator for reauth even where the cache could serve the current interval."""
    error = ElectricityPricesApiClientAuthenticationError("Invalid access token")
    pool, start, end = _pool_covering_now(error)

    with pytest.raises(ElectricityPricesApiClientAuthenticationError) as raised:
        await pool.get_intervals(start, end, track_degraded=True)

    assert raised.value is error
    assert pool.last_fetch_degraded is False


@pytest.mark.unit
async def test_forbidden_request_is_answered_from_the_cache() -> None:
    """A 403 is a passing hiccup at the source: the cached intervals are served and the pool marks itself degraded."""
    pool, start, end = _pool_covering_now(ElectricityPricesApiClientPermissionError("Forbidden"))

    intervals, api_called = await pool.get_intervals(start, end, track_degraded=True)

    assert len(intervals) == 4
    assert api_called is False
    assert pool.last_fetch_degraded is True
