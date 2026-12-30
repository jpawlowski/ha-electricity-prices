"""How the services of exchange prices stand in for one another, with invented services."""

import asyncio
from collections.abc import Callable, Mapping
from datetime import date, datetime, time, timedelta
import logging
from typing import Any, override
from unittest.mock import AsyncMock, MagicMock
from zoneinfo import ZoneInfo

import pytest

from custom_components.electricity_prices.api import (
    ElectricityPricesApiClientAuthenticationError,
    ElectricityPricesApiClientCommunicationError,
    ElectricityPricesApiClientError,
    ElectricityPricesApiClientRateLimitError,
    ElectricityPricesApiClientTransientError,
    ElectricityPricesApiClientUnreachableError,
    ElectricityPricesCredentialField,
    ElectricityPricesExchangeProvider,
    ElectricityPricesExchangeService,
    ElectricityPricesHome,
    ElectricityPricesInterval,
)
from custom_components.electricity_prices.api.exchange_price import ElectricityPricesZone
from custom_components.electricity_prices.api.zones import ZONES
from custom_components.electricity_prices.config_flow_handler.source_change import async_check_prices
from custom_components.electricity_prices.coordinator.shared_prices import ElectricityPricesSharedPrices

from .test_interval_pool_fetch_coverage import _pool, _prices as _pool_prices, _Source as _PoolSource

CET = ZoneInfo("Europe/Brussels")
TODAY = date(2026, 12, 29)
YESTERDAY = TODAY - timedelta(days=1)
TOMORROW = TODAY + timedelta(days=1)
QUARTER = timedelta(minutes=15)
HOME = ZONES["DE-LU"].as_home()
QUARTERS = 96

pytestmark = pytest.mark.unit


class _Clock:
    """The real time, as far as the source knows."""

    def __init__(self) -> None:
        self.now = datetime(2026, 12, 29, 15, tzinfo=CET)

    def __call__(self) -> datetime:
        return self.now


class _Service(ElectricityPricesExchangeService):
    """A service that answers what a test puts into it: prices per day, or an error."""

    name = "Invented"
    zones = frozenset({"DE-LU", "AT"})

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        self.days: dict[date, list[float] | None] = {}
        """What to say about a day: None or no entry for nothing."""
        self.error: ElectricityPricesApiClientError | None = None
        self.requests: list[tuple[date, date]] = []
        self.hold: asyncio.Event | None = None
        """Set to keep a request waiting until the event is."""

    def publish(self, *days: date, price: float = 0.1, quarters: int = QUARTERS) -> None:
        for day in days:
            self.days[day] = [price] * quarters

    @override
    async def async_get_prices(
        self, zone: ElectricityPricesZone, start: datetime, end: datetime
    ) -> list[ElectricityPricesInterval]:
        last = end.astimezone(CET).date()
        self.requests.append((start.astimezone(CET).date(), last))
        error = self.error
        await asyncio.sleep(0)
        if self.hold:
            await self.hold.wait()
        if error:
            raise error
        result = []
        day = start.astimezone(CET).date()
        while day < last:
            midnight = datetime.combine(day, time(), CET)
            result += [
                ElectricityPricesInterval(
                    start=midnight + QUARTER * index, end=midnight + QUARTER * (index + 1), total=price, energy=price
                )
                for index, price in enumerate(self.days.get(day) or ())
            ]
            day += timedelta(days=1)
        return result


class _First(_Service):
    key = "first"
    name = "First"


class _Second(_Service):
    key = "second"
    name = "Second"


class _Token(_Service):
    key = "token"
    name = "With token"
    credentials = (ElectricityPricesCredentialField(key="secret"),)


class _Elsewhere(_Service):
    key = "elsewhere"
    name = "Elsewhere"
    zones = frozenset({"FR"})


class _FirstByDay(_First):
    asks_by_day = True


class _SecondByDay(_Second):
    asks_by_day = True


