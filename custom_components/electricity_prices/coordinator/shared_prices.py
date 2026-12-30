"""
The prices of a price zone, fetched once for every home and time-travel view in it.

Each of them has an interval pool of its own, and each pool asks for what it lacks. For a source with price zones the
answer only depends on the zone, so the pools share one of these instead of asking the source themselves. Kept in
memory only, for the config entry it belongs to.

A request is taken apart into whole days, as the source counts them (`market_timezone`, else those of the zone): the
ranges differ from home to home (history, what a pool already has), the days do not. Every source with zones asks its
server for whole days anyway. What a source left out of an answer is its own business: only it knows where else to ask.
"""

import asyncio
from datetime import date, datetime, time, timedelta
from typing import TYPE_CHECKING, NamedTuple
from zoneinfo import ZoneInfo

from custom_components.electricity_prices.api import ElectricityPricesApiClientError, with_delivered
from custom_components.electricity_prices.coordinator.time_service import get_market_day_end
from homeassistant.util import dt as dt_util

if TYPE_CHECKING:
    from collections.abc import Callable, Coroutine

    from custom_components.electricity_prices.api import (
        ElectricityPricesAccount,
        ElectricityPricesHome,
        ElectricityPricesInterval,
        ElectricityPricesProvider,
    )

# When the day-ahead auction closes. From then on tomorrow's prices can appear any moment
MARKET_TIMEZONE = ZoneInfo("Europe/Brussels")
AUCTION_CLOSES = time(12)
# From then on a missing tomorrow is overdue
PUBLISHED_BY = time(14)

# Far longer than the homes and views of an entry take to update one after another, and shorter than the 15 minutes
# after which each of them asks again
REUSE = timedelta(minutes=10)
# A day without all of its prices may get the rest later, and a gap that stays must not cost a request at every call.
# An empty tomorrow after the auction is not kept at all: a home that was handed it would only ask again 15 minutes later
REUSE_INCOMPLETE = timedelta(minutes=2)

# A service action can ask for months, which must not stay in memory
MAX_DAYS_KEPT = 32


class _Day(NamedTuple):
    """What a source sent for one day of a zone, and until when that answer is reused."""

    intervals: tuple[ElectricityPricesInterval, ...]
    expires: datetime


type _Days = dict[date, tuple[ElectricityPricesInterval, ...]]
type _Key = tuple[str, date]


class ElectricityPricesReusedPrices(list["ElectricityPricesInterval"]):
    """Prices that no request was made for: they were here already, or another caller's request brought them."""


