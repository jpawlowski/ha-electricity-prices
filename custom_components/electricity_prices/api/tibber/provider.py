"""Tibber's answers in the form every price source delivers."""

from datetime import datetime, timedelta
import logging
from typing import TYPE_CHECKING, Any, ClassVar, override
from zoneinfo import ZoneInfo

from custom_components.electricity_prices.api.account import (
    ElectricityPricesAccount,
    ElectricityPricesContract,
    ElectricityPricesContractState,
    ElectricityPricesHome,
    parse_moment,
)
from custom_components.electricity_prices.api.exceptions import ElectricityPricesApiClientError
from custom_components.electricity_prices.api.interval import ElectricityPricesInterval
from custom_components.electricity_prices.api.price_basis import (
    ALL_PARTS,
    ElectricityPricesPriceBasis,
    ElectricityPricesPricePart,
)
from custom_components.electricity_prices.api.provider import (
    ElectricityPricesCredentialField,
    ElectricityPricesProvider,
)
from custom_components.electricity_prices.api.redaction import partial_redact
from custom_components.electricity_prices.api.source_profile import ElectricityPricesSourceProfile

from .client import TIBBER_REDACT_KEYS, ElectricityPricesTibberClient, calculate_day_before_yesterday_midnight
from .helpers import is_quarter_hourly

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping

    import aiohttp

_LOGGER = logging.getLogger(__name__)
_LOGGER_DETAILS = logging.getLogger(__name__ + ".details")

CREDENTIAL_TOKEN = "access_token"

# Where each detail of a home stands in Tibber's answer, by the key of the entity that shows it
_DETAIL_PATHS: dict[str, tuple[str, ...]] = {
    "home_type": ("type",),
    "home_size": ("size",),
    "main_fuse_size": ("mainFuseSize",),
    "number_of_residents": ("numberOfResidents",),
    "primary_heating_source": ("primaryHeatingSource",),
    "has_ventilation_system": ("hasVentilationSystem",),
    "realtime_consumption_enabled": ("features", "realTimeConsumptionEnabled"),
    "grid_company": ("meteringPointData", "gridCompany"),
    "grid_area_code": ("meteringPointData", "gridAreaCode"),
    "price_area_code": ("meteringPointData", "priceAreaCode"),
    "consumption_ean": ("meteringPointData", "consumptionEan"),
    "production_ean": ("meteringPointData", "productionEan"),
    "energy_tax_type": ("meteringPointData", "energyTaxType"),
    "vat_type": ("meteringPointData", "vatType"),
    "estimated_annual_consumption": ("meteringPointData", "estimatedAnnualConsumption"),
    "subscription_status": ("currentSubscription", "status"),
}

_SUPPLIER_PARTS = frozenset({ElectricityPricesPricePart.MARGIN, ElectricityPricesPricePart.VAT})
# Compared with prices of 2026. In Sweden, what comes on top of the exchange price is less than the energy tax alone, which
# the grid company bills with its own fee. In the Netherlands, households pay the grid by connection, not per kWh.
_PRICE_BASIS = {
    "DE": ElectricityPricesPriceBasis(includes=ALL_PARTS, has_exchange_price=True),
    "NL": ElectricityPricesPriceBasis(includes=ALL_PARTS, has_exchange_price=True),
    "SE": ElectricityPricesPriceBasis(includes=_SUPPLIER_PARTS, has_exchange_price=True),
}
_UNKNOWN_PRICE_BASIS = ElectricityPricesPriceBasis(includes=_SUPPLIER_PARTS, has_exchange_price=True, confirmed=False)