class _Source:
    """The provider with invented services, and the listener of rejected tokens."""

    def __init__(self, clock: _Clock, *services: type[_Service]) -> None:
        class Provider(ElectricityPricesExchangeProvider):
            pass

        Provider.services = {service.key: service for service in services}
        self.clock = clock
        self.provider = Provider(
            {"services": [service.key for service in services]},
            session=None,  # type: ignore[arg-type] - The invented services make no request.
            user_agent="Test/1.0",
            now=clock,
        )
        self.services: Mapping[str, _Service] = self.provider._services  # type: ignore[assignment] # noqa: SLF001
        self.tokens: list[tuple[str, bool]] = []
        self.provider.rejected_listener = lambda name, rejected: self.tokens.append((name, rejected))

    async def get(
        self, first: date = TODAY, last: date | None = None, home: Any = HOME
    ) -> list[ElectricityPricesInterval]:
        start = datetime.combine(first, time(), CET)
        end = datetime.combine((last or first) + timedelta(days=1), time(), CET)
        return await self.provider.async_get_prices(home, start, end)


def _from(prices: list[ElectricityPricesInterval]) -> dict[date, set[str | None]]:
    """Return which services the prices of each day came from."""
    days: dict[date, set[str | None]] = {}
    for price in prices:
        days.setdefault(price.start.astimezone(CET).date(), set()).add(price.delivered_by)
    return days


@pytest.fixture
def clock() -> _Clock:
    """Afternoon of 2026-12-29, after the auction of the day."""
    return _Clock()


@pytest.fixture
def source(clock: _Clock) -> _Source:
    """Two services, the first of them asked first."""
    return _Source(clock, _First, _Second)


async def test_the_second_is_not_asked_while_the_first_has_everything(source: _Source) -> None:
    source.services["first"].publish(TODAY, TOMORROW)

    prices = await source.get(TODAY, TOMORROW)

    assert _from(prices) == {TODAY: {"first"}, TOMORROW: {"first"}}
    assert source.services["second"].requests == []


async def test_the_next_stands_in_for_one_that_is_down(source: _Source, clock: _Clock) -> None:
    """And the one that failed is left alone for a while."""
    first, second = source.services["first"], source.services["second"]
    first.error = ElectricityPricesApiClientUnreachableError("down")
    second.publish(TODAY)

    assert _from(await source.get()) == {TODAY: {"second"}}
    clock.now += timedelta(minutes=5)
    await source.get()

    assert len(first.requests) == 1
    assert len(second.requests) == 2
    clock.now += timedelta(minutes=10)
    first.error = None
    first.publish(TODAY)
    assert _from(await source.get()) == {TODAY: {"first"}}


async def test_a_refusal_is_waited_out(source: _Source, clock: _Clock) -> None:
    first, second = source.services["first"], source.services["second"]
    first.error = ElectricityPricesApiClientRateLimitError(7200)
    second.publish(TODAY)

    await source.get()
    clock.now += timedelta(seconds=7199)
    await source.get()
    assert len(first.requests) == 1

    clock.now += timedelta(seconds=1)
    await source.get()
    assert len(first.requests) == 2


@pytest.mark.parametrize(("hour", "asked"), [(12, 0), (13, 0), (14, 1), (18, 1)])
async def test_a_missing_tomorrow_counts_after_publication(
    source: _Source, clock: _Clock, hour: int, asked: int
) -> None:
    clock.now = clock.now.replace(hour=hour)
    first, second = source.services["first"], source.services["second"]
    first.publish(TODAY)
    second.publish(TOMORROW, price=0.2)

    prices = await source.get(TODAY, TOMORROW)

    assert len(second.requests) == asked
    assert _from(prices).get(TOMORROW) == ({"second"} if asked else None)
    assert _from(prices)[TODAY] == {"first"}


