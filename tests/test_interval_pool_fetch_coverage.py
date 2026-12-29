"""A missing range is only skipped when earlier answers really filled it."""

from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import pytest

from custom_components.electricity_prices.api import ElectricityPricesHome, ElectricityPricesInterval
from custom_components.electricity_prices.coordinator.interval_pool import ElectricityPricesIntervalPool
from custom_components.electricity_prices.coordinator.interval_pool.conversion import to_pool_intervals

pytestmark = pytest.mark.freeze_time("2026-12-29T11:05:00+00:00")

BERLIN = ZoneInfo("Europe/Berlin")
UTC = ZoneInfo("UTC")
QUARTER = timedelta(minutes=15)
HOME = ElectricityPricesHome(id="DE-LU", timezone="Europe/Berlin", currency="EUR")


def _prices(start: datetime, end: datetime) -> list[ElectricityPricesInterval]:
    """Return a price for every quarter hour of a range."""
    result = []
    moment = start.astimezone(UTC)
    while moment < end:
        result.append(ElectricityPricesInterval(start=moment, end=moment + QUARTER, total=0.1))
        moment += QUARTER
    return result


class _Source:
    """Answer a request with its range, and with more around it where asked to."""

    def __init__(self, extra: timedelta = timedelta()) -> None:
        self.requests: list[tuple[datetime, datetime]] = []
        self.extra = extra

    async def async_get_prices(
        self, home: ElectricityPricesHome, start: datetime, end: datetime
    ) -> list[ElectricityPricesInterval]:
        self.requests.append((start, end))
        return _prices(start - self.extra, end + self.extra)


def _pool(source: _Source) -> ElectricityPricesIntervalPool:
    pool = ElectricityPricesIntervalPool(home_id=HOME.id, provider=source)  # type: ignore[arg-type]
    pool.set_home_source(lambda: HOME)
    return pool


async def _assert_complete(pool: ElectricityPricesIntervalPool, start: datetime, end: datetime) -> None:
    intervals, _ = await pool.get_intervals(start, end, track_degraded=False)
    assert [datetime.fromisoformat(each["startsAt"]).astimezone(UTC) for each in intervals] == [
        price.start for price in _prices(start, end)
    ]


def _cache(pool: ElectricityPricesIntervalPool, moment: datetime) -> None:
    """Put an hour of prices into the pool, as an earlier request left it."""
    pool._add_intervals(  # noqa: SLF001
        to_pool_intervals(_prices(moment, moment + timedelta(hours=1)), HOME.timezone), moment.isoformat()
    )


async def test_a_range_across_the_change_to_quarter_hours_is_complete() -> None:
    """The second part starts at a time in UTC, which as text looks like a time the first answer had."""
    pool = _pool(_Source())
    _cache(pool, datetime(2025, 10, 5, 10, tzinfo=BERLIN))

    await _assert_complete(pool, datetime(2025, 9, 28, tzinfo=BERLIN), datetime(2025, 10, 8, tzinfo=BERLIN))


async def test_an_answer_that_reaches_into_the_next_gap_does_not_stand_for_it() -> None:
    """A source sends more than asked, which covers only the start of the second gap."""
    source = _Source(extra=timedelta(hours=12))
    pool = _pool(source)
    _cache(pool, datetime(2026, 12, 20, 10, tzinfo=BERLIN))

    await _assert_complete(pool, datetime(2026, 12, 18, tzinfo=BERLIN), datetime(2026, 12, 24, tzinfo=BERLIN))
    assert len(source.requests) == 2


async def test_a_gap_that_an_earlier_answer_filled_is_not_asked_for_again() -> None:
    source = _Source(extra=timedelta(days=2))
    pool = _pool(source)
    _cache(pool, datetime(2026, 12, 20, 10, tzinfo=BERLIN))

    await _assert_complete(pool, datetime(2026, 12, 19, tzinfo=BERLIN), datetime(2026, 12, 22, tzinfo=BERLIN))
    assert len(source.requests) == 1
