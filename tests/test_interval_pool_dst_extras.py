"""The night the clocks go back: both 02:00 hours are kept, once each, however often they are fetched (#233)."""

from datetime import UTC, datetime, timedelta
import logging
from unittest.mock import MagicMock
from zoneinfo import ZoneInfo

from custom_components.electricity_prices.coordinator.interval_pool.fetcher import ElectricityPricesIntervalPoolFetcher
from custom_components.electricity_prices.coordinator.interval_pool.manager import ElectricityPricesIntervalPool
from custom_components.electricity_prices.utils.log_adapter import ElectricityPricesLogAdapter

_LOG = ElectricityPricesLogAdapter(logging.getLogger(__name__), "[Test]")


_TZ = ZoneInfo("Europe/Berlin")


def _fall_back_intervals() -> list[dict]:
    """Return 02:00-02:45 twice: first CEST (+02:00), then CET (+01:00)."""
    result = []
    for fold in (0, 1):
        for minute in (0, 15, 30, 45):
            start = datetime(2026, 10, 25, 2, minute, tzinfo=_TZ, fold=fold)
            result.append({"startsAt": start.isoformat(), "total": 0.2, "energy": 0.15, "tax": 0.05})
    return result


def _both_hours(pool: ElectricityPricesIntervalPool) -> list[dict]:
    """Return what the pool holds from 02:00 summer time to 03:00 winter time."""
    return pool._get_cached_intervals("2026-10-25T02:00:00+02:00", "2026-10-25T03:00:00+01:00")  # noqa: SLF001 - reads the cache alone


def test_re_adding_fall_back_intervals_keeps_each_once() -> None:
    """Every re-fetch used to append another CET copy; reads returned them all."""
    pool = ElectricityPricesIntervalPool(home_id="test_home_id", provider=MagicMock())
    intervals = _fall_back_intervals()

    for run in range(5):
        pool._add_intervals(intervals, f"2026-10-25T10:0{run}:00+01:00")  # noqa: SLF001 - fills the cache without a source

    assert [each["startsAt"] for each in _both_hours(pool)] == [each["startsAt"] for each in intervals]


def _fetcher() -> ElectricityPricesIntervalPoolFetcher:
    return ElectricityPricesIntervalPoolFetcher(provider=MagicMock(), cache=MagicMock(), index=MagicMock(), log=_LOG)


def _day(date: tuple[int, int, int]) -> list[dict]:
    """Return a full local day of quarter-hours in Europe/Berlin, as the API delivers it (absolute UTC steps)."""
    start = datetime(*date, tzinfo=_TZ)
    end = datetime(*date, tzinfo=_TZ) + timedelta(days=1)
    start_utc = start.astimezone(UTC)
    end_utc = end.astimezone(UTC)
    result = []
    while start_utc < end_utc:
        local = start_utc.astimezone(_TZ)
        result.append({"startsAt": local.isoformat(), "total": 0.2})
        start_utc += timedelta(minutes=15)
    return result


def test_check_coverage_reports_no_gap_on_fall_back_day() -> None:
    """02:xx exists twice (+02:00 and +01:00); sorting by string put CET before CEST and faked gaps."""
    intervals = _day((2026, 10, 25))
    assert len(intervals) == 100

    fetcher = _fetcher()
    missing = fetcher.check_coverage(intervals, "2026-10-25T00:00:00+02:00", "2026-10-26T00:00:00+01:00")

    assert missing == []


def test_check_coverage_reports_no_gap_on_spring_forward_day() -> None:
    """02:xx does not exist on the clock-forward day; the 15-minute UTC step must not read as a gap."""
    intervals = _day((2026, 3, 29))
    assert len(intervals) == 92

    fetcher = _fetcher()
    missing = fetcher.check_coverage(intervals, "2026-03-29T00:00:00+01:00", "2026-03-30T00:00:00+02:00")

    assert missing == []


def test_both_hours_follow_the_same_rule_when_they_come_again() -> None:
    """The cache keeps what it has, for the first 02:00 as for the second."""
    pool = ElectricityPricesIntervalPool(home_id="test_home_id", provider=MagicMock())
    intervals = _fall_back_intervals()
    pool._add_intervals(intervals, "2026-10-25T10:00:00+01:00")  # noqa: SLF001 - fills the cache without a source

    revised = [{**interval, "total": 0.9} for interval in intervals]
    pool._add_intervals(revised, "2026-10-25T10:15:00+01:00")  # noqa: SLF001 - fills the cache without a source

    assert [each["total"] for each in _both_hours(pool)] == [0.2] * 8


def test_a_pool_stored_with_extras_still_loads() -> None:
    """Their hour is fetched again; nothing in them may break the restore."""
    pool = ElectricityPricesIntervalPool(home_id="test_home_id", provider=MagicMock())
    pool._add_intervals(_fall_back_intervals()[:4], "2026-10-25T10:00:00+01:00")  # noqa: SLF001 - fills the cache without a source
    data = pool.to_dict()
    data["dst_extras"] = {"2026-10-25T02:00:00": [{"total": 1.0}, {"startsAt": "garbage"}]}

    restored = ElectricityPricesIntervalPool.from_dict(data, provider=MagicMock())

    assert restored is not None
    assert len(_both_hours(restored)) == 4


def test_a_stored_pool_that_cannot_be_read_is_dropped() -> None:
    data = {"version": 1, "home_id": "x", "fetch_groups": [{"fetched_at": "garbage", "intervals": []}]}

    assert ElectricityPricesIntervalPool.from_dict(data, provider=MagicMock()) is None


def test_check_coverage_reads_a_naive_bound_as_utc() -> None:
    """Naive bounds (as in the docstring example) must not raise against aware startsAt values."""
    start = datetime(2026, 11, 13, 0, 0, tzinfo=UTC)
    intervals = [{"startsAt": (start + timedelta(minutes=15 * n)).isoformat()} for n in range(8)]

    missing = _fetcher().check_coverage(intervals, "2026-11-13T00:00:00", "2026-11-13T02:00:00")

    assert missing == []