async def test_a_day_with_a_gap_comes_whole_from_the_next(source: _Source) -> None:
    """Two services convert differently, so their prices are never mixed within a day."""
    source.services["first"].publish(TODAY, quarters=QUARTERS - 4)
    source.services["second"].publish(TODAY, price=0.2)

    prices = await source.get()

    assert len(prices) == QUARTERS
    assert _from(prices) == {TODAY: {"second"}}


async def test_the_most_complete_day_counts_and_is_said_once(
    source: _Source, clock: _Clock, caplog: pytest.LogCaptureFixture
) -> None:
    source.services["first"].publish(TODAY, quarters=40)
    source.services["second"].publish(TODAY, quarters=60)
    caplog.set_level(logging.INFO)

    for _ in range(2):
        prices = await source.get()
        clock.now += timedelta(minutes=30)

    assert len(prices) == 60
    assert caplog.text.count("No service has all prices of DE-LU") == 1


async def test_a_gap_that_stays_costs_the_stand_in_one_request_an_hour(source: _Source, clock: _Clock) -> None:
    first, second = source.services["first"], source.services["second"]
    first.publish(YESTERDAY, quarters=90)

    for _ in range(4):
        await source.get(YESTERDAY)
        clock.now += timedelta(minutes=15)
    assert (len(first.requests), len(second.requests)) == (4, 1)

    await source.get(YESTERDAY)
    assert len(second.requests) == 2


async def test_a_day_of_zeros_is_taken_for_a_fault(source: _Source) -> None:
    source.services["first"].publish(TODAY, price=0.0)
    source.services["second"].publish(TODAY, price=0.2)

    assert _from(await source.get()) == {TODAY: {"second"}}


@pytest.mark.parametrize("others", [{TODAY: 0.0}, {}], ids=["the same", "nothing to say"])
async def test_zeros_are_believed_when_nobody_says_otherwise(source: _Source, others: dict[date, float]) -> None:
    source.services["first"].publish(TODAY, price=0.0)
    for day, price in others.items():
        source.services["second"].publish(day, price=price)

    prices = await source.get()

    assert [price.total for price in prices] == [0.0] * QUARTERS
    assert len(source.services["second"].requests) == 1


async def test_zeros_wait_while_another_service_is_silent(source: _Source) -> None:
    source.services["first"].publish(TODAY, price=0.0)
    source.services["second"].error = ElectricityPricesApiClientCommunicationError("down")

    with pytest.raises(ElectricityPricesApiClientCommunicationError):
        await source.get()


async def test_zeros_of_the_only_service_are_believed(clock: _Clock) -> None:
    source = _Source(clock, _First)
    source.services["first"].publish(TODAY, price=0.0)

    assert len(await source.get()) == QUARTERS


async def test_only_services_that_have_the_zone_are_asked(clock: _Clock) -> None:
    source = _Source(clock, _First, _Elsewhere)
    source.services["elsewhere"].publish(TODAY)

    assert _from(await source.get(home=ZONES["FR"].as_home())) == {TODAY: {"elsewhere"}}
    assert source.services["first"].requests == []

    with pytest.raises(ElectricityPricesApiClientError, match="No chosen service"):
        await source.get(home=ZONES["ES"].as_home())
    account = await source.provider.async_get_account()
    assert [home.id for home in account.homes] == ["DE-LU", "AT", "FR"]


async def test_a_rejected_token_is_reported_while_another_delivers(clock: _Clock) -> None:
    source = _Source(clock, _Token, _Second)
    token, second = source.services["token"], source.services["second"]
    token.error = ElectricityPricesApiClientAuthenticationError("rejected")
    second.publish(TODAY)

    assert _from(await source.get()) == {TODAY: {"second"}}
    assert source.tokens == [("With token", True)]
    await source.get()
    assert len(token.requests) == 1, "a rejected token is not tried at every update"

    clock.now += timedelta(hours=1)
    token.error = None
    token.publish(TODAY)
    assert _from(await source.get()) == {TODAY: {"token"}}
    assert source.tokens[-1] == ("With token", False)


