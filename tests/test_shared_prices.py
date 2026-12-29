"""The prices of a zone, fetched once for every home and view in it."""

import asyncio
from datetime import date, datetime, timedelta
from typing import Any
from unittest.mock import AsyncMock, Mock
from zoneinfo import ZoneInfo

from freezegun.api import FrozenDateTimeFactory
import pytest

from custom_components.electricity_prices.api import (
    ElectricityPricesApiClientCommunicationError,
    ElectricityPricesHome,
    ElectricityPricesInterval,
)
from custom_components.electricity_prices.api.energy_charts import provider as energy_charts
from custom_components.electricity_prices.api.zones import ZONES
from custom_components.electricity_prices.coordinator.shared_prices import (
    MAX_DAYS_KEPT,
    REUSE,
    REUSE_INCOMPLETE,
    ElectricityPricesReusedPrices,
    ElectricityPricesSharedPrices,
)
from homeassistant.util import dt as dt_util

# Before the auction closes, so that an empty tomorrow is kept for a moment
pytestmark = pytest.mark.freeze_time("2026-12-29T09:00:00+00:00")

BERLIN = ZoneInfo("Europe/Berlin")
TODAY = date(2026, 12, 29)
HOME = ZONES["DE-LU"].as_home()


def _day(offset: int = 0) -> datetime:
    """Return where a day begins, counted from today."""
    day = TODAY + timedelta(days=offset)
    return datetime(day.year, day.month, day.day, tzinfo=BERLIN)


class _Source:
    """A source that has a price for every quarter hour up to the day it has published."""

    market_timezone: str | None = None

    def __init__(self) -> None:
        self.requests: list[tuple[str, date, date]] = []
        self.published = _day(1)
        self.fail = False
        self.release = asyncio.Event()
        self.release.set()

    async def async_get_prices(
        self, home: ElectricityPricesHome, start: datetime, end: datetime
    ) -> list[ElectricityPricesInterval]:
        self.requests.append((home.id, start.date(), end.date()))
        await self.release.wait()
        if self.fail:
            msg = "down"
            raise ElectricityPricesApiClientCommunicationError(msg)
        quarter = timedelta(minutes=15)
        result = []
        moment = start.astimezone(ZoneInfo("UTC"))
        while moment < min(end, self.published):
            result.append(ElectricityPricesInterval(start=moment, end=moment + quarter, total=0.1))
            moment += quarter
        return result


def _shared(source: object) -> ElectricityPricesSharedPrices:
    return ElectricityPricesSharedPrices(source, asyncio.create_task)  # type: ignore[arg-type]


async def test_requests_at_the_same_moment_become_one() -> None:
    source = _Source()
    source.release.clear()
    shared = _shared(source)

    calls = [asyncio.create_task(shared.async_get_prices(HOME, _day(-2), _day(1))) for _ in range(3)]
    await asyncio.sleep(0)
    source.release.set()
    answers = await asyncio.gather(*calls)

    assert source.requests == [("DE-LU", _day(-2).date(), _day(1).date())]
    assert answers[0] == answers[1] == answers[2]
    assert len(answers[0]) == 3 * 96


async def test_a_wider_range_only_asks_for_the_days_that_are_missing() -> None:
    source = _Source()
    shared = _shared(source)
    await shared.async_get_prices(HOME, _day(-2), _day(0))

    # From the middle of a day to the middle of another, as a pool with a gap asks
    prices = await shared.async_get_prices(HOME, _day(-4) + timedelta(hours=5), _day(0) + timedelta(hours=5))

    assert source.requests[1:] == [
        ("DE-LU", _day(-4).date(), _day(-2).date()),
        ("DE-LU", _day(0).date(), _day(1).date()),
    ]
    assert len(prices) == 5 * 96
    assert prices == sorted(prices, key=lambda price: price.start)


async def test_each_zone_has_its_own_prices() -> None:
    source = _Source()
    shared = _shared(source)

    await shared.async_get_prices(HOME, _day(), _day(1))
    await shared.async_get_prices(ZONES["AT"].as_home(), _day(), _day(1))

    assert [zone for zone, _, _ in source.requests] == ["DE-LU", "AT"]


