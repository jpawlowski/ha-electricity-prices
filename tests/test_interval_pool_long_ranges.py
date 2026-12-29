"""A range longer than the cache is returned whole: what was fetched does not have to fit."""

from datetime import date, datetime, timedelta
from typing import Any
from unittest.mock import Mock
from zoneinfo import ZoneInfo

import pytest
from pytest_homeassistant.test_util.aiohttp import AiohttpClientMocker

from custom_components.electricity_prices.api import ElectricityPricesHome, ElectricityPricesInterval
from custom_components.electricity_prices.const import CONF_HOURLY_BILLING, CONF_OPTIONS, DOMAIN
from custom_components.electricity_prices.coordinator.interval_pool import ElectricityPricesIntervalPool
from custom_components.electricity_prices.coordinator.interval_pool.garbage_collector import MAX_CACHE_SIZE
from homeassistant.config_entries import SOURCE_USER
from homeassistant.core import HomeAssistant
from tests.test_energy_charts import ENERGY_CHARTS, energy_charts_answer

pytestmark = pytest.mark.freeze_time("2026-12-29T11:05:00+00:00")

BERLIN = ZoneInfo("Europe/Berlin")
UTC = ZoneInfo("UTC")
TODAY = datetime(2026, 12, 29, tzinfo=BERLIN)
HOME = ElectricityPricesHome(id="DE-LU", timezone="Europe/Berlin", currency="EUR")


def _prices(start: datetime, end: datetime) -> list[ElectricityPricesInterval]:
    """Return what the exchange has for a range: hours before October 2025, quarter hours since."""
    result = []
    moment = start.astimezone(UTC)
    while moment < end:
        hourly = moment.astimezone(BERLIN).date() < date(2025, 10, 1)
        length = timedelta(minutes=60 if hourly else 15)
        result.append(ElectricityPricesInterval(start=moment, end=moment + length, total=0.1))
        moment += length
    return result


class _Source:
    def __init__(self) -> None:
        self.requests = 0

    async def async_get_prices(
        self, home: ElectricityPricesHome, start: datetime, end: datetime
    ) -> list[ElectricityPricesInterval]:
        self.requests += 1
        return _prices(start, end)


async def _pool_with_the_days_of_the_sensors() -> tuple[ElectricityPricesIntervalPool, _Source]:
    source = _Source()
    pool = ElectricityPricesIntervalPool(home_id=HOME.id, provider=source)  # type: ignore[arg-type]
    pool.set_home_source(lambda: HOME)
    await pool.get_sensor_data()
    return pool, source


def _moments(intervals: list[dict[str, Any]]) -> list[datetime]:
    return [datetime.fromisoformat(each["startsAt"]).astimezone(UTC) for each in intervals]


@pytest.mark.parametrize(
    ("days", "until"),
    [
        pytest.param(60, 1, id="60-days"),
        # Across the change to quarter hours and four changes of the clocks, with today in the cache
        pytest.param(480, 1, id="480-days"),
        pytest.param(120, -30, id="past-only"),
    ],
)
async def test_a_long_range_is_returned_whole(days: int, until: int) -> None:
    pool, source = await _pool_with_the_days_of_the_sensors()
    start, end = TODAY - timedelta(days=days), TODAY + timedelta(days=until)
    expected = [price.start for price in _prices(start, end)]

    for _ in range(2):
        intervals, fetched = await pool.get_intervals(start, end, track_degraded=False)

        assert fetched
        assert _moments(intervals) == expected
        assert pool._index.count() <= MAX_CACHE_SIZE  # noqa: SLF001 - The cache does not grow with it
    assert source.requests > 2


async def test_a_view_gets_a_long_range_whole() -> None:
    """Its cache protects the days of its own clock, not those around now."""
    pool, _ = await _pool_with_the_days_of_the_sensors()
    pool.set_time_service(Mock(now=lambda: TODAY - timedelta(days=300)))
    start, end = TODAY - timedelta(days=360), TODAY - timedelta(days=240)

    intervals, _ = await pool.get_intervals(start, end, track_degraded=False)

    assert _moments(intervals) == [price.start for price in _prices(start, end)]


@pytest.mark.parametrize("hourly_billing", [False, True])
async def test_get_price_returns_sixty_days(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, hourly_billing: bool
) -> None:
    first = TODAY - timedelta(days=70)
    aioclient_mock.get(ENERGY_CHARTS, json=energy_charts_answer(first, [100.0] * (72 * 96)))
    hass.config.country = "DE"
    flow = hass.config_entries.flow
    result = await flow.async_init(DOMAIN, context={"source": SOURCE_USER})
    result = await flow.async_configure(result["flow_id"], {"next_step_id": "exchange"})
    result = await flow.async_configure(result["flow_id"], {"homes": ["DE-LU"]})
    result = await flow.async_configure(result["flow_id"], {"service_1": "energy_charts"})
    await hass.async_block_till_done()
    entry = result["result"]
    [home] = entry.subentries.values()
    options = {**home.data[CONF_OPTIONS], CONF_HOURLY_BILLING: hourly_billing}
    hass.config_entries.async_update_subentry(entry, home, data={**home.data, CONF_OPTIONS: options})
    await hass.async_block_till_done()

    answer = await hass.services.async_call(
        DOMAIN,
        "get_price",
        {"start_time": TODAY - timedelta(days=60), "end_time": TODAY},
        blocking=True,
        return_response=True,
    )

    assert answer is not None
    assert answer["interval_count"] == 60 * 96
    await hass.config_entries.async_unload(entry.entry_id)
