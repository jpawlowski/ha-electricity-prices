"""
The files of SMARD, the market data portal of the German Federal Network Agency.

It serves the files its own website reads: for every series, one per week and an index of the weeks. A series is told by
its filter, its region and its resolution. They are quick and reliable, but undocumented.

A file is asked for once and kept: what it has does not change. It is asked for again only when a value in the wanted
range is missing and due, not more often than every few minutes, and each instance waits a little longer than the
moment the value is due, so that not everybody asks at once. A request that fails is not repeated at once either.
"""

from dataclasses import dataclass
from datetime import UTC, datetime, time, timedelta
from itertools import zip_longest
import json
import random
from typing import TYPE_CHECKING
from zoneinfo import ZoneInfo

from custom_components.electricity_prices.api.exceptions import (
    ElectricityPricesApiClientError,
    ElectricityPricesApiClientRateLimitError,
    ElectricityPricesApiClientTransientError,
    with_delivered,
)
from custom_components.electricity_prices.api.http import async_get

if TYPE_CHECKING:
    from collections.abc import Callable

    import aiohttp

URL = "https://www.smard.de/app/chart_data"
REQUEST_TIMEOUT = 15

# Shorter than the 15 minutes in which the integration looks again for what is missing
ASK_AGAIN_AFTER = timedelta(minutes=10)
# Where the newest value that is missing has been due for more than a day: it may never come
ASK_AGAIN_FOR_OLD_AFTER = timedelta(hours=6)
# After a failed request, doubled with every further one
RETRY_AFTER_FAILURE = timedelta(minutes=10)
RETRY_AT_LEAST_EVERY = timedelta(hours=1)
MAX_JITTER_SECONDS = 600
FILES_KEPT = 16
# The files begin on Mondays in German time, so a week in which the clocks change is an hour longer or shorter
WEEKS_ZONE = ZoneInfo("Europe/Berlin")

type Values = dict[datetime, float | None]


@dataclass(frozen=True, slots=True)
class ElectricityPricesSmardSeries:
    """One series of SMARD: what is measured, where, and how fine."""

    filter: int
    region: str
    resolution: str
    step: timedelta


