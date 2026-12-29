"""Exchange prices of ENTSO-E in the form every price source delivers."""

from datetime import datetime, timedelta
from typing import TYPE_CHECKING, Any, ClassVar, override

from custom_components.electricity_prices.api.account import ElectricityPricesAccount, ElectricityPricesHome
from custom_components.electricity_prices.api.exceptions import ElectricityPricesApiClientError
from custom_components.electricity_prices.api.exchange_price import async_to_intervals
from custom_components.electricity_prices.api.exchange_rate import ElectricityPricesExchangeRates
from custom_components.electricity_prices.api.interval import ElectricityPricesInterval
from custom_components.electricity_prices.api.price_basis import ElectricityPricesPriceBasis
from custom_components.electricity_prices.api.provider import (
    ElectricityPricesCredentialField,
    ElectricityPricesProvider,
)
from custom_components.electricity_prices.api.source_profile import (
    ElectricityPricesReservation,
    ElectricityPricesSourceProfile,
)
from custom_components.electricity_prices.api.zones import ZONES

from .client import AREAS, async_get_entsoe_prices

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping

    import aiohttp

CONF_SECURITY_TOKEN = "security_token"


class ElectricityPricesEntsoeProvider(ElectricityPricesProvider):
    """Day-ahead prices of the electricity exchange, net and without any fee, for nearly all of Europe."""

    key = "entsoe"
    name = "ENTSO-E"
    url = "https://transparency.entsoe.eu"
    credentials = (ElectricityPricesCredentialField(key=CONF_SECURITY_TOKEN, secret=True),)
    setup_placeholders: ClassVar[Mapping[str, str]] = {"entsoe_url": url, "entsoe_mail": "transparency@entsoe.eu"}
    offers_zones = True
    states_levels = False
    data_credit = "ENTSO-E Transparency Platform"
    home_details = frozenset({"price_area_code"})
    profile = ElectricityPricesSourceProfile(
        zones=frozenset(AREAS), reservations=frozenset({ElectricityPricesReservation.UNTESTED})
    )

    @override
    @classmethod
    def price_basis(cls, country: str | None) -> ElectricityPricesPriceBasis:
        """Return that the price is the bare one of the exchange."""
        return ElectricityPricesPriceBasis(has_exchange_price=True)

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
    async def async_get_account(self) -> ElectricityPricesAccount:
        """Try the token with one small request. ENTSO-E does not tell whose it is, so there is only one account."""
        now = self._now()
        await async_get_entsoe_prices(
            self._session, self._user_agent, self._token, ZONES["DE-LU"], now, now + timedelta(minutes=15)
        )
        return ElectricityPricesAccount(id="public", name="", homes=tuple(ZONES[code].as_home() for code in AREAS))

    @override
    async def async_get_prices(
        self, home: ElectricityPricesHome, start: datetime, end: datetime
    ) -> list[ElectricityPricesInterval]:
        """Return the prices between start and end, converted to the currency of the zone."""
        if start >= end:
            msg = f"Invalid time range: start ({start}) must be before end ({end})"
            raise ElectricityPricesApiClientError(msg)
        if home.id not in AREAS:
            msg = f"Unknown bidding zone: {home.id}"
            raise ElectricityPricesApiClientError(msg)
        zone = ZONES[home.id]
        spot = await async_get_entsoe_prices(self._session, self._user_agent, self._token, zone, start, end)
        result = []
        for currency, prices in spot.items():
            result += await async_to_intervals(prices, zone, self._rates, currency=currency)
        return sorted(result, key=lambda interval: interval.start)