class ElectricityPricesSharedPrices:
    """
    Ask a price source with zones once for what several pools and coordinators want to know.

    Requests at the same time wait for the one that is running, also for its failure. A failure is not kept: the next
    request asks again, and the source decides itself whether it pauses.
    """

    def __init__(
        self,
        provider: ElectricityPricesProvider,
        create_task: Callable[[Coroutine[None, None, _Days]], asyncio.Task[_Days]],
    ) -> None:
        """
        Start with nothing fetched.

        Args:
            provider: The price source to ask.
            create_task: Starts a request, which outlives a caller that is cancelled while others wait for it.

        """
        self._provider = provider
        self._create_task = create_task
        self._days: dict[_Key, _Day] = {}
        self._running: dict[_Key, asyncio.Task[_Days]] = {}

    async def async_get_account(self) -> ElectricityPricesAccount:
        """
        Return the zones, from the source every time.

        Some sources check the credentials with this, and a check must not be answered from memory.
        """
        return await self._provider.async_get_account()

    async def async_price_varies(self, home: ElectricityPricesHome) -> bool | None:
        """Return what the source says of the home."""
        return await self._provider.async_price_varies(home)

    async def async_get_prices(
        self, home: ElectricityPricesHome, start: datetime, end: datetime
    ) -> list[ElectricityPricesInterval]:
        """
        Return the prices of the zone for every day the range touches, as `ElectricityPricesProvider` does.

        Returns:
            `ElectricityPricesReusedPrices` if this call made no request of its own.

        """
        # As moments, as in the pool: on the night the clocks go back, a later time can look earlier
        if start.timestamp() >= end.timestamp() or home.timezone is None:
            return await self._provider.async_get_prices(home, start, end)
        zone = ZoneInfo(self._provider.market_timezone or home.timezone)
        first = start.astimezone(zone).date()
        last = (end - timedelta(microseconds=1)).astimezone(zone).date()
        days = [first + timedelta(days=offset) for offset in range((last - first).days + 1)]

        now = dt_util.utcnow()
        self._days = {key: day for key, day in self._days.items() if day.expires > now}

        found: _Days = {}
        waiting: dict[asyncio.Task[_Days], list[date]] = {}
        missing: list[list[date]] = []
        for day in days:
            key = (home.id, day)
            if kept := self._days.get(key):
                found[day] = kept.intervals
            elif (task := self._running.get(key)) and not task.done():
                waiting.setdefault(task, []).append(day)
            elif missing and missing[-1][-1] == day - timedelta(days=1):
                missing[-1].append(day)
            else:
                missing.append([day])

        for run in missing:
            waiting[self._start(home, zone, run)] = run
        failure: ElectricityPricesApiClientError | None = None
        failed: list[date] = []
        for task, wanted in waiting.items():
            try:
                # Shielded: a caller that goes away must not take the request from the others
                answer = await asyncio.shield(task)
            except ElectricityPricesApiClientError as error:
                if error.delivered is None:
                    raise
                failure, answer = error, _by_day(error.delivered, zone, wanted)
                failed += wanted
            found.update({day: answer[day] for day in wanted})

        prices = [interval for day in days for interval in found[day]]
        # A request another caller started can fail for days this one did not ask for
        if failure and not all(_covers(found[day], day, zone) for day in failed):
            raise with_delivered(failure, prices)
        return prices if missing else ElectricityPricesReusedPrices(prices)

    def _start(self, home: ElectricityPricesHome, zone: ZoneInfo, days: list[date]) -> asyncio.Task[_Days]:
        """Start the request for a run of days and note that it is running."""
        task = self._create_task(self._async_fetch(home, zone, days))
        keys = [(home.id, day) for day in days]
        self._running.update(dict.fromkeys(keys, task))

        def forget(done: asyncio.Task[_Days]) -> None:
            for key in keys:
                if self._running.get(key) is done:
                    del self._running[key]
            if not done.cancelled():
                # Read it, in case every caller went away meanwhile
                done.exception()

        task.add_done_callback(forget)
        return task

    async def _async_fetch(self, home: ElectricityPricesHome, zone: ZoneInfo, days: list[date]) -> _Days:
        """Ask the source for a run of days and keep what it sent."""
        try:
            intervals = await self._provider.async_get_prices(
                home, _midnight(days[0], zone), _midnight(days[-1] + timedelta(days=1), zone)
            )
        except ElectricityPricesApiClientError as error:
            # Only whole days are reused: the next caller must hear of the missing ones as well
            for day, prices in _by_day(error.delivered or [], zone, days).items():
                if _covers(prices, day, zone):
                    self._keep(home.id, day, zone, prices)
            raise
        answer = _by_day(intervals, zone, days)
        for day, prices in answer.items():
            self._keep(home.id, day, zone, prices)
        return answer

    def _keep(self, home_id: str, day: date, zone: ZoneInfo, intervals: tuple[ElectricityPricesInterval, ...]) -> None:
        """Note what there is for a day, for as long as it can be reused."""
        now = dt_util.utcnow()
        self._days.pop((home_id, day), None)
        if _covers(intervals, day, zone):
            self._days[home_id, day] = _Day(intervals, now + REUSE)
        elif not (_is_auctioned(now) and _midnight(day, zone) > now):
            self._days[home_id, day] = _Day(intervals, now + REUSE_INCOMPLETE)
        while len(self._days) > MAX_DAYS_KEPT:
            del self._days[next(iter(self._days))]


def _by_day(intervals: list[ElectricityPricesInterval], zone: ZoneInfo, days: list[date]) -> _Days:
    """Return the prices of each of the days."""
    result: dict[date, list[ElectricityPricesInterval]] = {day: [] for day in days}
    for interval in intervals:
        if (day := interval.start.astimezone(zone).date()) in result:
            result[day].append(interval)
    return {day: tuple(prices) for day, prices in result.items()}


def _is_auctioned(now: datetime) -> bool:
    """Return whether today's auction has closed, so that tomorrow's prices may be there."""
    local = now.astimezone(MARKET_TIMEZONE)
    return local >= datetime.combine(local.date(), AUCTION_CLOSES, MARKET_TIMEZONE)


def publishable_end(zone: ZoneInfo, now: datetime) -> datetime:
    """
    Return the last moment there can be prices for: the end of tomorrow once today's auction has closed, else of today.

    Args:
        zone: The time zone of the home.
        now: The real time, not that of a time-travel view.

    """
    market = now.astimezone(MARKET_TIMEZONE).date() + timedelta(days=1 if _is_auctioned(now) else 0)
    # A home east of the market has its next day before that of the market begins
    last = max(market, now.astimezone(zone).date())
    return get_market_day_end(_midnight(last + timedelta(days=1), zone))


def _midnight(day: date, zone: ZoneInfo) -> datetime:
    """Return where a day begins."""
    return datetime.combine(day, time(), zone)


def _covers(intervals: tuple[ElectricityPricesInterval, ...], day: date, zone: ZoneInfo) -> bool:
    """Return whether the prices fill the whole day, which has 23 or 25 hours when the clocks change."""
    length = _midnight(day + timedelta(days=1), zone).timestamp() - _midnight(day, zone).timestamp()
    return sum(each.end.timestamp() - each.start.timestamp() for each in intervals) >= length
