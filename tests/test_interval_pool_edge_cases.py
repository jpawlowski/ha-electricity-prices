"""Ranges that end within a quarter hour, the size of the cache, the night the clocks go back and changed prices."""

from datetime import datetime, timedelta
from typing import Any
from unittest.mock import AsyncMock, Mock
from zoneinfo import ZoneInfo

import pytest

from custom_components.electricity_prices.api import ElectricityPricesHome, ElectricityPricesInterval
from custom_components.electricity_prices.api.tibber.client import ElectricityPricesTibberClient
from custom_components.electricity_prices.coordinator.interval_pool import ElectricityPricesIntervalPool
from custom_components.electricity_prices.coordinator.interval_pool.conversion import to_pool_intervals
from custom_components.electricity_prices.coordinator.interval_pool.garbage_collector import MAX_CACHE_SIZE

pytestmark = pytest.mark.freeze_time("2026-12-29T11:05:00+00:00")

BERLIN = ZoneInfo("Europe/Berlin")
UTC = ZoneInfo("UTC")
QUARTER = timedelta(minutes=15)
TODAY = datetime(2026, 12, 29, tzinfo=BERLIN)
HOME = ElectricityPricesHome(id="DE-LU", timezone="Europe/Berlin", currency="EUR")


def _prices(start: datetime, end: datetime, total: float = 0.1) -> list[ElectricityPricesInterval]:
    """Return a price for every quarter hour that starts in a range."""
    moment = datetime.fromtimestamp(-(-start.timestamp() // 900) * 900, UTC)
    result = []
    while moment < end:
        result.append(ElectricityPricesInterval(start=moment, end=moment + QUARTER, total=total))
        moment += QUARTER
    return result


class _Source:
    def __init__(self) -> None:
        self.total = 0.1
        self.extra = timedelta()
        self.whole_days = False

    async def async_get_prices(
        self, home: ElectricityPricesHome, start: datetime, end: datetime
    ) -> list[ElectricityPricesInterval]:
        if self.whole_days:
            start = start.astimezone(BERLIN).replace(hour=0, minute=0, second=0, microsecond=0)
            last = (end - timedelta(microseconds=1)).astimezone(BERLIN)
            end = datetime(last.year, last.month, last.day, tzinfo=BERLIN) + timedelta(days=1)
        return _prices(start - self.extra, end + self.extra, self.total)


def _pool(source: _Source) -> ElectricityPricesIntervalPool:
    pool = ElectricityPricesIntervalPool(home_id=HOME.id, provider=source)  # type: ignore[arg-type] - a stand-in with the one method the pool calls
    pool.set_home_source(lambda: HOME)
    return pool


def _cache(pool: ElectricityPricesIntervalPool, start: datetime, end: datetime) -> None:
    pool._add_intervals(to_pool_intervals(_prices(start, end), HOME.timezone), start.isoformat())  # noqa: SLF001 - fills the cache without a source


def _moments(intervals: list[dict[str, Any]]) -> list[datetime]:
    return [datetime.fromisoformat(each["startsAt"]).astimezone(UTC) for each in intervals]


@pytest.mark.parametrize("minutes", [1, 2, 14, 15, 16])
async def test_a_range_that_ends_within_a_quarter_hour_has_it(minutes: int) -> None:
    pool = _pool(_Source())
    last = TODAY.replace(hour=8, minute=15)
    _cache(pool, TODAY, last)

    intervals, _ = await pool.get_intervals(TODAY, last + timedelta(minutes=minutes), track_degraded=False)

    assert _moments(intervals) == [price.start for price in _prices(TODAY, last + timedelta(minutes=minutes))]


@pytest.mark.parametrize("minutes", [1, 14, 15, 16])
async def test_a_range_that_starts_within_a_quarter_hour_has_every_later_one(minutes: int) -> None:
    pool = _pool(_Source())
    first = TODAY.replace(hour=8)
    _cache(pool, first, TODAY.replace(hour=12))
    start = first - timedelta(minutes=minutes)

    intervals, _ = await pool.get_intervals(start, TODAY.replace(hour=12), track_degraded=False)

    assert _moments(intervals) == [price.start for price in _prices(start, TODAY.replace(hour=12))]


@pytest.mark.parametrize(
    ("start", "end", "count"),
    [
        pytest.param((2026, 12, 1, 8, 15), (2026, 12, 1, 8, 17), 1, id="within-a-quarter-hour"),
        pytest.param((2025, 9, 1, 0, 0), (2025, 9, 1, 2, 30), 3, id="within-an-hour"),
        # A day of hours and a day of quarter hours
        pytest.param((2025, 9, 30, 0, 0), (2025, 10, 2, 0, 0), 24 + 96, id="across-the-change"),
    ],
)
async def test_tibber_is_asked_for_every_interval_that_starts_in_a_range(
    start: tuple[int, ...], end: tuple[int, ...], count: int
) -> None:
    client = ElectricityPricesTibberClient(access_token="x", session=Mock(), user_agent="x")
    client._fetch_price_info_with_paging = AsyncMock()  # noqa: SLF001 - stands in for the pages of the request

    await client.async_get_price_info_range("home", datetime(*start, tzinfo=BERLIN), datetime(*end, tzinfo=BERLIN))

    assert client._fetch_price_info_with_paging.await_args.kwargs["interval_count"] == count  # noqa: SLF001 - what was asked for is the point


async def test_the_cache_does_not_grow_with_a_long_range_around_the_protected_days() -> None:
    pool = _pool(_Source())

    for _ in range(2):
        await pool.get_intervals(TODAY - timedelta(days=30), TODAY + timedelta(days=1), track_degraded=False)

        assert pool._index.count() <= MAX_CACHE_SIZE  # noqa: SLF001 - the size of the cache is the point
        assert pool._cache.count_total_intervals() <= MAX_CACHE_SIZE  # noqa: SLF001 - what it holds is the point


async def test_history_fetched_again_with_the_protected_days_can_still_leave_the_cache() -> None:
    """What an answer brings again moves to a new group, which must not tie history to the protected days."""
    source = _Source()
    pool = _pool(source)
    _cache(pool, TODAY - timedelta(days=9), TODAY + timedelta(days=1))
    source.extra = timedelta(days=9)

    await pool.get_intervals(TODAY + timedelta(days=1), TODAY + timedelta(days=2), track_degraded=False)
    await pool.get_intervals(TODAY - timedelta(days=40), TODAY - timedelta(days=30), track_degraded=False)

    assert pool._cache.count_total_intervals() <= MAX_CACHE_SIZE  # noqa: SLF001 - what it holds is the point


async def test_both_hours_of_the_night_the_clocks_go_back_stay_from_one_answer() -> None:
    pool = _pool(_Source())
    start, end = datetime(2026, 10, 25, tzinfo=BERLIN), datetime(2026, 10, 26, tzinfo=BERLIN)
    expected = [price.start for price in _prices(start, end)]
    assert len(expected) == 100

    intervals, _fetched = await pool.get_intervals(start, end, track_degraded=False)
    assert _moments(intervals) == expected

    intervals, fetched = await pool.get_intervals(start, end, track_degraded=False)

    assert not fetched
    assert _moments(intervals) == expected


@pytest.mark.parametrize(
    "days",
    [pytest.param(1, id="kept-in-the-cache"), pytest.param(30, id="evicted-by-the-request")],
)
async def test_a_changed_price_is_the_same_on_the_next_call(days: int) -> None:
    source = _Source()
    pool = _pool(source)
    old = datetime(2026, 11, 10, tzinfo=BERLIN)
    _cache(pool, old, old + timedelta(hours=1))
    source.total = 0.2
    source.extra = timedelta(hours=2)
    start, end = old - timedelta(days=days), old + timedelta(days=days)

    first, _ = await pool.get_intervals(start, end, track_degraded=False)
    second, _ = await pool.get_intervals(old, old + timedelta(hours=1), track_degraded=False)

    at_old = [each["total"] for each in first if datetime.fromisoformat(each["startsAt"]) == old]
    assert at_old == [second[0]["total"]]


@pytest.mark.parametrize(
    ("start", "end"),
    [
        pytest.param("02:00+01:00", "03:00+01:00", id="the-second-hour-alone"),
        pytest.param("02:00+02:00", "02:29+02:00", id="ends-in-the-first-hour"),
        pytest.param("02:15+02:00", "04:16+01:00", id="across-both"),
        pytest.param("02:45+02:00", "02:15+01:00", id="ends-in-the-second-hour"),
    ],
)
async def test_a_range_on_the_night_the_clocks_go_back_is_selected_by_its_moments(start: str, end: str) -> None:
    source = _Source()
    pool = _pool(source)
    first, last = datetime.fromisoformat(f"2026-10-25T{start}"), datetime.fromisoformat(f"2026-10-25T{end}")
    await pool.get_intervals(
        datetime(2026, 10, 25, tzinfo=BERLIN), datetime(2026, 10, 26, tzinfo=BERLIN), track_degraded=False
    )

    intervals, fetched = await pool.get_intervals(first, last, track_degraded=False)

    assert not fetched
    assert _moments(intervals) == [price.start for price in _prices(first, last)]


async def test_a_call_returns_what_the_next_one_will() -> None:
    """The request evicts the cached price with one answer and brings it again with the next."""
    source = _Source()
    pool = _pool(source)
    old = datetime(2026, 11, 30, 10, tzinfo=BERLIN)
    _cache(pool, old, old + timedelta(hours=1))
    source.total = 0.2
    source.whole_days = True
    start, end = old - timedelta(days=12), old + timedelta(days=5)

    first, _ = await pool.get_intervals(start, end, track_degraded=False)
    second, _ = await pool.get_intervals(old, old + timedelta(hours=1), track_degraded=False)

    at_old = [each["total"] for each in first if datetime.fromisoformat(each["startsAt"]) == old]
    assert at_old == [second[0]["total"]]


async def test_a_start_within_the_last_hourly_price_is_no_gap() -> None:
    """No interval begins between 23:26 and the first quarter hour, so asking again would never end."""
    change = datetime(2025, 10, 1, tzinfo=BERLIN)
    pool = _pool(_Source())
    _cache(pool, change, change + timedelta(hours=1))

    intervals, fetched = await pool.get_intervals(
        change - timedelta(minutes=34), change + timedelta(minutes=11), track_degraded=False
    )

    assert not fetched
    assert _moments(intervals) == [change.astimezone(UTC)]


async def test_a_range_that_looks_empty_on_the_clock_is_not() -> None:
    """From 02:30 summer time to 02:15 winter time are three quarter hours, though the clock runs backwards."""
    pool = _pool(_Source())
    start = datetime(2026, 10, 25, 2, 30, tzinfo=BERLIN)
    end = datetime(2026, 10, 25, 2, 15, fold=1, tzinfo=BERLIN)

    intervals, _fetched = await pool.get_intervals(start, end, track_degraded=False)

    assert _moments(intervals) == [price.start for price in _prices(start, end)]
    assert len(intervals) == 3
