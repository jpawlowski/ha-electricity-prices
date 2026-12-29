"""
What a price source has to offer, so that nothing outside its folder knows which one it talks to.

How to add a source: docs/development/PROVIDERS.md.
"""

from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, ClassVar, Protocol

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping
    from datetime import datetime

    import aiohttp

    from .account import ElectricityPricesAccount, ElectricityPricesHome
    from .interval import ElectricityPricesInterval
    from .price_basis import ElectricityPricesPriceBasis


@dataclass(frozen=True, slots=True, kw_only=True)
class ElectricityPricesCredentialField:
    """
    One value the user enters to connect to a source.

    Attributes:
        key: Its key in the config entry data and in the translations of the source's setup steps.
        secret: Whether the form hides what is typed.

    """

    key: str
    secret: bool = False


class ElectricityPricesPriceSource(Protocol):
    """What fetching prices needs of a source: a provider itself, or what stands in front of one."""

    async def async_get_account(self) -> ElectricityPricesAccount:
        """Check the credentials and return what they give access to."""
        ...

    async def async_price_varies(self, home: ElectricityPricesHome) -> bool | None:
        """Return whether the price of the home can change, as `ElectricityPricesProvider.async_price_varies()` does."""
        ...

    async def async_get_prices(
        self, home: ElectricityPricesHome, start: datetime, end: datetime
    ) -> list[ElectricityPricesInterval]:
        """Return the prices of the home for a range, as `ElectricityPricesProvider.async_get_prices()` does."""
        ...


class ElectricityPricesProvider(ABC):
    """
    A price source.

    The async methods raise the exceptions of `api.exceptions` and nothing else.

    Attributes:
        key: Identifies the source in config entries and names its steps: `<key>`, `reauth_<key>` and `reconfigure_<key>`.
        name: The name users know it by, not translated.
        url: Where the user manages the account; linked from the device page.
        credentials: What the user enters to connect, in the order of the form. Empty for a source without login.
        setup_placeholders: Values the texts of the setup steps refer to, such as a link.
        home_details: The keys from `HOME_DETAILS` the source fills in `ElectricityPricesHome.details`. Entities for the other
            details are not created.
        offers_zones: Whether its homes are price zones to choose from, not the homes of an account.
        market_timezone: For a source with zones whose server counts days in one time zone for all of them, its name.
            None where a day is that of the zone.
        states_levels: Whether its prices come with a level. Otherwise the integration works it out.
        rejected_listener: For a source with several services: called with the name of one and whether it rejects its
            credentials without the source asking for new ones.
        data_credit: Who has to be named as the origin of the data, where that is more than the name of the source.
        redact_keys: Keys in the source's own answers that identify a person or place or hold a secret.

    """

    key: ClassVar[str]
    name: ClassVar[str]
    url: ClassVar[str]
    credentials: ClassVar[tuple[ElectricityPricesCredentialField, ...]] = ()
    setup_placeholders: ClassVar[Mapping[str, str]] = {}
    home_details: ClassVar[frozenset[str]] = frozenset()
    offers_zones: ClassVar[bool] = False
    market_timezone: ClassVar[str | None] = None
    states_levels: ClassVar[bool] = True
    data_credit: ClassVar[str | None] = None
    redact_keys: ClassVar[frozenset[str]] = frozenset()
    rejected_listener: Callable[[str, bool], None] | None = None

    @classmethod
    def config_from(cls, data: Mapping[str, Any]) -> dict[str, Any]:
        """Return what `__init__` takes of the data of a config entry."""
        return {field.key: data[field.key] for field in cls.credentials}

    @classmethod
    def lacks_credentials(cls, data: Mapping[str, Any]) -> bool:
        """Return whether the data of a config entry lacks a credential."""
        return not all(data.get(field.key) for field in cls.credentials)

    @classmethod
    def credit(cls, data: Mapping[str, Any]) -> str:
        """Return who the attribution has to name for an entry with this data."""
        return cls.data_credit or cls.name

    @classmethod
    def extra_credits(cls, delivered_by: frozenset[str]) -> list[str]:
        """Return who else the attribution has to name, for prices that came from there."""
        return []

    @classmethod
    @abstractmethod
    def price_basis(cls, country: str | None) -> ElectricityPricesPriceBasis:
        """
        Return what the prices of a home contain.

        Args:
            country: The country of the home (ISO 3166-1 alpha-2), or None if the source does not tell it.

        """

    @abstractmethod
    def __init__(
        self,
        credentials: Mapping[str, Any],
        *,
        session: aiohttp.ClientSession,
        user_agent: str,
        now: Callable[[], datetime],
    ) -> None:
        """
        Set up the source for one account, without talking to it.

        Args:
            credentials: The values of the fields in `credentials`.
            session: The HTTP session to use.
            user_agent: What every request names itself with.
            now: Returns the real current time, aware, in Home Assistant's time zone. Never the shifted clock of a
                time-travel view.

        """

    @abstractmethod
    async def async_get_account(self) -> ElectricityPricesAccount:
        """Check the credentials and return what they give access to."""

    async def async_price_varies(self, home: ElectricityPricesHome) -> bool | None:
        """
        Return whether the price of a home can change within the days that are known, None if the source cannot say.

        Asked only for a home that is in use, never while signing in, so a source may look further here.
        """
        return home.contract.varies if home.contract else None

    @abstractmethod
    async def async_get_prices(
        self, home: ElectricityPricesHome, start: datetime, end: datetime
    ) -> list[ElectricityPricesInterval]:
        """
        Return the prices of the home from start (inclusive) to end (exclusive).

        More than that is welcome when the source sends it with the same request: everything is cached, and every
        further request saved. Less means the source has no prices for the rest, such as tomorrow's before noon.
        """