class ElectricityPricesTibberProvider(ElectricityPricesProvider):
    """Prices of a Tibber contract, all taxes and fees included, with Tibber's own price level."""

    key = "tibber"
    name = "Tibber"
    url = "https://developer.tibber.com/explorer"
    credentials = (ElectricityPricesCredentialField(key=CREDENTIAL_TOKEN),)
    setup_placeholders: ClassVar[Mapping[str, str]] = {"tibber_url": "https://developer.tibber.com"}
    home_details = frozenset(_DETAIL_PATHS)
    redact_keys = TIBBER_REDACT_KEYS
    profile = ElectricityPricesSourceProfile(supplier="Tibber")

    @override
    @classmethod
    def price_basis(cls, country: str | None) -> ElectricityPricesPriceBasis:
        """Return what Tibber's `total` contains, which differs by country."""
        return _PRICE_BASIS.get(country or "", _UNKNOWN_PRICE_BASIS)

    @override
    def __init__(
        self,
        credentials: Mapping[str, Any],
        *,
        session: aiohttp.ClientSession,
        user_agent: str,
        now: Callable[[], datetime],
    ) -> None:
        self._client = ElectricityPricesTibberClient(
            access_token=credentials[CREDENTIAL_TOKEN], session=session, user_agent=user_agent
        )
        self._now = now

    @override
    async def async_get_account(self) -> ElectricityPricesAccount:
        answer = await self._client.async_get_viewer_details()
        return parse_account(answer["viewer"])

    @override
    async def async_get_prices(
        self, home: ElectricityPricesHome, start: datetime, end: datetime
    ) -> list[ElectricityPricesInterval]:
        """
        Return the prices between start and end.

        Tibber has one query for the days from the day before yesterday on, which always answers with all of them,
        and one for any range, meant for the time before. A range across that boundary needs both. The boundary
        follows the real clock, as Tibber's own "today" does.
        """
        # Within one time zone, Python compares by the clock on the wall, which repeats an hour in autumn
        if start.timestamp() >= end.timestamp():
            msg = f"Invalid time range: start ({start}) must be before end ({end})"
            raise ElectricityPricesApiClientError(msg)

        boundary = calculate_day_before_yesterday_midnight(home.timezone, self._now())
        _LOGGER_DETAILS.debug(
            "Prices of home %s from %s to %s, boundary of the recent days %s",
            partial_redact(home.id),
            start,
            end,
            boundary,
        )
        nodes: list[dict[str, Any]] = []
        if start < boundary:
            # In the home's time zone, whose midnight the change from hours to quarter hours was at
            zone = ZoneInfo(home.timezone) if home.timezone else start.tzinfo
            nodes += await self._client.async_get_price_info_range(
                home.id, start.astimezone(zone), min(end, boundary).astimezone(zone)
            )
        if end > boundary:
            nodes += await self._client.async_get_price_info(home.id, boundary)
        return [interval for node in nodes if (interval := _parse_price(node)) is not None]


def parse_account(viewer: dict[str, Any]) -> ElectricityPricesAccount:
    """Translate the `viewer` of Tibber's account query."""
    account_id = viewer.get("userId")
    if not account_id:
        msg = "Tibber answered without an account ID"
        raise ElectricityPricesApiClientError(msg)
    return ElectricityPricesAccount(
        id=account_id,
        name=viewer.get("login") or viewer.get("name") or account_id,
        homes=tuple(parse_home(home) for home in viewer.get("homes") or [] if home.get("id")),
    )


def parse_home(home: dict[str, Any]) -> ElectricityPricesHome:
    """Translate one home of Tibber's account query."""
    address = home.get("address") or {}
    street = (address.get("address1") or "").strip()
    city = _format_city_name((address.get("city") or "").strip())
    address_line = ", ".join(part for part in (street, city) if part) or None
    subscription = home.get("currentSubscription") or {}
    current_price = (subscription.get("priceInfo") or {}).get("current") or {}
    return ElectricityPricesHome(
        id=home["id"],
        name=(home.get("appNickname") or "").strip() or address_line,
        address=address_line,
        timezone=home.get("timeZone") or None,
        country=address.get("country") or None,
        currency=current_price.get("currency") or None,
        contract=_parse_contract(subscription),
        details={key: value for key, path in _DETAIL_PATHS.items() if (value := _value_at(home, path)) is not None},
        raw=home,
    )


def _parse_contract(subscription: dict[str, Any]) -> ElectricityPricesContract | None:
    """
    Translate a subscription; None without one.

    Right after signing up Tibber reports "awaiting market" and has no prices: the switch of supplier is not
    confirmed. Once it is, the status turns "running", often weeks before the start, and the prices of the price area
    come with it. The status decides, not a missing current price: that also happens during Tibber's maintenance. A
    status may be missing before the start; with a start date it is still a contract.
    """
    status = subscription.get("status")
    if status is None and not subscription.get("validFrom"):
        return None
    status = status.lower() if isinstance(status, str) else ""
    state = ElectricityPricesContractState.UNKNOWN
    if status == "running":
        state = ElectricityPricesContractState.RUNNING
    elif status.startswith("awaiting"):
        state = ElectricityPricesContractState.AWAITING
    return ElectricityPricesContract(
        start=parse_moment(subscription.get("validFrom")),
        end=parse_moment(subscription.get("validTo")),
        state=state,
    )


def _parse_price(node: dict[str, Any]) -> ElectricityPricesInterval | None:
    """Translate one price, or return None for an interval Tibber lists without one."""
    start = parse_moment(node.get("startsAt"))
    if start is None or node.get("total") is None:
        return None
    return ElectricityPricesInterval(
        start=start,
        end=start + (timedelta(minutes=15) if is_quarter_hourly(start) else timedelta(hours=1)),
        total=node["total"],
        energy=node.get("energy"),
        tax=node.get("tax"),
        level=node.get("level"),
    )


def _value_at(data: dict[str, Any], path: tuple[str, ...]) -> Any:
    """Return the value at a path of keys, or None where a part is missing."""
    value: Any = data
    for key in path:
        if not isinstance(value, dict):
            return None
        value = value.get(key)
    return value


def _format_city_name(city: str) -> str:
    """Return a city Tibber spells in capitals in title case: 'BAD TÖLZ' becomes 'Bad Tölz'."""
    return " ".join("-".join(part.capitalize() for part in word.split("-")) for word in city.split(" "))
