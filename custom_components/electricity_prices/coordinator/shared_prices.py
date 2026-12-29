"""
The prices of a price zone, fetched once for every home and time-travel view in it.

Each of them has an interval pool of its own, and each pool asks for what it lacks. For a source with price zones the
answer only depends on the zone, so the pools share one of these instead of asking the source themselves. Kept in
memory only, for the config entry it belongs to.

A request is taken apart into whole days in the time zone of the zone: the ranges differ from home to home (history,
what a pool already has), the days do not. Every source with zones asks its server for whole days anyway.
"""

import asyncio
from datetime import date, datetime, time, timedelta
from typing import TYPE_CHECKING, NamedTuple
from zoneinfo import ZoneInfo

from homeassistant.util import dt as dt_util

if TYPE_CHECKING:
    from collections.abc import Callable, Coroutine

    from custom_components.electricity_prices.api import (
        ElectricityPricesAccount,
        ElectricityPricesHome,
        ElectricityPricesInterval,
        ElectricityPricesProvider,
    )

# Far longer than the homes and views of an entry take to update one after another, and shorter than the 15 minutes
# after which each of them asks again
REUSE = timedelta(minutes=10)
# A day without all of its prices, such as tomorrow before the auction, may have them any moment
REUSE_INCOMPLETE = timedelta(minutes=2)

# A service action can ask for months, which must not stay in memory
MAX_DAYS_KEPT = 32


class _Day(NamedTuple):
    """What a source sent for one day of a zone, and until when that answer is reused."""

    intervals: tuple[ElectricityPricesInterval, ...]
    expires: datetime


type _Days = dict[date, tuple[ElectricityPricesInterval, ...]]
type _Key = tuple[str, date]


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
        self._account: tuple[ElectricityPricesAccount, datetime] | None = None
        self._account_lock = asyncio.Lock()

    async def async_get_account(self) -> ElectricityPricesAccount:
        """Return the zones. Some sources ask their server to check the credentials, so this is reused as well."""
        async with self._account_lock:
            if self._account is None or dt_util.utcnow() >= self._account[1]:
                account = await self._provider.async_get_account()
                self._account = (account, dt_util.utcnow() + REUSE)
            return self._account[0]

    async def async_get_prices(
        self, home: ElectricityPricesHome, start: datetime, end: datetime
    ) -> list[ElectricityPricesInterval]:
        """Return the prices of the zone for every day the range touches, as `ElectricityPricesProvider` does."""
        if start >= end or home.timezone is None:
            return await self._provider.async_get_prices(home, start, end)
        zone = ZoneInfo(home.timezone)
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
        for task, wanted in waiting.items():
            # Shielded: a caller that goes away must not take the request from the others
            answer = await asyncio.shield(task)
            found.update({day: answer[day] for day in wanted})

        return [interval for day in days for interval in found[day]]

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
        intervals = await self._provider.async_get_prices(
            home, _midnight(days[0], zone), _midnight(days[-1] + timedelta(days=1), zone)
        )
        by_day: dict[date, list[ElectricityPricesInterval]] = {day: [] for day in days}
        for interval in intervals:
            if (day := interval.start.astimezone(zone).date()) in by_day:
                by_day[day].append(interval)

        now = dt_util.utcnow()
        answer: _Days = {}
        for day, prices in by_day.items():
            answer[day] = tuple(prices)
            self._days.pop((home.id, day), None)
            reuse = REUSE if _covers(prices, day, zone) else REUSE_INCOMPLETE
            self._days[home.id, day] = _Day(answer[day], now + reuse)
        while len(self._days) > MAX_DAYS_KEPT:
            del self._days[next(iter(self._days))]
        return answer


def _midnight(day: date, zone: ZoneInfo) -> datetime:
    """Return where a day begins."""
    return datetime.combine(day, time(), zone)


def _covers(intervals: list[ElectricityPricesInterval], day: date, zone: ZoneInfo) -> bool:
    """Return whether the prices fill the whole day, which has 23 or 25 hours when the clocks change."""
    length = _midnight(day + timedelta(days=1), zone).timestamp() - _midnight(day, zone).timestamp()
    return sum(each.end.timestamp() - each.start.timestamp() for each in intervals) >= length
