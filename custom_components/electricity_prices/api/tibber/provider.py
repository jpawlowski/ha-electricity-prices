"""Tibber's answers in the form every price source delivers."""

import base64
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any, override

from custom_components.electricity_prices.api.exceptions import ElectricityPricesApiClientError
from custom_components.electricity_prices.api.provider import (
    ElectricityPricesAccount,
    ElectricityPricesChannel,
    ElectricityPricesProvider,
)
from custom_components.electricity_prices.logic.interval import QUARTER_HOUR, ElectricityPricesInterval
from custom_components.electricity_prices.logic.subscription import PHASE_ENDED, get_subscription_phase

from .client import ElectricityPricesTibberClient

if TYPE_CHECKING:
    import aiohttp


class ElectricityPricesTibberProvider(ElectricityPricesProvider):
    """Prices of a Tibber contract, all taxes and fees included, with Tibber's own price level."""

    key = "tibber"
    name = "Tibber"
    attribution = "Data provided by Tibber"

    def __init__(self, session: aiohttp.ClientSession, access_token: str, user_agent: str) -> None:
        """Set up the client for one access token."""
        self._client = ElectricityPricesTibberClient(session, access_token, user_agent)

    @override
    async def async_get_account(self) -> ElectricityPricesAccount:
        viewer = await self._client.async_get_account()
        user_id = viewer.get("userId")
        if not user_id:
            msg = "Tibber answered without an account ID"
            raise ElectricityPricesApiClientError(msg)
        return ElectricityPricesAccount(
            id=user_id,
            channels=tuple(_parse_home(home) for home in viewer.get("homes") or []),
        )

    @override
    async def async_get_prices(
        self, channel_id: str, start: datetime, end: datetime
    ) -> list[ElectricityPricesInterval]:
        count = (end.astimezone(UTC) - start.astimezone(UTC)) // QUARTER_HOUR
        viewer = await self._client.async_get_prices(channel_id, _encode_cursor(start), count)
        home = viewer.get("home")
        if not home:
            msg = "Tibber does not know this home"
            raise ElectricityPricesApiClientError(msg)

        subscription = home.get("currentSubscription") or {}
        price_range = subscription.get("priceInfoRange") or {}
        price_info = subscription.get("priceInfo") or {}
        nodes = [
            *(edge.get("node") for edge in price_range.get("edges") or []),
            *(price_info.get("today") or []),
            *(price_info.get("tomorrow") or []),
        ]
        # Both parts of the answer can hold the same quarter hour.
        by_start = {interval.start: interval for node in nodes if node and (interval := _parse_price(node)) is not None}
        return [by_start[moment] for moment in sorted(by_start) if start <= moment < end]


def _encode_cursor(moment: datetime) -> str:
    """Return the cursor Tibber's price range starts after."""
    return base64.b64encode(moment.isoformat().encode()).decode()


def _parse_home(home: dict[str, Any]) -> ElectricityPricesChannel:
    """Translate one home; its contract decides whether it has prices."""
    address = home.get("address") or {}
    street, city = (address.get("address1") or "").strip(), (address.get("city") or "").strip()
    subscription = home.get("currentSubscription")
    return ElectricityPricesChannel(
        id=home["id"],
        name=(home.get("appNickname") or "").strip() or ", ".join(filter(None, (street, city.title()))) or "Tibber",
        timezone=home.get("timeZone") or None,
        has_prices=_has_contract(subscription)
        and get_subscription_phase(subscription, datetime.now(UTC)) != PHASE_ENDED,
    )


def _has_contract(subscription: dict[str, Any] | None) -> bool:
    """Return whether a contract exists; before it starts, Tibber may leave out its status."""
    return bool(subscription and (subscription.get("status") or subscription.get("validFrom")))


def _parse_price(node: dict[str, Any]) -> ElectricityPricesInterval | None:
    """Translate one price, or return None for a quarter hour Tibber lists without one."""
    if node.get("total") is None or not node.get("startsAt"):
        return None
    start = datetime.fromisoformat(node["startsAt"]).astimezone(UTC)
    return ElectricityPricesInterval(
        start=start,
        end=start + QUARTER_HOUR,
        total=float(node["total"]),
        currency=node["currency"],
        energy=node.get("energy"),
        tax=node.get("tax"),
        provider_level=node.get("level"),
    )
