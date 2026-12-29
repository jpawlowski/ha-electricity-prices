"""ENTSO-E as a service of exchange prices."""

from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any, ClassVar, override

from custom_components.electricity_prices.api.exceptions import ElectricityPricesApiClientError
from custom_components.electricity_prices.api.exchange_price import async_to_intervals
from custom_components.electricity_prices.api.exchange_rate import ElectricityPricesExchangeRates
from custom_components.electricity_prices.api.exchange_service import ElectricityPricesExchangeService
from custom_components.electricity_prices.api.interval import ElectricityPricesInterval
from custom_components.electricity_prices.api.provider import ElectricityPricesCredentialField
from custom_components.electricity_prices.api.source_profile import (
    ElectricityPricesReservation,
    ElectricityPricesSourceProfile,
)

from .client import AREAS, async_get_entsoe_prices

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping

    import aiohttp

    from custom_components.electricity_prices.api.exchange_price import ElectricityPricesZone

CONF_SECURITY_TOKEN = "security_token"


class ElectricityPricesEntsoeService(ElectricityPricesExchangeService):
    """Day-ahead prices for nearly all of Europe, with a token of one's own."""

    key = "entsoe"
    name = "ENTSO-E"
    credentials = (ElectricityPricesCredentialField(key=CONF_SECURITY_TOKEN, secret=True),)
    setup_placeholders: ClassVar[Mapping[str, str]] = {
        "entsoe_url": "https://transparency.entsoe.eu",
        "entsoe_mail": "transparency@entsoe.eu",
    }
    data_credit = "ENTSO-E Transparency Platform"
    profile = ElectricityPricesSourceProfile(
        zones=frozenset(AREAS), reservations=frozenset({ElectricityPricesReservation.UNTESTED})
    )

    @override
    def __init__(
        self,
        credentials: Mapping[str, Any],
        *,
        session: aiohttp.ClientSession,
        user_agent: str,
        now: Callable[[], datetime],
    ) -> None:
        self._token = str(credentials[CONF_SECURITY_TOKEN]).strip()
        self._session = session
        self._user_agent = user_agent
        self._now = now
        self._rates = ElectricityPricesExchangeRates(session, user_agent)

    @override
    async def async_get_prices(
        self, zone: ElectricityPricesZone, start: datetime, end: datetime
    ) -> list[ElectricityPricesInterval]:
        """Return the prices between start and end, converted to the currency of the zone."""
        # Two times of one zone are compared by the clock on the wall, which repeats an hour in autumn
        start, end = start.astimezone(UTC), end.astimezone(UTC)
        if start >= end:
            msg = f"Invalid time range: start ({start}) must be before end ({end})"
            raise ElectricityPricesApiClientError(msg)
        spot = await async_get_entsoe_prices(self._session, self._user_agent, self._token, zone, start, end)
        result = []
        for currency, prices in spot.items():
            result += await async_to_intervals(prices, zone, self._rates, currency=currency)
        return sorted(result, key=lambda interval: interval.start)
