"""
The files of SMARD, the market data portal of the German Federal Network Agency.

It serves the files its own website reads: for every series, one per week and an index of the weeks. A series is told by
its filter, its region and its resolution. They are quick and reliable, but undocumented.

A file is asked for once and kept: what it has does not change. It is asked for again only when a value in the wanted
range is missing and due, not more often than every few minutes, and each instance waits a little longer than the
moment the value is due, so that not everybody asks at once.
"""

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from itertools import zip_longest
import json
import random
from typing import TYPE_CHECKING

from custom_components.electricity_prices.api.exceptions import ElectricityPricesApiClientTransientError
from custom_components.electricity_prices.api.http import async_get

if TYPE_CHECKING:
    from collections.abc import Callable

    import aiohttp

URL = "https://www.smard.de/app/chart_data"
REQUEST_TIMEOUT = 15

# Shorter than the 15 minutes in which the integration looks again for what is missing
ASK_AGAIN_AFTER = timedelta(minutes=10)
# For a value that has been missing for a day: it may never come
ASK_AGAIN_FOR_OLD_AFTER = timedelta(hours=6)
MAX_JITTER_SECONDS = 600
FILES_KEPT = 16
WEEK = timedelta(days=7)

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

    async def async_get_values(
        self,
        series: ElectricityPricesSmardSeries,
        start: datetime,
        end: datetime,
        *,
        due: Callable[[datetime], datetime],
    ) -> list[tuple[datetime, float]]:
        """
        Return the values of a series from start (inclusive) to end (exclusive), in the order of time.

        Args:
            series: The series to read.
            start: Where the range starts, in any time zone.
            end: Where it ends.
            due: Returns from when the value of a moment can be expected.

        """
        start, end = start.astimezone(UTC), end.astimezone(UTC)
        weeks = await self._async_get_weeks(series, end, due)
        result: list[tuple[datetime, float]] = []
        for week, following in zip_longest(weeks, weeks[1:]):
            if week >= end or (following is not None and following <= start):
                continue
            first, last = max(start, week), min(end, following or week + WEEK)
            values = await self._async_get_file(series, week, first, last, due)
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
            elif end <= (following := weeks[-1] + WEEK) or not self._is_worth_asking(asked, following, due):
                return weeks
        body = await self._async_get_body(series, f"index_{series.resolution}")
        try:
            weeks = sorted(_moment(each) for each in json.loads(body)["timestamps"])
        except (KeyError, TypeError, ValueError) as error:
            raise _unreadable(error) from error
        self._indexes[series] = (self._now(), weeks)
        return weeks

    async def _async_get_file(
        self,
        series: ElectricityPricesSmardSeries,
        week: datetime,
        first: datetime,
        last: datetime,
        due: Callable[[datetime], datetime],
    ) -> Values:
        """Return the file of a week, from memory unless a value between first and last is missing and due."""
        if kept := self._files.get((series, week)):
            asked, values = kept
            missing = _first_missing(values, first, last, series.step)
            if missing is None or not self._is_worth_asking(asked, missing, due):
                return values
        name = f"{series.filter}_{series.region}_{series.resolution}_{int(week.timestamp() * 1000)}"
        body = await self._async_get_body(series, name)
        try:
            values = {
                _moment(milliseconds): None if value is None else float(value)
                for milliseconds, value in json.loads(body)["series"]
            }
        except (KeyError, TypeError, ValueError) as error:
            raise _unreadable(error) from error
        self._files.pop((series, week), None)
        self._files[series, week] = (self._now(), values)
        while len(self._files) > FILES_KEPT:
            del self._files[next(iter(self._files))]
        return values

    def _is_worth_asking(self, asked: datetime, missing: datetime, due: Callable[[datetime], datetime]) -> bool:
        """Return whether a value that was missing when last asked may be there now."""
        now = self._now()
        expected = due(missing) + self.jitter
        wait = ASK_AGAIN_FOR_OLD_AFTER if now - expected > timedelta(days=1) else ASK_AGAIN_AFTER
        return now >= expected and now - asked >= wait

    async def _async_get_body(self, series: ElectricityPricesSmardSeries, name: str) -> str:
        return await async_get(
            self._session,
            f"{URL}/{series.filter}/{series.region}/{name}.json",
            user_agent=self._user_agent,
            timeout=REQUEST_TIMEOUT,
        )


def _first_missing(values: Values, first: datetime, last: datetime, step: timedelta) -> datetime | None:
    """Return the first moment of a range without a value, or None if none lacks one."""
    moment = first
    while moment < last:
        if values.get(moment) is None:
            return moment
        moment += step
    return None


def _moment(milliseconds: int) -> datetime:
    """Return a timestamp of SMARD as a moment in UTC."""
    return datetime.fromtimestamp(milliseconds / 1000, UTC)


def _unreadable(error: Exception) -> ElectricityPricesApiClientTransientError:
    msg = f"SMARD sent an answer in an unknown form: {error!r}"
    return ElectricityPricesApiClientTransientError(msg)
