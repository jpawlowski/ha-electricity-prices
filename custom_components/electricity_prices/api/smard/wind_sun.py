"""
How much of the electricity consumption wind and sun are expected to cover, from the forecasts of SMARD.

SMARD publishes a forecast of the generation from wind and photovoltaics and one of the consumption, both per quarter
hour. The measured values come hours late and are not used.

When the forecasts are published and revised is not documented. The deadline of the EU transparency rules for wind and
sun, 18:00 on the day before, is assumed to be the latest.
"""

from datetime import UTC, datetime, time, timedelta
from typing import TYPE_CHECKING
from zoneinfo import ZoneInfo

from .client import ElectricityPricesSmardClient, ElectricityPricesSmardSeries

if TYPE_CHECKING:
    from collections.abc import Callable

    import aiohttp

WIND_SUN_REGIONS = ("DE", "AT")
"""The countries whose forecasts SMARD publishes and that the integration offers."""

WIND_SUN_CREDIT = "Bundesnetzagentur | SMARD.de (CC BY 4.0)"

FORECAST_ZONE = ZoneInfo("Europe/Berlin")

_WIND_AND_SUN = 5097
_CONSUMPTION = 411
_PUBLISHED_AT = time(18)
_QUARTER_HOUR = timedelta(minutes=15)


class ElectricityPricesWindSunSource:
    """Read the share of wind and sun in the expected consumption of a country."""

    def __init__(self, session: aiohttp.ClientSession, user_agent: str, now: Callable[[], datetime]) -> None:
        """Start with nothing kept."""
        self._client = ElectricityPricesSmardClient(session, user_agent, now)

    @property
    def jitter(self) -> timedelta:
        """Return how much longer than others this instance waits for what is new."""
        return self._client.jitter

    async def async_get_shares(
        self, region: str, start: datetime, end: datetime, *, refresh_after: timedelta
    ) -> list[tuple[datetime, float]]:
        """
        Return the share in percent of every quarter hour from start to end that both forecasts have.

        Args:
            region: One of WIND_SUN_REGIONS.
            start: Where the range starts.
            end: Where it ends.
            refresh_after: From this age on a file is read again, as forecasts get revised.

        """
        generation, consumption = [
            dict(
                await self._client.async_get_values(
                    ElectricityPricesSmardSeries(each, region, "quarterhour", _QUARTER_HOUR),
                    start,
                    end,
                    due=_due,
                    refresh_after=refresh_after,
                )
            )
            for each in (_WIND_AND_SUN, _CONSUMPTION)
        ]
        # Above 100 % there is more than is used, which is no error
        return [
            (moment, value / consumption[moment] * 100)
            for moment, value in sorted(generation.items())
            if consumption.get(moment)
        ]


def _due(moment: datetime) -> datetime:
    """Return from when the forecasts of a moment can be expected."""
    day = moment.astimezone(FORECAST_ZONE).date() - timedelta(days=1)
    return datetime.combine(day, _PUBLISHED_AT, FORECAST_ZONE).astimezone(UTC)