async def test_an_answer_is_reused_for_a_while(freezer: FrozenDateTimeFactory) -> None:
    source = _Source()
    shared = _shared(source)
    await shared.async_get_prices(HOME, _day(), _day(1))

    freezer.tick(REUSE - timedelta(seconds=1))
    await shared.async_get_prices(HOME, _day(), _day(1))
    assert len(source.requests) == 1

    freezer.tick(timedelta(seconds=1))
    await shared.async_get_prices(HOME, _day(), _day(1))
    assert len(source.requests) == 2


async def test_prices_of_tomorrow_arrive_between_two_updates(freezer: FrozenDateTimeFactory) -> None:
    source = _Source()
    shared = _shared(source)
    assert len(await shared.async_get_prices(HOME, _day(), _day(2))) == 96

    source.published = _day(2)
    freezer.tick(REUSE_INCOMPLETE)
    assert len(await shared.async_get_prices(HOME, _day(), _day(2))) == 2 * 96
    # Today was complete, so only tomorrow was asked for again
    assert source.requests[-1] == ("DE-LU", _day(1).date(), _day(2).date())


async def test_a_failure_is_shared_by_those_who_wait_and_not_kept() -> None:
    source = _Source()
    source.release.clear()
    source.fail = True
    shared = _shared(source)

    calls = [asyncio.create_task(shared.async_get_prices(HOME, _day(), _day(1))) for _ in range(2)]
    await asyncio.sleep(0)
    source.release.set()
    errors = await asyncio.gather(*calls, return_exceptions=True)

    assert len(source.requests) == 1
    assert all(isinstance(error, ElectricityPricesApiClientCommunicationError) for error in errors)

    source.fail = False
    assert len(await shared.async_get_prices(HOME, _day(), _day(1))) == 96
    assert len(source.requests) == 2


async def test_a_caller_that_goes_away_leaves_the_request_to_the_others() -> None:
    source = _Source()
    source.release.clear()
    shared = _shared(source)

    first = asyncio.create_task(shared.async_get_prices(HOME, _day(), _day(1)))
    second = asyncio.create_task(shared.async_get_prices(HOME, _day(), _day(1)))
    await asyncio.sleep(0)
    first.cancel()
    source.release.set()

    assert len(await second) == 96
    assert len(source.requests) == 1


@pytest.mark.parametrize(("day", "quarters"), [(date(2027, 3, 28), 92), (date(2026, 10, 25), 100)])
async def test_a_day_the_clocks_change_is_complete(freezer: FrozenDateTimeFactory, day: date, quarters: int) -> None:
    source = _Source()
    source.published = _day(400)
    shared = _shared(source)
    start = datetime(day.year, day.month, day.day, tzinfo=BERLIN)

    assert len(await shared.async_get_prices(HOME, start, start + timedelta(days=1))) == quarters
    freezer.tick(REUSE_INCOMPLETE)
    await shared.async_get_prices(HOME, start, start + timedelta(days=1))

    assert len(source.requests) == 1


async def test_a_long_range_does_not_stay_in_memory() -> None:
    source = _Source()
    shared = _shared(source)

    assert len(await shared.async_get_prices(HOME, _day(-100), _day())) > 99 * 96

    assert len(shared._days) == MAX_DAYS_KEPT  # noqa: SLF001 - what it holds is the point


async def test_the_account_is_asked_for_every_time() -> None:
    """A source may check its credentials with it, which memory cannot do."""
    source = AsyncMock()
    shared = _shared(source)

    await shared.async_get_account()
    await shared.async_get_account()

    assert source.async_get_account.await_count == 2


async def test_only_the_caller_that_asked_counts_a_request() -> None:
    source = _Source()
    source.release.clear()
    shared = _shared(source)

    calls = [asyncio.create_task(shared.async_get_prices(HOME, _day(), _day(1))) for _ in range(2)]
    await asyncio.sleep(0)
    source.release.set()
    answers = await asyncio.gather(*calls)
    answers.append(await shared.async_get_prices(HOME, _day(), _day(1)))

    assert [isinstance(answer, ElectricityPricesReusedPrices) for answer in answers] == [False, True, True]