async def test_a_rejected_token_alone_asks_for_a_new_one(clock: _Clock) -> None:
    source = _Source(clock, _Token, _Elsewhere)
    source.services["token"].error = ElectricityPricesApiClientAuthenticationError("rejected")

    for _ in range(2):
        with pytest.raises(ElectricityPricesApiClientAuthenticationError):
            await source.get()
    assert source.tokens == []


async def test_a_rejected_token_waits_while_another_may_come_back(clock: _Clock) -> None:
    """Asking for a new token would stop the updates, also those of the service that only failed."""
    source = _Source(clock, _Token, _Second)
    source.services["token"].error = ElectricityPricesApiClientAuthenticationError("rejected")
    source.services["second"].error = ElectricityPricesApiClientUnreachableError("down")

    with pytest.raises(ElectricityPricesApiClientUnreachableError):
        await source.get()
    assert source.tokens == [("With token", True)]


async def test_a_rejected_token_is_reported_when_nobody_has_the_day_yet(clock: _Clock) -> None:
    source = _Source(clock, _First, _Token)
    source.services["token"].error = ElectricityPricesApiClientAuthenticationError("rejected")

    assert await source.get(TOMORROW) == []
    assert source.tokens == [("With token", True)]


@pytest.mark.parametrize(
    ("first", "second", "raised"),
    [
        (ElectricityPricesApiClientRateLimitError(600), ElectricityPricesApiClientRateLimitError(60), 60),
        (
            ElectricityPricesApiClientRateLimitError(600),
            ElectricityPricesApiClientUnreachableError("down"),
            ElectricityPricesApiClientRateLimitError,
        ),
        (
            ElectricityPricesApiClientUnreachableError("down"),
            ElectricityPricesApiClientTransientError("unknown form"),
            ElectricityPricesApiClientTransientError,
        ),
    ],
)
async def test_the_most_helpful_error_is_raised(
    source: _Source, first: ElectricityPricesApiClientError, second: ElectricityPricesApiClientError, raised: Any
) -> None:
    source.services["first"].error = first
    source.services["second"].error = second

    with pytest.raises(ElectricityPricesApiClientError) as caught:
        await source.get()

    if isinstance(raised, int):
        assert isinstance(caught.value, ElectricityPricesApiClientRateLimitError)
        assert caught.value.retry_after == raised
    else:
        assert type(caught.value) is raised


async def test_no_prices_of_a_future_day_are_no_error(source: _Source, clock: _Clock) -> None:
    clock.now = clock.now.replace(hour=12)
    source.services["first"].error = ElectricityPricesApiClientUnreachableError("down")

    assert await source.get(TOMORROW) == []


@pytest.mark.freeze_time("2026-12-29T14:00:00+00:00")
@pytest.mark.parametrize(
    ("break_first", "expected"),
    [(None, (1, 0)), (lambda service: setattr(service, "days", {}), (1, 1))],
    ids=["one service", "two services"],
)
async def test_homes_and_a_view_cost_one_request_per_service(
    source: _Source, break_first: Callable[[_Service], None] | None, expected: tuple[int, int]
) -> None:
    """Two homes and a view of the zone ask for the same day at once and one after another."""
    first, second = source.services["first"], source.services["second"]
    first.publish(TODAY)
    second.publish(TODAY)
    if break_first:
        break_first(first)
    shared = ElectricityPricesSharedPrices(source.provider, asyncio.ensure_future)
    start = datetime(2026, 12, 29, tzinfo=CET)

    await asyncio.gather(*(shared.async_get_prices(HOME, start, start + timedelta(days=1)) for _ in range(2)))
    await shared.async_get_prices(HOME, start, start + timedelta(days=1))

    assert (len(first.requests), len(second.requests)) == expected


