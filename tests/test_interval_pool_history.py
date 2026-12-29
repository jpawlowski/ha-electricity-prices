"""The days before the sensor window are worth a try, never the prices the sensors show."""

from datetime import datetime, timedelta
from unittest.mock import AsyncMock, Mock
from zoneinfo import ZoneInfo

import pytest

from custom_components.electricity_prices.api import (
    ElectricityPricesAccount,
    ElectricityPricesApiClientUnreachableError,
    ElectricityPricesHome,
    ElectricityPricesInterval,
)
from custom_components.electricity_prices.coordinator.interval_pool import ElectricityPricesIntervalPool
from custom_components.electricity_prices.coordinator.price_data_manager import ElectricityPricesPriceDataManager
from custom_components.electricity_prices.coordinator.time_service import ElectricityPricesTimeService
from homeassistant.util import dt as dt_util

QUARTER = timedelta(minutes=15)
HOME = ElectricityPricesHome(id="home1", timezone="UTC", currency="EUR")

pytestmark = [pytest.mark.unit, pytest.mark.freeze_time("2026-12-29T11:05:00+00:00")]


class _Source:
    """Has prices from a day on, and may fail for the days before."""

    def __init__(self, first: datetime, *, fails: bool = False) -> None:
        self.first = first
        self.fails = fails
        self.ranges: list[tuple[datetime, datetime]] = []

    async def async_get_prices(
        self, _home: ElectricityPricesHome, start: datetime, end: datetime
    ) -> list[ElectricityPricesInterval]:
        self.ranges.append((start, end))
        if self.fails and start < self.first:
            msg = "no history today"
            raise ElectricityPricesApiClientUnreachableError(msg)
        count = max(0, int((end - max(start, self.first)) / QUARTER))
        moments = [max(start, self.first) + QUARTER * step for step in range(count)]
        return [ElectricityPricesInterval(start=moment, end=moment + QUARTER, total=0.2) for moment in moments]


def _pool(source: _Source, *, wanted: bool = True) -> ElectricityPricesIntervalPool:
    pool = ElectricityPricesIntervalPool(
        home_id="home1",
        provider=source,  # type: ignore[arg-type]  # Only its prices are asked for.
        history_days=4,
        wants_history=lambda: wanted,
    )
    manager = ElectricityPricesPriceDataManager(
        provider_name="Tibber",
        provider=Mock(),
        store=Mock(async_save=AsyncMock()),
        log=Mock(),
        user_update_interval=timedelta(days=1),
        time=Mock(),
        home_id="home1",
        interval_pool=pool,
    )
    manager._account = ElectricityPricesAccount(id="1", name="1", homes=(HOME,))  # noqa: SLF001 - There is no setter.
    return pool


def _window_start() -> datetime:
    return dt_util.now().replace(hour=0, minute=0) - timedelta(days=2)


async def test_failing_history_leaves_the_sensors_alone() -> None:
    """The prices arrive, the pool is not degraded, and the source gets an hour of peace."""
    source = _Source(_window_start(), fails=True)
    pool = _pool(source)

    for _ in range(3):
        intervals, _ = await pool.get_sensor_data(include_tomorrow=False)

    assert len(intervals) == 3 * 96
    assert not pool.last_fetch_degraded
    assert len(source.ranges) == 2, "one for the sensors, one try for the history"


async def test_history_is_fetched_once() -> None:
    """Complete history needs no further request."""
    source = _Source(_window_start() - timedelta(days=10))
    pool = _pool(source)

    for _ in range(3):
        await pool.get_sensor_data(include_tomorrow=False)

    assert len(source.ranges) == 2
    assert len(pool.get_cached_history(_window_start())) == 4 * 96


async def test_history_nobody_needs_is_not_fetched() -> None:
    """A Tibber home without components has the levels of Tibber."""
    source = _Source(_window_start())
    await _pool(source, wanted=False).get_sensor_data(include_tomorrow=False)
    assert len(source.ranges) == 1


@pytest.mark.parametrize(("view_starts", "hours"), [("2026-12-29", 23), ("2026-12-01", 24)])
async def test_the_last_hour_in_portugal_is_fetched_once_it_is_published(
    monkeypatch: pytest.MonkeyPatch, view_starts: str, hours: int
) -> None:
    """It comes with the next auction, which is over long ago in a time-travel view."""
    lisbon = ZoneInfo("Europe/Lisbon")
    now = datetime.fromisoformat(view_starts).replace(hour=14, tzinfo=lisbon)
    source = _Source(now - timedelta(days=10))
    pool = _pool(source, wanted=False)
    home = ElectricityPricesHome(id="home1", timezone="Europe/Lisbon", currency="EUR")
    monkeypatch.setattr(pool, "_home", lambda: home)
    pool.set_time_service(ElectricityPricesTimeService(now, home_timezone=lisbon))

    await pool.get_sensor_data()

    tomorrow = now.replace(hour=0) + timedelta(days=1)
    assert source.ranges[-1][1] == tomorrow + timedelta(hours=hours)
