"""What a price source knows about an account and its homes, in the same shape for every source."""

from collections.abc import Mapping
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from enum import StrEnum
from typing import Any, Self

HOME_DETAILS = frozenset(
    {
        "consumption_ean",
        "energy_tax_type",
        "estimated_annual_consumption",
        "grid_area_code",
        "grid_company",
        "has_ventilation_system",
        "home_size",
        "home_type",
        "main_fuse_size",
        "number_of_residents",
        "price_area_code",
        "primary_heating_source",
        "production_ean",
        "realtime_consumption_enabled",
        "subscription_status",
        "vat_type",
    }
)
"""
The keys a home's details can have; each names the entity that shows the detail.

A detail with fixed options carries one of its sensor's options, in any case: `home_type`, `primary_heating_source`,
`subscription_status`. Numbers come in the unit of their sensor.
"""


class ElectricityPricesContractState(StrEnum):
    """What the source says about a contract, beside its dates."""

    RUNNING = "running"
    """Confirmed: the source sends prices, even before the start."""
    AWAITING = "awaiting"
    """Signed, but the switch of supplier is not confirmed: the source has no prices yet."""
    UNKNOWN = "unknown"


@dataclass(frozen=True, slots=True, kw_only=True)
class ElectricityPricesContract:
    """
    The contract of a home.

    Attributes:
        start: First moment of the contract, or None if unknown.
        end: First moment after the contract, or None if it is open-ended.
        state: What the source says about it.
        varies: Whether its price can differ within the days it knows, by the time of day or from one day to the next
            as the exchange does. None if the source cannot say.
        set_ahead: Whether the tariff alone says the price of any day to come, so that asking past what an auction can
            have published makes sense.

    """

    start: datetime | None = None
    end: datetime | None = None
    state: ElectricityPricesContractState = ElectricityPricesContractState.UNKNOWN
    varies: bool | None = None
    set_ahead: bool = False


@dataclass(frozen=True, slots=True, kw_only=True)
class ElectricityPricesHome:
    """
    Something a source has its own price series for, usually a home.

    Attributes:
        id: The source's own stable ID.
        name: What the user calls it, else its address; None if the source knows neither.
        address: Street and city in one line, or None.
        timezone: IANA name of the time zone its days run in. None marks an incomplete answer, which is not used.
        country: ISO 3166-1 alpha-2 code, or None.
        currency: ISO 4217 code of its prices, or None while the source has no price. None under a running contract,
            or without any, marks an incomplete answer, which is not used.
        contract: The contract behind the prices, or None for a home without one and for a source without contracts.
        details: What else the source knows, with keys from `HOME_DETAILS` (see `home_details` of the provider). A missing key counts as unknown.
        raw: The source's own answer for this home, for the action that returns it.

    """

    id: str
    name: str | None = None
    address: str | None = None
    timezone: str | None = None
    country: str | None = None
    currency: str | None = None
    contract: ElectricityPricesContract | None = None
    details: Mapping[str, Any] = field(default_factory=dict)
    raw: Mapping[str, Any] = field(default_factory=dict)

    def as_dict(self, *, include_raw: bool = True) -> dict[str, Any]:
        """Return the home as JSON-compatible data."""
        data = asdict(self)
        if self.contract is not None:
            data["contract"] = {
                "start": self.contract.start.isoformat() if self.contract.start else None,
                "end": self.contract.end.isoformat() if self.contract.end else None,
                "state": self.contract.state.value,
                "varies": self.contract.varies,
                "set_ahead": self.contract.set_ahead,
            }
        if not include_raw:
            del data["raw"]
        return data

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> Self:
        """Return the home `as_dict()` described."""
        contract = data.get("contract")
        return cls(
            id=data["id"],
            name=data.get("name"),
            address=data.get("address"),
            timezone=data.get("timezone"),
            country=data.get("country"),
            currency=data.get("currency"),
            contract=ElectricityPricesContract(
                start=parse_moment(contract.get("start")),
                end=parse_moment(contract.get("end")),
                state=ElectricityPricesContractState(contract["state"]),
                varies=contract.get("varies"),
                set_ahead=contract.get("set_ahead", False),
            )
            if contract
            else None,
            details=data.get("details") or {},
            raw=data.get("raw") or {},
        )


@dataclass(frozen=True, slots=True, kw_only=True)
class ElectricityPricesAccount:
    """
    The account a set of credentials belongs to, with every home it can read prices for.

    Attributes:
        id: The source's own stable ID of the account.
        name: What tells the user which account this is, such as its login.
        homes: The homes, in the order the source lists them.

    """

    id: str
    name: str
    homes: tuple[ElectricityPricesHome, ...]

    def home(self, home_id: str) -> ElectricityPricesHome | None:
        """Return one home, or None if the account does not have it."""
        return next((home for home in self.homes if home.id == home_id), None)

    def as_dict(self) -> dict[str, Any]:
        """Return the account as JSON-compatible data."""
        return {"id": self.id, "name": self.name, "homes": [home.as_dict() for home in self.homes]}

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> Self:
        """Return the account `as_dict()` described."""
        return cls(
            id=data["id"],
            name=data["name"],
            homes=tuple(ElectricityPricesHome.from_dict(home) for home in data["homes"]),
        )


def parse_moment(value: Any) -> datetime | None:
    """Parse an ISO timestamp; a value without offset is UTC, a malformed one unknown."""
    if not isinstance(value, str):
        return None
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError:
        return None
    return parsed if parsed.tzinfo is not None else parsed.replace(tzinfo=UTC)