async def test_zeros_ask_again_a_service_that_had_nothing_to_add(source: _Source, clock: _Clock) -> None:
    first, second = source.services["first"], source.services["second"]
    first.publish(TODAY, quarters=90)
    await source.get()

    clock.now += timedelta(minutes=5)
    first.publish(TODAY, price=0.0)
    second.publish(TODAY, price=0.2, quarters=40)
    for _ in range(2):
        assert _from(await source.get()) == {TODAY: {"second"}}
        clock.now += timedelta(minutes=5)


@pytest.mark.parametrize(("others", "expected"), [({}, 0), ({TOMORROW: 0.0}, QUARTERS)], ids=["silent", "the same"])
async def test_zeros_of_a_day_that_need_not_be_there_need_agreement(
    source: _Source, clock: _Clock, others: dict[date, float], expected: int
) -> None:
    """The pool keeps them for good, and silence before the publication says nothing."""
    clock.now = clock.now.replace(hour=12, minute=5)
    source.services["first"].publish(TOMORROW, price=0.0)
    for day, price in others.items():
        source.services["second"].publish(day, price=price)

    assert len(await source.get(TOMORROW)) == expected


async def test_a_better_stand_in_is_asked_every_time(source: _Source, clock: _Clock) -> None:
    first, second = source.services["first"], source.services["second"]
    first.publish(TODAY, quarters=40)
    second.publish(TODAY, quarters=92)

    assert len(await source.get()) == 92
    clock.now += timedelta(minutes=5)
    assert len(await source.get()) == 92
    first.error = ElectricityPricesApiClientUnreachableError("down")
    assert len(await source.get()) == 92


async def test_a_lesser_stand_in_is_asked_once_the_first_fails(source: _Source, clock: _Clock) -> None:
    first, second = source.services["first"], source.services["second"]
    first.publish(TODAY, quarters=90)
    second.publish(TODAY, quarters=60)
    await source.get()

    clock.now += timedelta(minutes=5)
    first.error = ElectricityPricesApiClientUnreachableError("down")

    assert len(await source.get()) == 60


def _publish_every_other_day(service: _Service, days: int) -> None:
    for back in range(days):
        service.publish(TODAY - timedelta(days=back), quarters=QUARTERS if back % 2 else 90)


@pytest.mark.parametrize(
    "error",
    [
        ElectricityPricesApiClientRateLimitError(600),
        ElectricityPricesApiClientAuthenticationError("rejected"),
        ElectricityPricesApiClientUnreachableError("down"),
    ],
)
async def test_one_failure_is_enough_for_a_request(clock: _Clock, error: ElectricityPricesApiClientError) -> None:
    """The further gaps of the same request are not tried."""
    source = _Source(clock, _FirstByDay, _SecondByDay)
    _publish_every_other_day(source.services["first"], 10)
    source.services["second"].error = error

    await source.get(TODAY - timedelta(days=9), TODAY)

    assert len(source.services["second"].requests) == 1


async def test_near_gaps_are_one_request(source: _Source) -> None:
    _publish_every_other_day(source.services["first"], 20)

    await source.get(TODAY - timedelta(days=19), TODAY)

    assert len(source.services["second"].requests) == 1


async def test_an_older_success_does_not_end_a_pause(source: _Source) -> None:
    first, second = source.services["first"], source.services["second"]
    first.publish(TODAY)
    second.publish(TODAY)
    gate = first.hold = asyncio.Event()
    slow = asyncio.ensure_future(source.get())
    await asyncio.sleep(0.01)
    first.hold, first.error = None, ElectricityPricesApiClientRateLimitError(600)
    await source.get()

    gate.set()
    await slow
    await source.get()

    assert len(first.requests) == 2