async def test_an_empty_tomorrow_is_not_kept_once_the_auction_has_closed(freezer: FrozenDateTimeFactory) -> None:
    """A home handed that answer would not ask again for a quarter of an hour."""
    freezer.move_to("2026-12-29T12:05:00+00:00")
    source = _Source()
    shared = _shared(source)

    await shared.async_get_prices(HOME, _day(), _day(2))
    await shared.async_get_prices(HOME, _day(), _day(2))

    assert source.requests[1:] == [("DE-LU", _day(1).date(), _day(2).date())]


@pytest.fixture
def stand_in(monkeypatch: pytest.MonkeyPatch) -> list[tuple[datetime, datetime]]:
    """Energy-Charts lacks an hour this evening, SMARD has everything; return what SMARD is asked for."""
    hole = _day() + timedelta(hours=20)
    asked: list[tuple[datetime, datetime]] = []

    async def from_energy_charts(*args: Any) -> list[tuple[datetime, datetime, float]]:
        return [price for price in _spot(args[3], args[4]) if not hole <= price[0] < hole + timedelta(hours=1)]

    async def from_smard(*args: Any) -> list[tuple[datetime, datetime, float]]:
        asked.append((args[3], args[4]))
        return _spot(args[3], args[4])

    monkeypatch.setattr(energy_charts, "async_get_energy_charts_prices", from_energy_charts)
    monkeypatch.setattr(energy_charts, "async_get_smard_prices", from_smard)
    return asked


def _spot(start: datetime, end: datetime) -> list[tuple[datetime, datetime, float]]:
    quarter = timedelta(minutes=15)
    result = []
    moment = start.astimezone(ZoneInfo("UTC"))
    while moment < end:
        result.append((moment, moment + quarter, 100.0))
        moment += quarter
    return result


def _energy_charts() -> ElectricityPricesSharedPrices:
    provider = energy_charts.ElectricityPricesEnergyChartsProvider(
        {}, session=Mock(), user_agent="x", now=dt_util.utcnow
    )
    return _shared(provider)


async def test_a_gap_a_whole_day_leaves_is_asked_for_exactly(stand_in: list[tuple[datetime, datetime]]) -> None:
    """Asked for the day, Energy-Charts has the day; asked for the hour alone, it has nothing and SMARD stands in."""
    shared = _energy_charts()
    hole = _day() + timedelta(hours=20)
    assert len(await shared.async_get_prices(HOME, _day(), _day(1))) == 92
    assert not stand_in

    assert len(await shared.async_get_prices(HOME, hole, hole + timedelta(hours=1))) == 96
    assert stand_in == [(hole, hole + timedelta(hours=1))]

    # What filled it is kept with the day
    assert len(await shared.async_get_prices(HOME, _day(), _day(1))) == 96
    assert len(stand_in) == 1


async def test_a_gap_without_a_second_way_keeps_the_rest(
    stand_in: list[tuple[datetime, datetime]], monkeypatch: pytest.MonkeyPatch
) -> None:
    async def fail(*args: Any) -> list[tuple[datetime, datetime, float]]:
        raise ElectricityPricesApiClientCommunicationError

    monkeypatch.setattr(energy_charts, "async_get_smard_prices", fail)
    hole = _day() + timedelta(hours=20)

    assert len(await _energy_charts().async_get_prices(HOME, hole, hole + timedelta(hours=1))) == 92


async def test_days_are_counted_as_the_source_counts_them() -> None:
    """A day in Finland begins an hour before the delivery day, which two days of the home share."""
    source = _Source()
    source.market_timezone = "Europe/Oslo"
    shared = _shared(source)
    home = ZONES["FI"].as_home()
    helsinki = ZoneInfo("Europe/Helsinki")
    today = datetime(2026, 12, 29, tzinfo=helsinki)

    await shared.async_get_prices(home, today - timedelta(days=1), today)
    await shared.async_get_prices(home, today, today + timedelta(days=1))

    assert [(start, end) for _, start, end in source.requests] == [
        (_day(-2).date(), _day(0).date()),
        (_day(0).date(), _day(1).date()),
    ]
