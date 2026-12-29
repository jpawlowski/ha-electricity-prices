"""Euro exchange rates of the European Central Bank."""

import csv
from datetime import date, timedelta
from itertools import takewhile
import math
from typing import TYPE_CHECKING

from custom_components.electricity_prices.api.exceptions import ElectricityPricesApiClientTransientError

from .http import async_get

if TYPE_CHECKING:
    import aiohttp

URL = "https://data-api.ecb.europa.eu/service/data/EXR"
REQUEST_TIMEOUT = 20
EURO = "EUR"

# There are no rates at weekends and on bank holidays; two weeks always hold one
LOOKBACK = timedelta(days=14)


class ElectricityPricesExchangeRates:
    """
    The rate that applies to a delivery day, for any day of the past and for tomorrow.

    The auction for a day is held the day before, before the bank publishes that day's rate. So the rate of a delivery
    day is the last one from before its auction. It is known when the prices arrive, and it does not depend on when they
    are fetched: the same day always converts the same way.
    """

    def __init__(self, session: aiohttp.ClientSession, user_agent: str) -> None:
        """Start without any rate."""
        self._session = session
        self._user_agent = user_agent
        self._rates: dict[str, dict[date, float]] = {}
        self._covered: dict[str, tuple[date, date]] = {}

    async def async_get_rates(self, currency: str, first: date, last: date) -> dict[date, float]:
        """
        Return how much of the currency one euro costs, for each delivery day from first to last.

        Raises:
            ElectricityPricesApiClientTransientError: If the bank does not answer, or has no rate for a day.

        """
        days = [first + timedelta(days=offset) for offset in range((last - first).days + 1)]
        if currency == EURO:
            return dict.fromkeys(days, 1.0)

        await self._async_ensure(currency, first - LOOKBACK, _last_rate_day(last))
        published = sorted(self._rates[currency].items())
        result: dict[date, float] = {}
        for day in days:
            earlier = list(takewhile(lambda rate, limit=_last_rate_day(day): rate[0] <= limit, published))
            if not earlier:
                msg = f"No exchange rate for {currency} on {day.isoformat()}"
                raise ElectricityPricesApiClientTransientError(msg)
            result[day] = earlier[-1][1]
        return result

    async def _async_ensure(self, currency: str, start: date, end: date) -> None:
        """Fetch the rates of a range unless they are there already."""
        if covered := self._covered.get(currency):
            if covered[0] <= start and end <= covered[1]:
                return
            start, end = min(start, covered[0]), max(end, covered[1])
        body = await async_get(
            self._session,
            f"{URL}/D.{currency}.EUR.SP00.A",
            user_agent=self._user_agent,
            timeout=REQUEST_TIMEOUT,
            params={
                "startPeriod": start.isoformat(),
                "endPeriod": end.isoformat(),
                "format": "csvdata",
                "detail": "dataonly",
            },
        )
        rates = parse_rates(body)
        if not rates:
            # The range is never shorter than the lookback, so the answer is wrong; an older rate must not stand in
            msg = f"No exchange rate for {currency} from {start.isoformat()} to {end.isoformat()}"
            raise ElectricityPricesApiClientTransientError(msg)
        self._rates[currency] = rates
        self._covered[currency] = (start, end)


def parse_rates(body: str) -> dict[date, float]:
    """Translate the CSV answer; a day without a rate is left out."""
    try:
        rates = {
            date.fromisoformat(row["TIME_PERIOD"]): float(row["OBS_VALUE"] or "nan")
            for row in csv.DictReader(body.splitlines())
        }
    except (KeyError, TypeError, ValueError) as error:
        msg = f"The European Central Bank sent an answer in an unknown form: {error!r}"
        raise ElectricityPricesApiClientTransientError(msg) from error
    return {day: rate for day, rate in rates.items() if math.isfinite(rate) and rate > 0}


def _last_rate_day(delivery_day: date) -> date:
    """Return the day before the auction of a delivery day."""
    return delivery_day - timedelta(days=2)