@pytest.mark.parametrize("stand_in_has", [(), (YESTERDAY,)], ids=["nothing", "only yesterday"])
async def test_a_failure_shows_while_today_is_missing(source: _Source, stand_in_has: tuple[date, ...]) -> None:
    source.services["first"].error = ElectricityPricesApiClientUnreachableError("down")
    source.services["second"].publish(*stand_in_has)

    with pytest.raises(ElectricityPricesApiClientUnreachableError):
        await source.get(YESTERDAY, TODAY)


async def test_a_day_missing_after_a_failure_raises_with_what_was_delivered(source: _Source) -> None:
    """Also with today in the range: nothing is lost, and the caller learns that something is missing."""
    source.services["first"].error = ElectricityPricesApiClientUnreachableError("down")
    source.services["second"].publish(TODAY)

    for _ in range(2):
        with pytest.raises(ElectricityPricesApiClientUnreachableError) as caught:
            await source.get(YESTERDAY, TODAY)
        assert caught.value.delivered is not None
        assert _from(caught.value.delivered) == {TODAY: {"second"}}


async def test_a_failure_of_everybody_delivers_nothing(source: _Source) -> None:
    source.services["first"].error = ElectricityPricesApiClientUnreachableError("down")
    source.services["second"].error = ElectricityPricesApiClientRateLimitError(600)

    with pytest.raises(ElectricityPricesApiClientError) as caught:
        await source.get(YESTERDAY, TODAY)

    assert caught.value.delivered is None


@pytest.mark.freeze_time("2026-12-29T14:00:00+00:00")
async def test_shared_prices_pass_on_what_there_is_with_the_error(source: _Source) -> None:
    """Complete days are reused, and the next caller of the zone still learns that a day is missing."""
    source.services["first"].error = ElectricityPricesApiClientUnreachableError("down")
    second = source.services["second"]
    second.publish(YESTERDAY - timedelta(days=1), TODAY)
    shared = ElectricityPricesSharedPrices(source.provider, asyncio.ensure_future)
    start = datetime.combine(TODAY, time(), CET)

    await shared.async_get_prices(HOME, start, start + timedelta(days=1))
    for _ in range(2):
        with pytest.raises(ElectricityPricesApiClientUnreachableError) as caught:
            await shared.async_get_prices(HOME, start - timedelta(days=2), start + timedelta(days=1))
        assert caught.value.delivered is not None
        assert _from(caught.value.delivered).keys() == {YESTERDAY - timedelta(days=1), TODAY}

    assert len(second.requests) == 2, "the missing day is not asked for again within the hour"


async def test_a_range_over_the_repeated_hour_is_not_empty(clock: _Clock) -> None:
    """02:30 in summer time is before 02:15 in winter time, though the clock says otherwise."""
    source = _Source(clock, _First)
    berlin = ZoneInfo("Europe/Berlin")
    start = datetime(2026, 10, 25, 2, 30, tzinfo=berlin)

    await source.provider.async_get_prices(HOME, start, start.replace(minute=15, fold=1))

    assert len(source.services["first"].requests) == 1


@pytest.mark.freeze_time("2026-12-29T14:00:00+00:00")
async def test_a_home_moves_although_another_day_is_missing(source: _Source) -> None:
    """The check before a move asks for today; what came with the error counts."""
    midnight = datetime.combine(TODAY, time(), CET)
    error = ElectricityPricesApiClientUnreachableError("a day is missing")
    error.delivered = [
        ElectricityPricesInterval(start=midnight + QUARTER * index, end=midnight + QUARTER * (index + 1), total=0.1)
        for index in range(QUARTERS)
    ]
    target = MagicMock(home=HOME, new_account=None, renewed=None)
    target.entry.runtime_data.price_source.async_get_prices = AsyncMock(side_effect=error)

    assert await async_check_prices(MagicMock(), target) is None


