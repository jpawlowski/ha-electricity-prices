"""Exchange prices of Nord Pool in the form every price source delivers."""

from datetime import datetime, timedelta
from typing import TYPE_CHECKING, Any, ClassVar, override

from custom_components.electricity_prices.api.account import ElectricityPricesAccount, ElectricityPricesHome
from custom_components.electricity_prices.api.exceptions import (
    ElectricityPricesApiClientError,
    ElectricityPricesApiClientPermissionError,
    ElectricityPricesApiClientRateLimitError,
    ElectricityPricesApiClientTransientError,
)
from custom_components.electricity_prices.api.exchange_price import async_to_intervals
from custom_components.electricity_prices.api.exchange_rate import ElectricityPricesExchangeRates
from custom_components.electricity_prices.api.interval import ElectricityPricesInterval
from custom_components.electricity_prices.api.price_basis import ElectricityPricesPriceBasis
from custom_components.electricity_prices.api.provider import ElectricityPricesProvider
from custom_components.electricity_prices.api.source_profile import (
    ElectricityPricesReservation,
    ElectricityPricesSourceProfile,
)
from custom_components.electricity_prices.api.zones import ZONES

from .client import AREAS, MARKET_TIMEZONE, async_get_nord_pool_prices

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping

    import aiohttp

# How long to leave Nord Pool alone after it refused a request
PAUSE_AFTER_REFUSAL = timedelta(hours=1)


class ElectricityPricesNordPoolProvider(ElectricityPricesProvider):
    """Day-ahead prices of the electricity exchange Nord Pool, net and without any fee."""

    key = "nord_pool"
    name = "Nord Pool"
    url = "https://data.nordpoolgroup.com"
    offers_zones = True
    market_timezone = MARKET_TIMEZONE.key
    states_levels = False
    requires_confirmation = True
    home_details = frozenset({"price_area_code"})
    profile = ElectricityPricesSourceProfile(
        zones=frozenset(AREAS),
        reservations=frozenset({ElectricityPricesReservation.TERMS, ElectricityPricesReservation.UNTESTED}),
    )

    # For all instances: a refusal also counts for the next attempt to set up, which makes a new one
    _paused_until: ClassVar[datetime | None] = None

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
        self._session = session
        self._user_agent = user_agent
        self._now = now
        self._rates = ElectricityPricesExchangeRates(session, user_agent)

    @override
    async def async_get_account(self) -> ElectricityPricesAccount:
        """Return the zones, which are known without asking anybody."""
        return ElectricityPricesAccount(id="public", name="", homes=tuple(ZONES[code].as_home() for code in AREAS))

    @override
    async def async_get_prices(
        self, home: ElectricityPricesHome, start: datetime, end: datetime
    ) -> list[ElectricityPricesInterval]:
        """Return the prices between start and end, in the currency of the zone."""
        if start >= end:
            msg = f"Invalid time range: start ({start}) must be before end ({end})"
            raise ElectricityPricesApiClientError(msg)
        if home.id not in AREAS:
            msg = f"Unknown bidding zone: {home.id}"
            raise ElectricityPricesApiClientError(msg)
        zone = ZONES[home.id]
        try:
            spot = await async_get_nord_pool_prices(
                self._session, self._user_agent, zone, start, end, before_request=self._check_pause
            )
        except (ElectricityPricesApiClientPermissionError, ElectricityPricesApiClientRateLimitError) as error:
            pause = PAUSE_AFTER_REFUSAL
            if isinstance(error, ElectricityPricesApiClientRateLimitError) and error.retry_after:
                pause = timedelta(seconds=error.retry_after)
            self._pause_until(self._now() + pause)
            raise
        return await async_to_intervals(spot, zone, self._rates, currency=zone.currency)

    @classmethod
    def _pause_until(cls, moment: datetime) -> None:
        """Leave Nord Pool alone until a moment."""
        cls._paused_until = moment

    def _check_pause(self) -> None:
        """Raise while Nord Pool is to be left alone."""
        if self._paused_until is not None and self._now() < self._paused_until:
            msg = f"Nord Pool refused a request, leaving it alone until {self._paused_until.isoformat()}"
            raise ElectricityPricesApiClientTransientError(msg)