class ElectricityPricesSmardClient:
    """Read series of SMARD, keeping every file for as long as it has what is asked for."""

    def __init__(self, session: aiohttp.ClientSession, user_agent: str, now: Callable[[], datetime]) -> None:
        """Start with nothing kept."""
        self._session = session
        self._user_agent = user_agent
        self._now = now
        self.jitter = timedelta(seconds=random.uniform(0, MAX_JITTER_SECONDS))
        self._indexes: dict[ElectricityPricesSmardSeries, tuple[datetime, list[datetime]]] = {}
        self._files: dict[tuple[ElectricityPricesSmardSeries, datetime], tuple[datetime, Values]] = {}
        # By file: when to try again, how often it failed in a row, and with what
        self._failures: dict[str, tuple[datetime, int, ElectricityPricesApiClientError]] = {}

    async def async_get_values(
        self,
        series: ElectricityPricesSmardSeries,
        start: datetime,
        end: datetime,
        *,
        due: Callable[[datetime], datetime],
        refresh_after: timedelta | None = None,
    ) -> list[tuple[datetime, float]]:
        """
        Return the values of a series from start (inclusive) to end (exclusive), in the order of time.

        Args:
            series: The series to read.
            start: Where the range starts, in any time zone.
            end: Where it ends.
            due: Returns from when the value of a moment can be expected.
            refresh_after: For values that get revised, such as forecasts: from this age on, a file is asked for again.

        """
        start, end = start.astimezone(UTC), end.astimezone(UTC)
        weeks = await self._async_get_weeks(series, end, due)
        result: list[tuple[datetime, float]] = []
        for week, following in zip_longest(weeks, weeks[1:]):
            if week >= end or (following is not None and following <= start):
                continue
            first, last = max(start, week), min(end, following or _week_after(week))
            values = await self._async_get_file(series, week, first, last, due, refresh_after)
            result += [
                (moment, value) for moment, value in values.items() if value is not None and start <= moment < end
            ]
        return sorted(result)

    async def _async_get_weeks(
        self, series: ElectricityPricesSmardSeries, end: datetime, due: Callable[[datetime], datetime]
    ) -> list[datetime]:
        """Return where the weekly files of a series begin; asked again once a further week is due."""
        if kept := self._indexes.get(series):
            asked, weeks = kept
            if not weeks:
                if self._now() - asked < ASK_AGAIN_AFTER:
                    return weeks
            elif end <= (following := _week_after(weeks[-1])) or not self._is_worth_asking(
                asked, self._newest_due({}, following, end, series.step, due)
            ):
                return weeks
        weeks = await self._async_get_parsed(series, f"index_{series.resolution}", _parse_weeks)
        self._indexes[series] = (self._now(), weeks)
        return weeks

    async def _async_get_file(
        self,
        series: ElectricityPricesSmardSeries,
        week: datetime,
        first: datetime,
        last: datetime,
        due: Callable[[datetime], datetime],
        refresh_after: timedelta | None,
    ) -> Values:
        """Return the file of a week, from memory unless a value between first and last is missing and due."""
        if kept := self._files.get((series, week)):
            asked, values = kept
            outdated = refresh_after is not None and self._now() - asked >= refresh_after
            if not outdated and not self._is_worth_asking(
                asked, self._newest_due(values, first, last, series.step, due)
            ):
                return values
        name = f"{series.filter}_{series.region}_{series.resolution}_{int(week.timestamp() * 1000)}"
        values = await self._async_get_parsed(series, name, _parse_values)
        self._files.pop((series, week), None)
        self._files[series, week] = (self._now(), values)
        while len(self._files) > FILES_KEPT:
            del self._files[next(iter(self._files))]
        return values

    def _newest_due(
        self, values: Values, first: datetime, last: datetime, step: timedelta, due: Callable[[datetime], datetime]
    ) -> datetime | None:
        """Return from when the newest missing value between first and last was to be there, or None if none was yet."""
        now = self._now()
        newest = None
        moment = first
        while moment < last:
            if values.get(moment) is None and (expected := due(moment) + self.jitter) <= now:
                newest = expected
            moment += step
        return newest

    def _is_worth_asking(self, asked: datetime, expected: datetime | None) -> bool:
        """Return whether a value that was missing when last asked may be there now."""
        if expected is None:
            return False
        now = self._now()
        wait = ASK_AGAIN_FOR_OLD_AFTER if now - expected > timedelta(days=1) else ASK_AGAIN_AFTER
        return now - asked >= wait

    async def _async_get_parsed[_T](
        self, series: ElectricityPricesSmardSeries, name: str, parse: Callable[[str], _T]
    ) -> _T:
        """Ask for a file and read it; after a failure, the same error stands in until it is time to try again."""
        url = f"{URL}/{series.filter}/{series.region}/{name}.json"
        failed = self._failures.get(url)
        if failed and self._now() < failed[0]:
            raise with_delivered(failed[2], None)
        try:
            body = await async_get(self._session, url, user_agent=self._user_agent, timeout=REQUEST_TIMEOUT)
            try:
                result = parse(body)
            except (KeyError, TypeError, ValueError) as error:
                msg = f"SMARD sent an answer in an unknown form: {error!r}"
                raise ElectricityPricesApiClientTransientError(msg) from error
        except ElectricityPricesApiClientError as error:
            count = failed[1] + 1 if failed else 1
            wait = min(RETRY_AFTER_FAILURE * 2 ** min(count - 1, 3), RETRY_AT_LEAST_EVERY)
            if isinstance(error, ElectricityPricesApiClientRateLimitError) and error.retry_after:
                wait = max(wait, timedelta(seconds=error.retry_after))
            self._failures[url] = (self._now() + wait, count, error)
            raise
        self._failures.pop(url, None)
        return result


def _week_after(week: datetime) -> datetime:
    """Return where the file after that of a week begins."""
    following = week.astimezone(WEEKS_ZONE).date() + timedelta(days=7)
    return datetime.combine(following, time(), WEEKS_ZONE).astimezone(UTC)


def _parse_weeks(body: str) -> list[datetime]:
    return sorted(_moment(each) for each in json.loads(body)["timestamps"])


def _parse_values(body: str) -> Values:
    return {
        _moment(milliseconds): None if value is None else float(value)
        for milliseconds, value in json.loads(body)["series"]
    }


def _moment(milliseconds: int) -> datetime:
    """Return a timestamp of SMARD as a moment in UTC."""
    return datetime.fromtimestamp(milliseconds / 1000, UTC)