async def test_the_other_ranges_are_asked_for_after_an_answer_with_days_missing() -> None:
    """What came with the error is kept, and a gap further back does not keep tomorrow from being fetched."""
    requests: list[datetime] = []

    class _Partial(_PoolSource):
        async def async_get_prices(
            self, home: ElectricityPricesHome, start: datetime, end: datetime
        ) -> list[ElectricityPricesInterval]:
            requests.append(start)
            if len(requests) == 1:
                error = ElectricityPricesApiClientCommunicationError("a day is missing")
                error.delivered = _pool_prices(start, start + timedelta(hours=1))
                raise error
            return _pool_prices(start, end)

    pool = _pool(_Partial())
    first = datetime(2026, 12, 27, tzinfo=CET)
    second = datetime(2026, 12, 29, tzinfo=CET)
    kept: list[dict[str, Any]] = []

    with pytest.raises(ElectricityPricesApiClientCommunicationError):
        await pool._fetcher.fetch_missing_ranges(  # noqa: SLF001
            HOME,
            [(each.isoformat(), (each + timedelta(hours=2)).isoformat()) for each in (first, second)],
            on_intervals_fetched=lambda intervals, _: kept.extend(intervals),
        )

    assert requests == [first, second]
    assert len(kept) == 4 + 8


async def test_a_stand_in_with_nothing_to_add_is_asked_once_an_hour_while_the_first_is_down(
    source: _Source, clock: _Clock
) -> None:
    source.services["first"].error = ElectricityPricesApiClientUnreachableError("down")

    for _ in range(12):
        with pytest.raises(ElectricityPricesApiClientUnreachableError) as caught:
            await source.get(YESTERDAY)
        assert caught.value.delivered == [], "it did answer, a while ago"
        clock.now += timedelta(minutes=15)

    assert len(source.services["second"].requests) == 3


@pytest.mark.freeze_time("2026-12-29T14:00:00+00:00")
async def test_a_shared_failure_only_reaches_who_lacks_a_day(source: _Source) -> None:
    source.services["first"].error = ElectricityPricesApiClientUnreachableError("down")
    source.services["second"].publish(TODAY)
    shared = ElectricityPricesSharedPrices(source.provider, asyncio.ensure_future)
    start = datetime.combine(TODAY, time(), CET)

    older, today = await asyncio.gather(
        shared.async_get_prices(HOME, start - timedelta(days=2), start + timedelta(days=1)),
        shared.async_get_prices(HOME, start, start + timedelta(days=1)),
        return_exceptions=True,
    )

    assert isinstance(older, ElectricityPricesApiClientUnreachableError)
    assert not isinstance(today, BaseException)
    assert len(today) == QUARTERS


@pytest.mark.parametrize(
    ("zones", "services", "preselected"),
    [
        pytest.param(["X"], {"a": (False, True), "b": (True, False)}, ["b"], id="an-account-before-forbidding-terms"),
        pytest.param(["X"], {"a": (False, True)}, ["a"], id="forbidding-terms-if-nothing-else-has-the-zone"),
        pytest.param(["X"], {"a": (True, False), "b": (False, False)}, ["b"], id="no-account-first"),
    ],
)
def test_what_is_preselected(zones: list[str], services: dict[str, tuple[bool, bool]], preselected: list[str]) -> None:
    """Each service is (needs an account, its terms forbid the use)."""

    class Provider(ElectricityPricesExchangeProvider):
        pass

    Provider.services = {
        key: type(
            key,
            (_Service,),
            {
                "key": key,
                "zones": frozenset(zones),
                "credentials": (ElectricityPricesCredentialField(key="x"),) if account else (),
                "terms_forbid_use": forbidden,
            },
        )
        for key, (account, forbidden) in services.items()
    }

    assert Provider.preselect(zones) == preselected


def test_no_zone_is_at_nord_pool_alone() -> None:
    """So Nord Pool is never the only choice, and never preselected."""
    for zone in ZONES:
        assert ElectricityPricesExchangeProvider.preselect([zone]) != ["nord_pool"], zone
