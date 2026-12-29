"""The grid fees by time of day that apply on each day, asked for as rarely as their validity allows."""

from datetime import date, datetime, timedelta
from itertools import pairwise
import logging
from typing import TYPE_CHECKING

from custom_components.electricity_prices.api.exceptions import ElectricityPricesApiClientTransientError

from .tariff import STANDARD, ElectricityPricesOctopusGridFee, day_of, parse_grid_fees

if TYPE_CHECKING:
    from collections.abc import Callable

    from .client import ElectricityPricesOctopusGermanyClient

_LOGGER = logging.getLogger(__name__)

ONE_DAY = timedelta(days=1)
PAUSE_AFTER_REFUSAL = timedelta(hours=1)
MAX_ANSWERS = 64

type GridFees = tuple[ElectricityPricesOctopusGridFee, ...]
type _Place = tuple[str, str]
"""Account number and code of the grid operator."""


class ElectricityPricesOctopusGridFees:
    """
    The answers of the grid fee server, each for the day it was asked about.

    An answer says nothing about other days: a fee without an end is replaced one day, and a customer can leave the module.
    """

    def __init__(self, client: ElectricityPricesOctopusGermanyClient, now: Callable[[], datetime]) -> None:
        """Start without any answer."""
        self._client = client
        self._now = now
        self._answers: dict[_Place, dict[date, GridFees]] = {}
        self._refused_until: dict[_Place, datetime] = {}

    async def async_get(self, place: _Place, start: datetime, end: datetime) -> dict[date, GridFees]:
        """
        Return the fees of every day in a range.

        Asks about the first and the last day and every start of a month, when fees usually change. Where two of these
        neighbours agree, so do the days between them. Otherwise the change is narrowed down.

        Raises:
            ElectricityPricesApiClientTransientError: If the fees of a day are not known. A price that may lack a part
                would stay in the interval pool.

        """
        first, last = day_of(start), day_of(end - timedelta(microseconds=1))
        result: dict[date, GridFees] = {}
        days = (first + ONE_DAY * step for step in range((last - first).days + 1))
        asked = [day for day in days if day in (first, last) or day.day == 1]
        open_ranges = list(pairwise(asked)) or [(first, last)]
        while open_ranges:
            low, high = open_ranges.pop()
            for day in (low, high):
                if day not in result:
                    result[day] = await self._async_get_day(place, day)
            if result[low] == result[high]:
                result |= {low + ONE_DAY * step: result[low] for step in range((high - low).days)}
            elif high - low > ONE_DAY:
                middle = low + (high - low) // 2
                open_ranges += [(low, middle), (middle, high)]
        return result

    async def _async_get_day(self, place: _Place, day: date) -> GridFees:
        """Return the fees of one day."""
        answers = self._answers.setdefault(place, {})
        if day in answers:
            return answers[day]
        if (until := self._refused_until.get(place)) and self._now() < until:
            return _without_answer(answers, day)
        try:
            nodes = await self._client.async_get_grid_fees(*place, day.isoformat())
        except ElectricityPricesApiClientTransientError as error:
            if (known := _last_answer_covering(answers, day)) is None:
                raise
            _LOGGER.info("The grid fees of Octopus are not available, using the last ones: %s", error)
            return known
        if nodes is None:
            self._refused_until[place] = self._now() + PAUSE_AFTER_REFUSAL
            return _without_answer(answers, day)
        try:
            answers[day] = tuple(parse_grid_fees(nodes))
        except (AttributeError, KeyError, TypeError, ValueError) as error:
            msg = f"Octopus sent grid fees in an unknown form: {type(error).__name__}"
            raise ElectricityPricesApiClientTransientError(msg) from error
        if len(answers) > MAX_ANSWERS:
            del answers[next(iter(answers))]
        return answers[day]


def _without_answer(answers: dict[date, GridFees], day: date) -> GridFees:
    """
    Return the fees of a day the server refuses to talk about.

    It must not stop the prices of everybody it does not answer. A home that is known to have such fees waits instead.
    """
    if (known := _last_answer_covering(answers, day)) is not None:
        return known
    if any(answers.values()):
        msg = f"Octopus does not say which grid fees apply on {day.isoformat()}"
        raise ElectricityPricesApiClientTransientError(msg)
    return ()


def _last_answer_covering(answers: dict[date, GridFees], day: date) -> GridFees | None:
    """Return the last answer from before a day that still says something about it."""
    before = max((known for known in answers if known < day), default=None)
    if before is None:
        return None
    fees = answers[before]
    return fees if not fees or any(fee.kind == STANDARD and fee.valid_on(day) for fee in fees) else None
